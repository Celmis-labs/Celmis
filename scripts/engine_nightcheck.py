"""A manual check of engine-host against a REAL Docker (not part of the test suite).

The tests drive engine-host against a fake Docker, which can hold the specs and
the tar boundary but cannot be a container. This script checks the walls on a
real daemon, with the engine image built from Dockerfile.engine:

    docker build -f Dockerfile.engine -t celmis-nightcheck-engine:local .
    python scripts/engine_nightcheck.py --socket /var/run/docker.sock \\
        --image celmis-nightcheck-engine:local

Everything it creates is named ``celmis-nightcheck-…`` and removed at the end,
by name (a forwarder stand-in container and its network, and the run's
container, network and volume through engine-host's own calls).

What it checks, each printed as PASS or FAIL: the engine runs as uid 30000
with no capabilities; the root is read-only, so ``../outside`` from /work
fails; /work is a tmpfs of the configured size and filling it stops there;
the run network reaches the forwarder stand-in by its alias and nothing else
(not the internet, not an address without a name, not the host at the run
network's gateway address, and no outside name resolves); the worktree comes in owned by the engine and goes back out
without what the agent wrote outside it; a signal reaches an exec's whole
process group; the ACP adapter answers ``initialize`` and opens a session in
that container; and a whole ACP run the way the runner makes it (HTTP to
engine-host, ContainerLauncher, AcpEngine, the real claude-agent-acp) starts,
sends its model request to the forwarder stand-in with the run's key, ends its
turn, and is removed; removal and the reap at start leave nothing behind.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import sys
import tempfile
from pathlib import Path, PurePosixPath

import httpx
import uvicorn

from src.engine_host.app import ExecCreate, RunCreate, RunRegistry, create_app
from src.engine_host.config import EngineHostConfig
from src.engine_host.docker import DockerApi
from src.factory.acp_engine import AcpEngine, standard_permissions
from src.factory.engine_container import ContainerLauncher, EngineHostClient
from src.factory.engine_image import CLAUDE_CODE_ACP_COMMAND, CLAUDE_CODE_SESSION_META
from src.factory.engine_wire import EXIT, STDERR, STDOUT, FrameReader
from src.factory.engines import EngineSpec, EngineStart, Launch
from src.factory.protocol import Claim, EventType, ModelSource, Placement, Stage, plan_sha256
from src.factory.worktree_tar import UnsafeArchive, extract_worktree, pack_worktree

PREFIX = "celmis-nightcheck"
FORWARDER = f"{PREFIX}-forwarder"
FORWARDER_NET = f"{PREFIX}-fwd"
#: A stand-in for a service on the Docker host bound to every address of it
#: (an sshd, a local model server): host network, port HOST_PORT.
HOST_SERVICE = f"{PREFIX}-hostsvc"
HOST_PORT = 18080
LEASE = "nightcheck-lease-0000001"
RUN_KEY = "sk-nightcheck-run-key-not-real"
#: The forwarder stand-in: logs each request, answers /v1/messages with an
#: Anthropic-shaped 401 so Claude Code ends its turn at once.
FORWARDER_JS = (
    "require('http').createServer((q,s)=>{let b='';q.on('data',d=>b+=d);q.on('end',()=>{"
    "console.log(JSON.stringify({m:q.method,u:q.url,k:q.headers['x-api-key']||"
    "q.headers['authorization']||''}));if(q.url.startsWith('/v1/messages')){"
    "s.writeHead(401,{'content-type':'application/json'});s.end(JSON.stringify({type:'error',"
    "error:{type:'authentication_error',message:'nightcheck forwarder'}}))}else{"
    "s.end('forwarder ok')}})}).listen(4000)")
RESULTS: list[tuple[bool, str, str]] = []


def check(ok: bool, what: str, detail: str = "") -> None:
    RESULTS.append((ok, what, detail))
    print(("PASS " if ok else "FAIL ") + what + (f"  [{detail}]" if detail else ""), flush=True)


async def run_exec(reg: RunRegistry, run, argv: list[str], *, env: dict | None = None,
                   cwd: str = "/work", timeout: float = 60.0) -> tuple[int | None, str, str]:
    ex = await reg.start_exec(run, ExecCreate(argv=argv, env=env or {}, cwd=cwd))
    out, err, code = bytearray(), bytearray(), None
    reader = FrameReader()

    async def pump() -> None:
        nonlocal code
        async for chunk in reg.output(run, ex):
            for frame in reader.feed(chunk):
                if frame.kind == STDOUT:
                    out.extend(frame.payload)
                elif frame.kind == STDERR:
                    err.extend(frame.payload)
                elif frame.kind == EXIT:
                    code = frame.exit_code()

    await asyncio.wait_for(pump(), timeout)
    return code, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


async def acp_handshake(reg: RunRegistry, run) -> None:
    ex = await reg.start_exec(run, ExecCreate(
        argv=["claude-agent-acp"], stdin=True, cwd="/work",
        env={"ANTHROPIC_BASE_URL": "http://factory-forwarder:4000",
             "ANTHROPIC_API_KEY": "sk-nightcheck-not-a-real-key"}))
    reader = FrameReader()
    lines: asyncio.Queue[dict] = asyncio.Queue()
    stderr = bytearray()
    buf = bytearray()

    async def pump() -> None:
        async for chunk in reg.output(run, ex):
            for frame in reader.feed(chunk):
                if frame.kind == STDOUT:
                    buf.extend(frame.payload)
                    while b"\n" in buf:
                        line, _, rest = bytes(buf).partition(b"\n")
                        buf[:] = rest
                        with contextlib.suppress(ValueError):
                            await lines.put(json.loads(line))
                elif frame.kind == STDERR:
                    stderr.extend(frame.payload)

    task = asyncio.create_task(pump())

    async def call(rid: int, method: str, params: dict, timeout: float) -> dict:
        await reg.write_stdin(ex, (json.dumps({"jsonrpc": "2.0", "id": rid, "method": method,
                                               "params": params}) + "\n").encode())
        while True:
            msg = await asyncio.wait_for(lines.get(), timeout)
            if msg.get("id") == rid and "method" not in msg:
                return msg

    try:
        init = await call(1, "initialize", {
            "protocolVersion": 1,
            "clientCapabilities": {"fs": {"readTextFile": True, "writeTextFile": True},
                                   "terminal": False},
            "clientInfo": {"name": "celmis-nightcheck", "version": "1"}}, 90)
        version = (init.get("result") or {}).get("protocolVersion")
        check(version == 1, "the ACP adapter answers initialize in the engine container",
              f"protocolVersion={version!r}")
        new = await call(2, "session/new", {"cwd": "/work", "mcpServers": [],
                                            "_meta": CLAUDE_CODE_SESSION_META}, 120)
        sid = (new.get("result") or {}).get("sessionId")
        check(bool(sid), "it opens a session with no setting source",
              f"sessionId={str(sid)[:12]}…" if sid else json.dumps(new)[:300])
    except TimeoutError:
        check(False, "the ACP adapter answers in time", stderr.decode("utf-8", "replace")[-500:])
    finally:
        await reg.close_stdin(ex)
        await reg.signal(run, ex, "KILL")
        task.cancel()
        with contextlib.suppress(BaseException):
            await task


async def main(socket: str, image: str) -> int:
    cfg = EngineHostConfig(image=image, docker_socket=socket, host_id="nightcheck",
                           name_prefix=PREFIX, forwarder_container=FORWARDER, max_runs=2,
                           max_tree_mb=64, volume_mb=64)
    docker = DockerApi(cfg)
    raw = httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=socket),
                            base_url=f"http://docker/{cfg.docker_api}")
    reg = RunRegistry(cfg, docker)
    run = None
    try:
        # The forwarder stand-in: answers anything on :4000, on a network of its own.
        await docker.create_network({"Name": FORWARDER_NET, "Internal": True,
                                     "Labels": {"io.celmis.nightcheck": "1"}})
        r = await raw.post("/containers/create", params={"name": FORWARDER}, json={
            "Image": image, "User": "30000:30000",
            "Cmd": ["node", "-e", FORWARDER_JS],
            "Labels": {"io.celmis.nightcheck": "1"},
            "HostConfig": {"ReadonlyRootfs": True, "CapDrop": ["ALL"],
                           "NetworkMode": FORWARDER_NET}})
        r.raise_for_status()
        await docker.start(FORWARDER)
        r = await raw.post("/containers/create", params={"name": HOST_SERVICE}, json={
            "Image": image, "User": "30000:30000",
            "Cmd": ["node", "-e", "require('http').createServer((q,s)=>s.end('HOST SERVICE'))"
                    f".listen({HOST_PORT},'0.0.0.0')"],
            "Labels": {"io.celmis.nightcheck": "1"},
            "HostConfig": {"ReadonlyRootfs": True, "CapDrop": ["ALL"], "NetworkMode": "host"}})
        r.raise_for_status()
        await docker.start(HOST_SERVICE)

        run = await reg.create(RunCreate(run_id="run-1", lease=LEASE, deadline_seconds=600))
        info = (await raw.get(f"/containers/{run.container_id}/json")).json()
        hc = info["HostConfig"]
        check(info["Config"]["User"] == "30000:30000" and hc["ReadonlyRootfs"]
              and hc["CapDrop"] == ["ALL"] and not hc["Privileged"],
              "the container is non-root, read-only, with no capabilities")
        net = (await raw.get(f"/networks/{run.names.network}")).json()
        check(net["Internal"] is True and len(net["Containers"]) == 2,
              "its network is internal and holds it and the forwarder only",
              f"members={len(net['Containers'])}")

        with tempfile.TemporaryDirectory(prefix=f"{PREFIX}-") as tmp:
            tree = Path(tmp) / "tree"
            (tree / "src").mkdir(parents=True)
            (tree / "README.md").write_text("hello\n")
            (tree / "src" / "a.txt").write_text("a\n")
            (tree / ".git").mkdir()
            (tree / ".git" / "config").write_text("runner only\n")
            tar = Path(tmp) / "in.tar"
            with tar.open("wb") as fh:
                pack_worktree(tree, fh)

            async def chunks():
                yield tar.read_bytes()

            await reg.put_tree(run, chunks())

            code, out, _ = await run_exec(reg, run, ["id", "-u"])
            check(out.strip() == "30000", "an exec runs as uid 30000", out.strip())
            code, out, _ = await run_exec(reg, run, ["sh", "-c", "grep CapEff /proc/self/status"])
            check(out.split()[-1].strip("0") == "", "an exec has no effective capability",
                  out.strip())
            code, out, _ = await run_exec(reg, run, ["sh", "-c", "stat -c '%u %n' /work/*"])
            check(all(line.startswith("30000 ") for line in out.splitlines()) and out,
                  "the worktree came in owned by the engine", out.strip().replace("\n", "; "))
            code, out, _ = await run_exec(reg, run, ["ls", "-a", "/work"])
            check(".git" not in out.split(), "the runner's git directory did not come in")
            code, out, err = await run_exec(
                reg, run, ["sh", "-c", "echo escaped > ../outside; echo inside > made.txt"])
            _, there, _ = await run_exec(reg, run, ["sh", "-c", "ls /outside 2>&1 || true"])
            check("Read-only file system" in err and "No such file" in there,
                  "the agent's ../outside fails on the read-only root", err.strip()[:120])
            code, out, _ = await run_exec(reg, run, ["sh", "-c", "echo t > /tmp/t && cat /tmp/t "
                                                     "&& mkdir -p $HOME/.claude && echo ok"])
            check(out.strip().endswith("ok"), "/tmp and HOME are writable tmpfs")
            js = ("fetch(process.argv[1]).then(r=>r.text()).then(t=>{console.log('OK',t);"
                  "process.exit(0)}).catch(e=>{console.log('NO',e.cause?.code||e.message);"
                  "process.exit(1)})")
            code, out, _ = await run_exec(reg, run, ["node", "-e", js,
                                                     "http://factory-forwarder:4000/"])
            check(code == 0 and "forwarder ok" in out, "the forwarder answers by its alias",
                  out.strip())
            code, out, _ = await run_exec(reg, run, ["node", "-e", js, "https://example.com/"],
                                          timeout=40)
            check(code != 0, "the internet does not", out.strip())
            code, out, _ = await run_exec(reg, run, ["node", "-e", js, "http://1.1.1.1/"],
                                          timeout=40)
            check(code != 0, "nor an address without a name", out.strip())
            # An internal network's gateway address is the host's own, where a
            # service bound to every address answers; the run network's bridge
            # has none (CELMIS_ENGINE_NETWORK_HOST_ADDRESS=off). Probed at the
            # gateway Docker names or, with none, the subnet's first address.
            ipam = ((net.get("IPAM") or {}).get("Config") or [{}])[0]
            gateway = ipam.get("Gateway") or ""
            if not gateway[:1].isdigit():
                gateway = ipam.get("Subnet", "0.0.0.0/0").split("/")[0].rsplit(".", 1)[0] + ".1"
            code, out, _ = await run_exec(reg, run, ["node", "-e", js,
                                                     f"http://{gateway}:{HOST_PORT}/"],
                                          timeout=40)
            check(code != 0 and "HOST SERVICE" not in out,
                  "a service on the host's own addresses is out of reach of the engine",
                  f"{gateway}:{HOST_PORT}: {out.strip()}")
            dns = ("require('dns').lookup(process.argv[1],(e,a)=>{console.log(e?'NO '+e.code:"
                   "'RESOLVED '+a);process.exit(e?1:0)})")
            code, out, _ = await run_exec(reg, run, ["node", "-e", dns, "example.com"],
                                          timeout=40)
            check(code != 0, "no outside name resolves from the run network", out.strip())
            code, out, _ = await run_exec(reg, run, ["sh", "-c", "stat -f -c %T /work; "
                                                     "head -c 80000000 /dev/zero > /work/fill;"
                                                     " echo rc=$?; rm -f /work/fill"])
            check(out.startswith("tmpfs") and "rc=0" not in out,
                  "/work is a tmpfs of the configured size and filling it stops there",
                  out.strip().replace("\n", "; "))

            # A signal reaches the whole group, the child the command left too.
            ex = await reg.start_exec(run, ExecCreate(
                argv=["sh", "-c", "sleep 300 & sleep 300; echo never"], cwd="/work"))
            await asyncio.sleep(1.0)
            await reg.signal(run, ex, "KILL")
            out_task = asyncio.create_task(_collect(reg, run, ex))
            code = await asyncio.wait_for(out_task, 30)
            _, ps, _ = await run_exec(reg, run, ["sh", "-c", "ps -eo comm | grep -c '^sleep' "
                                                 "|| true"])
            # The container's own `sleep infinity` is one. `setsid --wait` reports a
            # child killed by a signal with the signal's number as its status.
            check(code in (9, 137) and ps.strip() == "1", "KILL reaches an exec's process group",
                  f"exit={code} sleeps={ps.strip()}")

            await reg.write_file(run, PurePosixPath("new/dir/f.txt"), b"via fs\n")
            data = await reg.read_file(run, PurePosixPath("new/dir/f.txt"))
            check(data == b"via fs\n", "fs/* reads and writes land in the run volume")
            await run_exec(reg, run, ["ln", "-s", "/etc/passwd", "/work/pw"])
            try:
                await reg.read_file(run, PurePosixPath("pw"))
                check(False, "a symlink is not read through")
            except Exception as exc:  # noqa: BLE001 — any refusal is the pass
                check(getattr(exc, "status_code", 0) == 422, "a symlink is not read through")
            await run_exec(reg, run, ["rm", "/work/pw"])

            await acp_handshake(reg, run)

            out_tar = Path(tmp) / "out.tar"
            with out_tar.open("wb") as fh:
                async with reg.get_tree(run) as stream:
                    async for chunk in stream:
                        fh.write(chunk)
            back = Path(tmp) / "back"
            try:
                with out_tar.open("rb") as fh:
                    extract_worktree(fh, back, strip="work")
                names = sorted(str(p.relative_to(back)) for p in back.rglob("*"))
                check("made.txt" in names and not any("outside" in n for n in names),
                      "the tree comes back with what the agent made inside, nothing outside",
                      ", ".join(names))
            except UnsafeArchive as exc:
                check(False, "the tree comes back", str(exc))

        await reg.destroy(run)
        run = None
        await acp_run_over_http(cfg, raw)
        left = await docker.list_containers({"label": ["io.celmis.engine-host=nightcheck"]})
        check(not left, "removing the run leaves no container")

        # A leftover from an engine-host that died: the next one reaps it.
        await reg.create(RunCreate(run_id="run-2", lease=LEASE, deadline_seconds=60))
        fresh = RunRegistry(cfg, docker)
        await fresh.reap_leftovers()
        f = {"label": ["io.celmis.engine-host=nightcheck"]}
        left = (await docker.list_containers(f), await docker.list_networks(f),
                await docker.list_volumes(f))
        check(not any(left), "the reap at start removes container, network and volume")
    finally:
        if run is not None:
            await reg.destroy(run)
        await reg.reap_leftovers()
        await docker.remove_container(FORWARDER)
        await docker.remove_container(HOST_SERVICE)
        await docker.remove_network(FORWARDER_NET)
        await raw.aclose()
        await docker.aclose()
    failed = [r for r in RESULTS if not r[0]]
    print(f"\n{len(RESULTS) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed else 0


async def acp_run_over_http(cfg: EngineHostConfig, raw: httpx.AsyncClient) -> None:
    """The runner's whole path: HTTP to engine-host, the container launcher, AcpEngine."""
    secret = "n" * 40
    app = create_app(cfg, DockerApi(cfg), secret, reap_at_start=False)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    serving = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    client = EngineHostClient(f"http://127.0.0.1:{port}", secret)
    # The registry does not route Claude Code through ACP yet (src/factory/
    # engine_registry.py); this spec is what that change would give it.
    spec = EngineSpec(name="claude-code", title="Claude Code (ACP)",
                      launch={Placement.SERVER: Launch.ACP}, acp_command=CLAUDE_CODE_ACP_COMMAND)
    plan = "1. add a line to the readme"
    claim = Claim(
        run_id="run-acp", lease=LEASE, task_id="t1", placement=Placement.SERVER,
        stage=Stage.IMPLEMENT, engine="claude-code", model_source=ModelSource.API_KEY,
        repos=[{"slug": "acme/app", "base_sha": "a" * 40, "bundle_url": "/b"}],
        title="Add a line to the readme", plan=plan, plan_sha256=plan_sha256(plan),
        allowed_paths=["README.md"], snapshot_hash="b" * 64, branch="celmis/run-acp",
        budget_usd=0.01, deadline_seconds=300)
    try:
        with tempfile.TemporaryDirectory(prefix=f"{PREFIX}-") as tmp:
            tree = Path(tmp) / "tree"
            tree.mkdir()
            (tree / "README.md").write_text("hello\n")
            launcher = await ContainerLauncher.open(client, run_id="run-acp", lease=LEASE,
                                                    worktree=tree, deadline_seconds=300)
            try:
                engine = AcpEngine(spec, launcher=launcher, session_meta=CLAUDE_CODE_SESSION_META,
                                   permissions=standard_permissions(), request_timeout=120)
                session = await engine.start(EngineStart(claim=claim, workdir=tree, env={
                    "ANTHROPIC_BASE_URL": "http://factory-forwarder:4000",
                    "ANTHROPIC_API_KEY": RUN_KEY}))
                events = []

                async def drain() -> None:
                    async for event in session.events():
                        events.append(event)

                try:
                    await asyncio.wait_for(drain(), 240)
                except TimeoutError:
                    await session.stop()
                await session.stop()
                kinds = [(e.type.value, e.data.get("kind")) for e in events]
                check(bool(events) and events[0].data.get("kind") == "started"
                      and events[-1].type in (EventType.STATUS, EventType.ERROR),
                      "an ACP run over HTTP starts the adapter and its turn ends",
                      f"{kinds[:2]} … {kinds[-1:]}")
                logs = (await raw.get(f"/containers/{FORWARDER}/logs",
                                      params={"stdout": "1"})).content
                seen = []
                for frame in FrameReader().feed(logs):
                    for line in frame.payload.decode("utf-8", "replace").splitlines():
                        with contextlib.suppress(ValueError):
                            seen.append(json.loads(line))
                messages = [r for r in seen if r.get("u", "").startswith("/v1/messages")]
                check(bool(messages) and all(RUN_KEY in r.get("k", "") for r in messages),
                      "the model request went to the forwarder with the run's key",
                      f"{len(messages)} request(s) to /v1/messages")
                back = Path(tmp) / "back"
                await launcher.copy_out(back)
                check((back / "README.md").read_text() == "hello\n",
                      "the tree comes back through the runner's client")
            finally:
                await launcher.close()
        left = await DockerApi(cfg).list_containers({"label": ["io.celmis.engine-host.run=run-acp"]})
        check(not left, "the launcher's close removes the run's container")
    finally:
        await client.aclose()
        server.should_exit = True
        await serving


async def _collect(reg: RunRegistry, run, ex) -> int | None:
    reader, code = FrameReader(), None
    async for chunk in reg.output(run, ex):
        for frame in reader.feed(chunk):
            if frame.kind == EXIT:
                code = frame.exit_code()
    return code


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--socket", default="/var/run/docker.sock")
    parser.add_argument("--image", default="celmis-nightcheck-engine:local")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.socket, args.image)))
