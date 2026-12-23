"""The `factory-runner` process: server runs, with no database (design §5.3, §17.4).

Started as ``analyzer factory runner`` (src/cli.py), which installs the
product's SafeGit first. Configuration is the environment:

    CELMIS_RUNNER_URL         the instance, e.g. http://api:8000 inside compose
    CELMIS_RUNNER_TOKEN_FILE  a file holding the runner's token (``cfr_…``),
                              readable by this user only; the token itself is
                              never in the environment or on the command line
    CELMIS_RUNNER_STATE_DIR   the runner's own state (the claim nonce), 0700
    CELMIS_RUNNER_WORK_DIR    where each run's directory is made and removed
    CELMIS_RUNNER_ENGINES     comma-separated engines the engine image ships
                              (:data:`src.factory.engine_image.IMAGE_ENGINES`)
    CELMIS_ENGINE_HOST_URL    engine-host (default http://engine-host:8910)
    CELMIS_ENGINE_HOST_SECRET_FILE  engine-host's shared secret, a file this
                              user reads through its group (default
                              /workspace/engine-host/secret)

Every engine runs in a container of its own, made for its run by engine-host
(:class:`src.factory.engine_container.ContainerLauncher`, design §17.3): the
agent's program, its file reads and writes and its commands never run in this
process or under this uid. The runner does not start when engine-host cannot
be reached or does not take its secret (:func:`check_engine_host`); there is
no fallback to running the agent here.

It refuses to start when the environment carries anything a runner must not
hold: the names of :data:`FORBIDDEN_ENV` (the database, the credential store's
key, a git token, the model proxy's master key, a vendor API key, the
instance's signing secrets), any name shaped like a secret
(:data:`SECRET_NAME`: ``*_KEY``, ``*_TOKEN``, ``*SECRET*``, ``*_PASSWORD``,
``*_PW``, ``*PRIVATE_KEY*``…) unless :data:`ALLOWED_ENV` names it, and any
value that is a URL with a password in it. It also refuses to start beside
the project's ``.env`` (:data:`PROJECT_ENV_FILE`), which holds the API's
secrets. A server runner gets none of them by design (§17.4 item 6, §5.3):
refusing to start makes the absence a fact, not a hope, whatever the engine's
own allowlist (src/factory/engine_registry.py) and container keep from it.

One process to a state directory: it holds an exclusive lock on
``<state>/lock`` while it runs, so two runners never share a claim nonce.

One claim at a time a slot, by ONE task: a claim long-polls, the run it hands
out is worked to its end (src/factory/runner_work.py), then the next claim
goes out. A slot is one server runner (its own token, its own state
directory: the instance holds one run per runner). :data:`ENV_TOKEN_FILE`
names one token file or several, comma-separated, one general slot each;
:data:`ENV_CHECKS_TOKEN_FILE` adds a slot that takes verify runs only, so the
checks never wait behind an implementation. Each run takes engine-host
containers (an implementation two: the agent and its sandbox; a verify
one), so ``CELMIS_ENGINE_MAX_RUNS`` is set to at least twice the general
slots plus the checks slot.
SIGTERM and SIGINT stop the claim in flight (its nonce is kept for the next
start) or the run in hand (reported as cancelled), then the process exits.
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import logging
import os
import re
import signal
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from src.config import _ENV_FILE
from src.factory import gitops
from src.factory.engine_container import ContainerLauncher, EngineHostClient, EngineHostError
from src.factory.engine_image import IMAGE_ENGINES
from src.factory.engines import ENGINES, Launch
from src.factory.protocol import CLAIM_WAIT_SECONDS, Claim, Placement, Stage
from src.factory.runner_client import RETRY_SECONDS, ApiError, RunnerClient, RunnerRefused
from src.factory.runner_work import LauncherFactory, SandboxOpener, WorkConfig, work_claim
from src.factory.sandbox import sandbox_run_id

logger = logging.getLogger(__name__)

ENV_URL = "CELMIS_RUNNER_URL"
ENV_TOKEN_FILE = "CELMIS_RUNNER_TOKEN_FILE"
ENV_STATE_DIR = "CELMIS_RUNNER_STATE_DIR"
ENV_WORK_DIR = "CELMIS_RUNNER_WORK_DIR"
ENV_ENGINES = "CELMIS_RUNNER_ENGINES"
ENV_CHECKS_TOKEN_FILE = "CELMIS_RUNNER_CHECKS_TOKEN_FILE"

#: Variables a server runner never holds, each with what it would open.
FORBIDDEN_ENV: Mapping[str, str] = {
    "DATABASE_URL": "the instance's database",
    "CREDENTIAL_MASTER_KEY": "every stored git token and model key",
    "GITHUB_TOKEN": "a git token", "GH_TOKEN": "a git token",
    "GITLAB_TOKEN": "a git token", "BITBUCKET_TOKEN": "a git token",
    "BITBUCKET_APP_PASSWORD": "a git token", "CELMIS_GIT_PW": "a git token",
    "LITELLM_MASTER_KEY": "the model proxy and every key behind it",
    "ANTHROPIC_API_KEY": "a vendor model key (a server run gets a per-run key only)",
    "OPENAI_API_KEY": "a vendor model key (a server run gets a per-run key only)",
    "GEMINI_API_KEY": "a vendor model key (a server run gets a per-run key only)",
    "CELMIS_JWT_SECRET": "the instance's session signing secret",
    "MCP_JWT_SECRET": "the instance's MCP token signing secret",
    "CELMIS_MASTER_KEY": "the global admin's recovery password",
    "CELMIS_OPS_TOKEN": "the instance's operations token",
    "SANDBOX_TOKEN": "the sandbox's token",
    "POSTGRES_PASSWORD": "the instance's database",
    "LITELLM_DB": "the model proxy's database",
}
#: A name that looks like a secret's. Matched on the name in upper case.
SECRET_NAME = re.compile(
    r"(?:_KEY|_TOKEN|_PASSWORD|_PASSWD|_PASS|_PW|_PWD|_CREDENTIALS?|_DSN)$"
    r"|SECRET|PRIVATE_KEY|API_KEY|ACCESS_KEY|DATABASE_URL")
#: Names :data:`SECRET_NAME` would refuse that are not secrets, each with why.
ALLOWED_ENV: Mapping[str, str] = {
    "GPG_KEY": "the Python base image's release signing key id, a public value",
    "CELMIS_ENGINE_HOST_SECRET_FILE": (
        "a path, not a secret: the file it names holds engine-host's shared secret, "
        "which only lets this runner ask for containers for the runs it holds"),
}
#: A URL with a password in it, whatever the variable is called.
_URL_WITH_PASSWORD = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^/@\s:]*:[^/@\s]+@")
#: The project's ``.env``, which the API's settings read (src/config.py).
PROJECT_ENV_FILE: Path = _ENV_FILE
LOCK_FILE = "lock"


class StartRefused(RuntimeError):
    """The process does not start; the message says why and what to change."""


def _why(name: str, value: str) -> str | None:
    if name in FORBIDDEN_ENV:
        return FORBIDDEN_ENV[name]
    if name in ALLOWED_ENV:
        return None
    if SECRET_NAME.search(name.upper()):
        return "named like a secret"
    if _URL_WITH_PASSWORD.search(value):
        return "a URL with a password in it"
    return None


def refuse_secrets(env: Mapping[str, str]) -> None:
    """Refuse an environment that holds any of :data:`FORBIDDEN_ENV` or a
    name shaped like a secret's, set at all (an empty value too: the variable
    has no business here), or a URL with a password in it."""
    found = sorted((name, why) for name, value in env.items()
                   if (why := _why(name, value)) is not None)
    if found:
        raise StartRefused(
            "a server runner holds no database, credential key or git token, and none of "
            "these: " + "; ".join(f"{n} ({why})" for n, why in found)
            + ". Remove them from the runner's environment.")


def refuse_project_env(path: Path | None = None) -> None:
    """Refuse to start where the project's ``.env`` can be read: it holds
    the API's secrets, and an agent of this runner could read it too."""
    path = PROJECT_ENV_FILE if path is None else path
    if path.exists() and os.access(path, os.R_OK):
        raise StartRefused(f"{path} holds the instance's secrets and this user can read it; "
                           "start the runner where it cannot")


@contextlib.contextmanager
def hold_state_dir(state_dir: Path) -> Iterator[None]:
    """Hold ``<state_dir>/lock`` for as long as the runner runs; refused when
    another process holds it."""
    fd = os.open(state_dir / LOCK_FILE, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise StartRefused(f"another runner works from {state_dir}; each runner has a "
                               "state directory of its own") from None
        yield
    finally:
        os.close(fd)


def state_is_held(state_dir: str | Path) -> bool:
    """Whether a runner holds ``<state_dir>/lock`` now: the container's
    healthcheck, since the runner serves nothing to ask."""
    try:
        fd = os.open(Path(state_dir) / LOCK_FILE, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(fd)
    return False


def _private_dir(path: Path, what: str) -> Path:
    path = path.expanduser()
    if not path.is_absolute():
        raise StartRefused(f"{what} is an absolute path")
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink() or not path.is_dir():
        raise StartRefused(f"{what} {path} is not a directory")
    if path.stat().st_mode & 0o022:
        raise StartRefused(f"{what} {path} may be written by others; make it 0700")
    return path.resolve()


def read_token(path: Path) -> str:
    """The runner's token from ``path``: a regular file nobody but this user
    may read (an ssh key's rule), holding one ``cfr_…`` token."""
    if not path.is_absolute():
        raise StartRefused(f"{ENV_TOKEN_FILE} is an absolute path")
    try:
        info = path.stat()
    except OSError:
        raise StartRefused(f"no token file at {path}") from None
    if not path.is_file():
        raise StartRefused(f"{path} is not a regular file")
    if info.st_mode & 0o077:
        raise StartRefused(f"{path} may be read by others; make it 0600 or 0400")
    token = path.read_text(encoding="utf-8").strip()
    if not token.startswith("cfr_") or len(token) > 200 or any(c.isspace() for c in token):
        raise StartRefused(f"{path} does not hold a runner token")
    return token


@dataclass(frozen=True)
class RunnerSettings:
    url: str
    token: str = field(repr=False)
    state_dir: Path
    work_dir: Path
    engines: tuple[str, ...]
    claim_wait: int = CLAIM_WAIT_SECONDS
    #: The stages this slot takes (the checks slot: verify); empty for all.
    stages: tuple[str, ...] = ()


def _server_engines() -> set[str]:
    """The engines a server runner starts: ACP on the server, and shipped in
    the engine image its containers are made of."""
    return {name for name, spec in ENGINES.items() if spec.launch.get(Placement.SERVER)
            is Launch.ACP and name in IMAGE_ENGINES}


def settings_from_env(env: Mapping[str, str]) -> RunnerSettings:
    refuse_secrets(env)
    missing = [n for n in (ENV_URL, ENV_TOKEN_FILE, ENV_STATE_DIR, ENV_WORK_DIR, ENV_ENGINES)
               if not env.get(n, "").strip()]
    if missing:
        raise StartRefused("set " + ", ".join(missing))
    url = env[ENV_URL].strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username \
            or parts.password or parts.query or parts.fragment:
        raise StartRefused(f"{ENV_URL} is http(s)://host[:port][/path], with no credentials")
    engines = tuple(dict.fromkeys(e.strip() for e in env[ENV_ENGINES].split(",") if e.strip()))
    unknown = sorted(set(engines) - _server_engines())
    if unknown:
        raise StartRefused(f"not engines a server runner starts: {', '.join(unknown)} "
                           f"(it starts {', '.join(sorted(_server_engines()))})")
    state = _private_dir(Path(env[ENV_STATE_DIR].strip()), ENV_STATE_DIR)
    work = _private_dir(Path(env[ENV_WORK_DIR].strip()), ENV_WORK_DIR)
    if state == work or state.is_relative_to(work) or work.is_relative_to(state):
        raise StartRefused("the state directory and the work directory are apart: no run "
                           "may reach the runner's own state")
    files = [f.strip() for f in env[ENV_TOKEN_FILE].split(",") if f.strip()]
    token = read_token(Path(files[0]))
    return RunnerSettings(url=url, token=token, state_dir=state, work_dir=work, engines=engines)


def slots_from_env(env: Mapping[str, str]) -> list[RunnerSettings]:
    """Every slot the environment names: one per token file of
    :data:`ENV_TOKEN_FILE` (the first in the state directory itself, the
    others in ``slot-<n>`` under it), and the checks slot of
    :data:`ENV_CHECKS_TOKEN_FILE` (``checks``), each its own server runner."""
    first = settings_from_env(env)
    files = [f.strip() for f in env[ENV_TOKEN_FILE].split(",") if f.strip()]
    slots = [first]
    for n, file in enumerate(files[1:], start=1):
        slots.append(replace(first, token=read_token(Path(file)),
                             state_dir=_private_dir(first.state_dir / f"slot-{n}",
                                                    ENV_STATE_DIR)))
    checks = env.get(ENV_CHECKS_TOKEN_FILE, "").strip()
    if checks:
        slots.append(replace(first, token=read_token(Path(checks)),
                             state_dir=_private_dir(first.state_dir / "checks", ENV_STATE_DIR),
                             stages=(Stage.VERIFY.value,)))
    if len({s.token for s in slots}) != len(slots):
        raise StartRefused("each slot is a server runner of its own: give each token file "
                           "another runner's token (analyzer factory add-server-runner)")
    return slots


def engine_host_client(env: Mapping[str, str]) -> EngineHostClient:
    """engine-host's client from the runner's environment; StartRefused when
    its secret cannot be read by this user."""
    try:
        return EngineHostClient.from_env(env)
    except (OSError, ValueError) as exc:
        raise StartRefused(
            f"engine-host's shared secret cannot be read ({type(exc).__name__}) by uid "
            f"{os.getuid()} gid {os.getgid()} (groups {sorted(os.getgroups())}): the file "
            "is engine-host's, readable by its group; give the runner that group "
            "(group_add) and mount the secret read-only") from None


async def check_engine_host(client: EngineHostClient) -> None:
    """Refuse to start unless engine-host answers its health check with this
    runner's secret: without it no engine can run anywhere but here."""
    try:
        await client.health()
    except EngineHostError as exc:
        raise StartRefused(
            f"engine-host does not answer ({exc}): a server runner runs every engine in a "
            "container engine-host makes for its run, and none in its own process") from None


def container_launcher(client: EngineHostClient) -> LauncherFactory:
    """Each run's launcher: its own engine container, through engine-host."""

    async def launch(claim: Claim, tree: Path, spool: Path) -> ContainerLauncher:
        return await ContainerLauncher.open(
            client, run_id=claim.run_id, lease=claim.lease, worktree=tree,
            deadline_seconds=claim.deadline_seconds, spool_dir=spool,
            checks=claim.stage is Stage.VERIFY)

    return launch


def container_sandbox(client: EngineHostClient) -> SandboxOpener:
    """Each IMPLEMENT run's sandbox for the agent's commands (src/factory/sandbox.py):
    a checks run of its own, through engine-host."""

    async def open_sandbox(claim: Claim, tree: Path, spool: Path) -> ContainerLauncher:
        return await ContainerLauncher.open(
            client, run_id=sandbox_run_id(claim.run_id), lease=claim.lease, worktree=tree,
            deadline_seconds=claim.deadline_seconds, spool_dir=spool, checks=True,
            sandbox=True)

    return open_sandbox


async def serve(settings: RunnerSettings, *, cfg: WorkConfig,
                http: httpx.AsyncClient | None = None, once: bool = False) -> None:
    """Claim and work runs until ``cfg.stopping`` is set (or, with ``once``,
    after the first claim that is answered). Raises :class:`RunnerRefused`
    when the instance will not have this runner."""
    with hold_state_dir(settings.state_dir):
        await _serve(settings, cfg, http, once)


async def _serve(settings: RunnerSettings, cfg: WorkConfig, http: httpx.AsyncClient | None,
                 once: bool) -> None:
    client = RunnerClient(settings.url, settings.token, state_dir=settings.state_dir,
                          http=http, claim_wait=settings.claim_wait)
    failures = 0
    try:
        while not cfg.stopping.is_set():
            claiming = asyncio.create_task(client.claim(list(settings.engines),
                                                        list(settings.stages)))
            stopping = asyncio.create_task(cfg.stopping.wait())
            await asyncio.wait({claiming, stopping}, return_when=asyncio.FIRST_COMPLETED)
            stopping.cancel()
            if not claiming.done():
                # Stopped while the claim waits: its nonce stays on disk, so a
                # run it took for an answer that never came is handed to the
                # next start.
                claiming.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await claiming
                break
            try:
                claim = claiming.result()
            except RunnerRefused:
                raise
            except (httpx.HTTPError, ApiError, ValueError) as exc:
                delay = RETRY_SECONDS[min(failures, len(RETRY_SECONDS) - 1)]
                failures += 1
                logger.warning("factory_runner_claim_failed err=%s retry_in=%s",
                               type(exc).__name__, delay)
                await asyncio.sleep(delay)
                continue
            failures = 0
            if claim is None:
                with contextlib.suppress(httpx.HTTPError):
                    await client.runner_heartbeat()
            else:
                logger.info("factory_runner_claimed run=%s stage=%s", claim.run_id, claim.stage)
                try:
                    status = await work_claim(client, claim, cfg)
                except RunnerRefused:
                    raise
                except Exception:  # noqa: BLE001 — one run's failure is not the process's
                    # The run is left to the lease sweeper; the next claim goes out.
                    logger.exception("factory_runner_run_failed run=%s", claim.run_id)
                    status = None
                logger.info("factory_runner_finished run=%s status=%s", claim.run_id, status)
            if once:
                break
    finally:
        await client.aclose()


def main(env: Mapping[str, str] | None = None) -> int:
    """Run the process. Returns its exit status."""
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    env = os.environ if env is None else env
    try:
        slots = slots_from_env(env)
        refuse_project_env()
        if not gitops.is_wired():
            raise StartRefused(
                "factory git is not installed in this build: the runner starts through "
                "`analyzer factory runner`, which installs the product's SafeGit "
                "(src.repos.safe_git.install_factory_git); a build without that module "
                "cannot run git for the factory")
        if gitops.installed_role() != "runner":
            raise StartRefused(
                "factory git is installed for another role than the server runner's "
                f"({gitops.installed_role() or 'none'}): the runner's has no transport and "
                "no `bundle create`; `analyzer factory runner` installs it with "
                "install_factory_git(role=\"runner\")")
        client = engine_host_client(env)
    except StartRefused as exc:
        logger.error("factory_runner_refused_to_start: %s", exc)
        return 2

    async def run() -> None:
        try:
            await check_engine_host(client)
            cfg = WorkConfig(work_dir=slots[0].work_dir, launcher=container_launcher(client),
                             sandbox=container_sandbox(client))
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGTERM, signal.SIGINT):
                # Only the main thread takes signals (a test runs this in another).
                with contextlib.suppress(RuntimeError):
                    loop.add_signal_handler(sig, cfg.stopping.set)
            logger.info("factory_runner_slots general=%d checks=%d",
                        sum(1 for s in slots if not s.stages),
                        sum(1 for s in slots if s.stages))
            await asyncio.gather(*(serve(slot, cfg=cfg) for slot in slots))
        finally:
            await client.aclose()

    try:
        asyncio.run(run())
    except StartRefused as exc:
        logger.error("factory_runner_refused_to_start: %s", exc)
        return 2
    except RunnerRefused as exc:
        logger.error("factory_runner_refused: %s", exc)
        return 3
    return 0


__all__ = [
    "ALLOWED_ENV",
    "ENV_CHECKS_TOKEN_FILE",
    "FORBIDDEN_ENV",
    "PROJECT_ENV_FILE",
    "SECRET_NAME",
    "RunnerSettings",
    "StartRefused",
    "check_engine_host",
    "container_launcher",
    "container_sandbox",
    "engine_host_client",
    "main",
    "hold_state_dir",
    "read_token",
    "refuse_project_env",
    "refuse_secrets",
    "serve",
    "settings_from_env",
    "slots_from_env",
]
