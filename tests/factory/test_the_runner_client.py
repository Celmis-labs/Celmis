"""The server runner's protocol client (src/factory/runner_client.py) and its
process (src/factory/runner.py), against a scripted API (httpx.MockTransport).

Held here: the claim nonce lives in a 0600 file of the runner's own state
directory, is reused after an aborted request, a 5xx and a restart, and is
forgotten only on a 200 or a 204; every request names the protocol version;
the runner, not the engine, numbers a run's events, and one uploader sends
them in order and resends from what the API says it holds; a 409 on the
heartbeat is a stop; the process refuses an environment with a secret in it.
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from src.factory.protocol import (
    CLAIM_WAIT_SECONDS,
    PROTOCOL_HEADER,
    PROTOCOL_VERSION,
    Event,
    EventType,
)
from src.factory.runner import (
    FORBIDDEN_ENV,
    StartRefused,
    hold_state_dir,
    read_token,
    refuse_project_env,
    refuse_secrets,
    settings_from_env,
    slots_from_env,
    state_is_held,
)
from src.factory.runner_client import (
    MAX_BATCH_BYTES,
    NONCE_FILE,
    READ_MARGIN_SECONDS,
    RUN_IS_OVER,
    RUNNER_REFUSED,
    EventUploader,
    RunnerClient,
    RunnerRefused,
    heartbeat_loop,
)

RUN = "0b0e5f9c-1d1e-4c1f-9a43-5d1f6c1e2a3b"
LEASE = "L" * 32
TOKEN = "cfr_" + "t" * 40


def _client(tmp_path: Path, handler, **kw) -> RunnerClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://api")
    state = tmp_path / "state"
    state.mkdir(exist_ok=True, mode=0o700)
    return RunnerClient("http://api", TOKEN, state_dir=state, http=http, **kw)


def _event(seq: int, text: str = "x") -> Event:
    return Event(seq=seq, type=EventType.MESSAGE, at=datetime.now(UTC).isoformat(), text=text)


# ─── the claim nonce ─────────────────────────────────────────────────


async def test_the_nonce_is_kept_until_a_claim_is_answered_and_survives_a_restart(tmp_path):
    seen: list[str] = []
    answers = iter(["drop", 503, 204, 204])

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers[PROTOCOL_HEADER] == str(PROTOCOL_VERSION)
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        seen.append(json.loads(request.content)["nonce"])
        answer = next(answers)
        if answer == "drop":
            raise httpx.ReadError("the answer was lost on the way")
        return httpx.Response(answer)

    client = _client(tmp_path, handler)
    with pytest.raises(httpx.ReadError):
        await client.claim(["opencode"])
    nonce_file = tmp_path / "state" / NONCE_FILE
    assert stat.S_IMODE(nonce_file.stat().st_mode) == 0o600
    # A restart: a new client over the same state directory.
    client = _client(tmp_path, handler)
    with pytest.raises(Exception, match="503"):
        await client.claim(["opencode"])
    assert await client.claim(["opencode"]) is None          # 204: answered
    assert not nonce_file.exists()
    assert await client.claim(["opencode"]) is None
    assert seen[0] == seen[1] == seen[2] != seen[3]


async def test_an_aborted_claim_keeps_its_nonce_for_the_retry(tmp_path):
    seen: list[str] = []
    entered = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content)["nonce"])
        if len(seen) == 1:
            entered.set()
            await asyncio.sleep(60)
        return httpx.Response(204)

    client = _client(tmp_path, handler)
    task = asyncio.create_task(client.claim(["opencode"]))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert (tmp_path / "state" / NONCE_FILE).exists()
    assert await client.claim(["opencode"]) is None
    assert seen[0] == seen[1]


async def test_a_refused_runner_is_told_so(tmp_path):
    for status in (401, 403, 426):
        client = _client(tmp_path, lambda _r, s=status: httpx.Response(s, json={"detail": "no"}))
        with pytest.raises(RunnerRefused):
            await client.claim(["opencode"])


async def test_an_instance_with_no_runner_api_stops_the_runner(tmp_path):
    """A 404 on the claim: the factory is off there (CELMIS_FACTORY_ENABLED)
    or not licensed. A stop the operator has to lift, not a retry for ever."""
    client = _client(tmp_path, lambda _r: httpx.Response(404, json={"detail": "Not Found"}))
    with pytest.raises(RunnerRefused, match="CELMIS_FACTORY_ENABLED"):
        await client.claim(["claude-code"])


async def test_a_claim_answer_the_runner_cannot_read_keeps_its_nonce(tmp_path):
    """A 200 whose body this runner cannot read (an API of another version)
    is asked for again with the same nonce: the run it took is not left held."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content)["nonce"])
        return httpx.Response(200, json={"run_id": RUN, "something_new": True})

    client = _client(tmp_path, handler)
    with pytest.raises(ValueError):
        await client.claim(["opencode"])
    assert (tmp_path / "state" / NONCE_FILE).exists()
    with pytest.raises(ValueError):
        await client.claim(["opencode"])
    assert seen[0] == seen[1]


def test_a_claim_outwaits_its_long_poll(tmp_path):
    client = RunnerClient("http://api", TOKEN, state_dir=tmp_path)
    assert client._http.timeout.read == CLAIM_WAIT_SECONDS + READ_MARGIN_SECONDS
    assert client._http.follow_redirects is False
    assert TOKEN not in repr(client)


# ─── the run's events ────────────────────────────────────────────────


async def test_the_runner_numbers_the_events_and_sends_them_in_order(tmp_path):
    batches: list[list[int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["lease"] == LEASE
        seqs = [e["seq"] for e in body["events"]]
        batches.append(seqs)
        return httpx.Response(200, json={"stored_through": seqs[-1]})

    uploader = EventUploader(_client(tmp_path, handler), RUN, LEASE, batch=2)
    # Whatever the engine numbered them, they go out 0, 1, 2, … in the order given.
    for seq, text in ((7, "a"), (7, "b"), (3, "c"), (0, "d"), (99, "e")):
        uploader.add(_event(seq, text))
    uploader.start()
    assert await uploader.flush(5)
    await uploader.close()
    assert [e.seq for e in uploader.events] == [0, 1, 2, 3, 4]
    assert [e.text for e in uploader.events] == ["a", "b", "c", "d", "e"]
    assert batches == [[0, 1], [2, 3], [4]]


async def test_a_gap_is_resent_from_what_the_api_holds(tmp_path):
    batches: list[list[int]] = []
    held = {"through": -1, "lose_once": True}

    def handler(request: httpx.Request) -> httpx.Response:
        seqs = [e["seq"] for e in json.loads(request.content)["events"]]
        batches.append(seqs)
        if seqs[0] > held["through"] + 1:
            return httpx.Response(409, json={"detail": {"message": "gap",
                                                        "stored_through": held["through"]}})
        if held["lose_once"] and seqs[0] == 0:
            # The API stored only the first of them (a batch cut short).
            held["lose_once"] = False
            held["through"] = 0
            return httpx.Response(200, json={"stored_through": 0})
        held["through"] = seqs[-1]
        return httpx.Response(200, json={"stored_through": seqs[-1]})

    uploader = EventUploader(_client(tmp_path, handler), RUN, LEASE)
    for i in range(4):
        uploader.add(_event(100 + i))
    uploader.start()
    assert await uploader.flush(5)
    await uploader.close()
    assert batches == [[0, 1, 2, 3], [1, 2, 3]]
    assert held["through"] == 3


async def test_a_409_gap_resends_from_the_seq_it_names(tmp_path):
    batches: list[list[int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seqs = [e["seq"] for e in json.loads(request.content)["events"]]
        batches.append(seqs)
        if seqs == [3]:
            # The API holds only up to 1 (a replica that answered earlier lost
            # the rest): it refuses the gap and says where to resend from.
            return httpx.Response(409, json={"detail": {"message": "gap", "stored_through": 1}})
        return httpx.Response(200, json={"stored_through": seqs[-1]})

    uploader = EventUploader(_client(tmp_path, handler), RUN, LEASE)
    for i in range(3):
        uploader.add(_event(i))
    uploader.start()
    assert await uploader.flush(5)
    uploader.add(_event(0))
    assert await uploader.flush(5)
    await uploader.close()
    assert batches == [[0, 1, 2], [3], [2, 3]]


async def test_an_uploader_stops_when_the_run_is_over(tmp_path):
    def handler(_r: httpx.Request) -> httpx.Response:
        return httpx.Response(409, json={"detail": {"message": "the run is over",
                                                    "status": "stale"}})

    uploader = EventUploader(_client(tmp_path, handler), RUN, LEASE)
    uploader.add(_event(0))
    uploader.start()
    assert not await uploader.flush(5)
    assert uploader.over
    await uploader.close()


def _sizes_refused_over(limit: int, batches: list[list[int]], refused: list[int]):
    """An API whose body limit is ``limit`` bytes, as the middleware's is."""
    def handler(request: httpx.Request) -> httpx.Response:
        if len(request.content) > limit:
            refused.append(len(request.content))
            return httpx.Response(413, json={"detail": f"request body too large (limit {limit})"})
        seqs = [e["seq"] for e in json.loads(request.content)["events"]]
        batches.append(seqs)
        return httpx.Response(200, json={"stored_through": seqs[-1]})
    return handler


async def test_a_batch_stays_under_the_api_s_body_limit(tmp_path):
    batches: list[list[int]] = []
    refused: list[int] = []
    uploader = EventUploader(_client(tmp_path, _sizes_refused_over(1024 * 1024, batches,
                                                                   refused)), RUN, LEASE)
    # 200 events of 15 000 characters: 3 MB, one batch if only the count held.
    for i in range(200):
        uploader.add(_event(i, "x" * 15_000))
    uploader.start()
    assert await uploader.flush(10)
    await uploader.close()
    assert refused == [] and len(batches) > 1
    assert [s for b in batches for s in b] == list(range(200))
    assert MAX_BATCH_BYTES < 1024 * 1024


async def test_a_batch_the_api_refuses_as_too_large_is_halved(tmp_path):
    batches: list[list[int]] = []
    refused: list[int] = []
    uploader = EventUploader(_client(tmp_path, _sizes_refused_over(100_000, batches, refused)),
                             RUN, LEASE, max_bytes=10**9, retry=(0,))
    for i in range(40):
        uploader.add(_event(i, "y" * 10_000))
    uploader.start()
    assert await uploader.flush(10)
    await uploader.close()
    assert refused                       # it was refused, and then it went in halves
    assert [s for b in batches for s in b] == list(range(40))
    assert uploader.acked == 39


async def test_an_event_the_api_refuses_is_replaced_and_the_rest_still_go(tmp_path):
    stored: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        events = json.loads(request.content)["events"]
        if any(e["text"] == "poison" for e in events):
            return httpx.Response(422, json={"detail": "invalid"})
        stored.extend(events)
        return httpx.Response(200, json={"stored_through": events[-1]["seq"]})

    uploader = EventUploader(_client(tmp_path, handler), RUN, LEASE, retry=(0,))
    for text in ("a", "poison", "c", "d"):
        uploader.add(_event(0, text))
    uploader.start()
    assert await uploader.flush(5)
    await uploader.close()
    assert [e["seq"] for e in stored] == [0, 1, 2, 3]
    assert [e["text"] for e in stored][::2] == ["a", "c"] and stored[3]["text"] == "d"
    assert stored[1]["type"] == "error" and "refused" in stored[1]["text"]


async def test_the_data_plane_tries_again_after_a_lost_answer(tmp_path):
    tries = {"put": 0, "get": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        kind = request.method.lower()
        tries[kind] += 1
        if tries[kind] == 1:
            raise httpx.ReadError("the answer was lost on the way")
        if tries[kind] == 2:
            return httpx.Response(503)
        if kind == "put":
            return httpx.Response(200, json={"sha256": "a" * 64, "bytes": 3})
        return httpx.Response(200, content=b"bundle bytes")

    client = _client(tmp_path, handler, retry=(0, 0, 0))
    assert await client.put_patch(RUN, LEASE, "app", b"abc") == "a" * 64
    dest = tmp_path / "b.bundle"
    size = await client.download_bundle(f"/api/factory/runner/runs/{RUN}/bundles/app", LEASE,
                                        dest, max_bytes=1000)
    assert size == len(b"bundle bytes") and dest.read_bytes() == b"bundle bytes"
    assert tries == {"put": 3, "get": 3}


async def test_an_upload_refused_for_good_is_not_tried_again(tmp_path):
    tries: list[int] = []

    def handler(_r: httpx.Request) -> httpx.Response:
        tries.append(1)
        return httpx.Response(413, json={"detail": "too large"})

    client = _client(tmp_path, handler, retry=(0, 0, 0))
    with pytest.raises(Exception, match="413"):
        await client.put_patch(RUN, LEASE, "app", b"abc")
    assert len(tries) == 1


# ─── the heartbeat ───────────────────────────────────────────────────


async def test_a_409_on_the_heartbeat_is_a_stop(tmp_path):
    answers = iter([httpx.Response(200, json={"action": "continue", "message": ""}),
                    httpx.Response(200, json={"action": "steer", "message": "allow"}),
                    httpx.Response(409, json={"detail": {"message": "the run is over"}})])
    stops: list[str] = []
    steers: list[str] = []

    async def on_stop(why: str) -> None:
        stops.append(why)

    async def on_steer(message: str) -> None:
        steers.append(message)

    client = _client(tmp_path, lambda _r: next(answers))
    await asyncio.wait_for(heartbeat_loop(client, RUN, LEASE, on_stop=on_stop,
                                          on_steer=on_steer, every=0), 5)
    assert steers == ["allow"]
    assert stops == [RUN_IS_OVER]


async def test_a_stop_from_the_instance_stops_the_loop(tmp_path):
    stops: list[str] = []

    async def on_stop(why: str) -> None:
        stops.append(why)

    async def on_steer(_m: str) -> None:
        raise AssertionError("no steer")

    client = _client(tmp_path, lambda _r: httpx.Response(
        200, json={"action": "stop", "message": "a person cancelled the run"}))
    await asyncio.wait_for(heartbeat_loop(client, RUN, LEASE, on_stop=on_stop,
                                          on_steer=on_steer, every=0), 5)
    assert stops == ["a person cancelled the run"]


async def test_a_409_asking_for_the_heartbeat_again_is_not_a_stop(tmp_path):
    answers = iter([
        httpx.Response(409, json={"detail": "the run changed while this report was written; "
                                            "send it again"}),
        httpx.Response(200, json={"action": "stop", "message": "a person cancelled the run"})])
    stops: list[str] = []

    async def on_stop(why: str) -> None:
        stops.append(why)

    async def on_steer(_m: str) -> None:
        raise AssertionError("no steer")

    client = _client(tmp_path, lambda _r: next(answers))
    await asyncio.wait_for(heartbeat_loop(client, RUN, LEASE, on_stop=on_stop,
                                          on_steer=on_steer, every=0), 5)
    assert stops == ["a person cancelled the run"]


async def test_a_heartbeat_answer_nobody_expected_does_not_end_the_loop(tmp_path):
    answers = iter([httpx.Response(200, text="<html>a proxy's page</html>"),
                    httpx.Response(200, json={"action": "dance"}),
                    httpx.Response(200, json={"action": "stop", "message": "done"})])
    stops: list[str] = []

    async def on_stop(why: str) -> None:
        stops.append(why)

    async def on_steer(_m: str) -> None:
        raise AssertionError("no steer")

    client = _client(tmp_path, lambda _r: next(answers))
    await asyncio.wait_for(heartbeat_loop(client, RUN, LEASE, on_stop=on_stop,
                                          on_steer=on_steer, every=0), 5)
    assert stops == ["done"]


async def test_a_refused_runner_stops_the_run_before_the_loop_ends(tmp_path):
    stops: list[str] = []

    async def on_stop(why: str) -> None:
        stops.append(why)

    async def on_steer(_m: str) -> None:
        raise AssertionError("no steer")

    client = _client(tmp_path, lambda _r: httpx.Response(401, json={"detail": "revoked"}))
    with pytest.raises(RunnerRefused):
        await asyncio.wait_for(heartbeat_loop(client, RUN, LEASE, on_stop=on_stop,
                                              on_steer=on_steer, every=0), 5)
    assert stops == [RUNNER_REFUSED]


# ─── the process's environment ───────────────────────────────────────


def _env(tmp_path: Path, **over: str) -> dict[str, str]:
    token = tmp_path / "secret" / "token"
    token.parent.mkdir(exist_ok=True, mode=0o700)
    token.write_text(TOKEN + "\n")
    token.chmod(0o600)
    env = {"CELMIS_RUNNER_URL": "http://api:8000", "CELMIS_RUNNER_TOKEN_FILE": str(token),
           "CELMIS_RUNNER_STATE_DIR": str(tmp_path / "state"),
           "CELMIS_RUNNER_WORK_DIR": str(tmp_path / "work"),
           "CELMIS_RUNNER_ENGINES": "claude-code,opencode"}
    env.update(over)
    return env


def test_a_clean_environment_starts(tmp_path):
    settings = settings_from_env(_env(tmp_path))
    assert settings.token == TOKEN and TOKEN not in repr(settings)
    assert settings.engines == ("claude-code", "opencode")
    assert stat.S_IMODE(settings.state_dir.stat().st_mode) == 0o700


@pytest.mark.parametrize("name", ["DATABASE_URL", "CREDENTIAL_MASTER_KEY", "GITHUB_TOKEN",
                                  "GITLAB_TOKEN", "BITBUCKET_TOKEN", "LITELLM_MASTER_KEY"])
def test_an_environment_with_a_secret_is_refused(tmp_path, name):
    assert name in FORBIDDEN_ENV
    with pytest.raises(StartRefused, match=name):
        refuse_secrets({"PATH": "/usr/bin", name: "x"})
    # Set at all is refused: an empty value has no business here either.
    with pytest.raises(StartRefused, match=name):
        settings_from_env(_env(tmp_path, **{name: ""}))


#: Every secret .env.example names that the API holds, by the name it has there.
_EXAMPLE_SECRETS = (
    "CELMIS_MASTER_KEY", "CELMIS_OPS_TOKEN", "SANDBOX_TOKEN", "POSTGRES_PASSWORD",
    "CELMIS_JWT_SECRET_PREVIOUS", "MCP_JWT_SECRET_PREVIOUS", "LITELLM_SALT_KEY",
    "NEXTAUTH_SECRET", "AUTH_OIDC_CLIENT_SECRET", "GOOGLE_CLIENT_SECRET",
    "REVIEW_WEBHOOK_SECRET", "REVIEW_GITLAB_TOKEN", "REVIEW_BITBUCKET_SECRET", "SMTP_PASSWORD",
    "VAPID_PRIVATE_KEY", "EMBEDDING_API_KEY", "GRAFANA_ADMIN_PASSWORD", "CELMIS_LICENSE_KEY",
    "LITELLM_DB", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "HOMEBREW_GITHUB_API_TOKEN",
    "some_db_password",
)


@pytest.mark.parametrize("name", _EXAMPLE_SECRETS)
def test_a_secret_named_anything_is_refused(name):
    with pytest.raises(StartRefused, match=name):
        refuse_secrets({"PATH": "/usr/bin", name: "x"})


def test_what_is_not_a_secret_starts():
    refuse_secrets({"PATH": "/usr/bin", "HOME": "/tmp", "LC_ALL": "C.UTF-8", "GPG_KEY": "A0B1",
                    "CELMIS_RUNNER_TOKEN_FILE": "/run/celmis/runner-token",
                    "CELMIS_RUNNER_URL": "http://api:8000", "PYTHONPATH": "/app",
                    "CELMIS_ENGINE_HOST_URL": "http://engine-host:8910",
                    "CELMIS_ENGINE_HOST_SECRET_FILE": "/workspace/engine-host/secret"})


def test_a_url_with_a_password_is_refused_whatever_it_is_called():
    with pytest.raises(StartRefused, match="REDIS_URL"):
        refuse_secrets({"REDIS_URL": "redis://default:hunter2@redis:6379/0"})


def test_the_runner_does_not_start_where_it_can_read_the_project_s_env(tmp_path):
    env_file = tmp_path / ".env"
    refuse_project_env(env_file)                 # none there
    env_file.write_text("CELMIS_MASTER_KEY=x\n")
    with pytest.raises(StartRefused, match="secrets"):
        refuse_project_env(env_file)


def test_two_runners_do_not_share_a_state_directory(tmp_path):
    with (hold_state_dir(tmp_path), pytest.raises(StartRefused, match="another runner"),
          hold_state_dir(tmp_path)):
        pass
    with hold_state_dir(tmp_path):        # free again once the first is gone
        pass


def test_the_runner_is_healthy_while_it_holds_its_state_directory(tmp_path):
    assert not state_is_held(tmp_path)            # never started
    with hold_state_dir(tmp_path):
        assert state_is_held(tmp_path)
    assert not state_is_held(tmp_path)            # stopped: the lock file stays, unheld


def test_the_token_comes_from_a_file_only_its_owner_reads(tmp_path):
    env = _env(tmp_path)
    path = Path(env["CELMIS_RUNNER_TOKEN_FILE"])
    path.chmod(0o644)
    with pytest.raises(StartRefused, match="read by others"):
        read_token(path)
    path.chmod(0o600)
    path.write_text("not a token")
    with pytest.raises(StartRefused, match="does not hold"):
        read_token(path)
    with pytest.raises(StartRefused, match="set CELMIS_RUNNER_TOKEN_FILE"):
        settings_from_env({**env, "CELMIS_RUNNER_TOKEN_FILE": ""})


@pytest.mark.parametrize("over", [
    {"CELMIS_RUNNER_URL": "http://user:pw@api:8000"},
    {"CELMIS_RUNNER_URL": "file:///etc/passwd"},
    {"CELMIS_RUNNER_ENGINES": "codex"},           # not in the engine image
    {"CELMIS_RUNNER_ENGINES": "grok-build"},      # nor this one
    {"CELMIS_RUNNER_ENGINES": "nope"},
    {"CELMIS_RUNNER_ENGINES": ""},
])
def test_a_setting_that_cannot_work_is_refused(tmp_path, over):
    with pytest.raises(StartRefused):
        settings_from_env(_env(tmp_path, **over))


def test_the_state_directory_is_apart_from_the_runs(tmp_path):
    with pytest.raises(StartRefused, match="apart"):
        settings_from_env(_env(tmp_path, CELMIS_RUNNER_STATE_DIR=str(tmp_path / "work" / "s")))
    shared = tmp_path / "shared"
    shared.mkdir(mode=0o777)
    shared.chmod(0o777)
    with pytest.raises(StartRefused, match="written by others"):
        settings_from_env(_env(tmp_path, CELMIS_RUNNER_STATE_DIR=str(shared)))


# ─── engine-host, where every engine runs ────────────────────────────


def test_the_server_runner_starts_the_engines_the_engine_image_ships():
    from src.factory.engine_image import IMAGE_ENGINES
    from src.factory.runner import _server_engines

    assert _server_engines() == set(IMAGE_ENGINES) == {"claude-code", "opencode"}


def test_an_engine_host_secret_this_user_cannot_read_stops_the_start(tmp_path):
    from src.factory.runner import engine_host_client

    with pytest.raises(StartRefused, match="group_add") as exc:
        engine_host_client({"CELMIS_ENGINE_HOST_SECRET_FILE": str(tmp_path / "missing")})
    assert f"uid {os.getuid()}" in str(exc.value)


async def test_an_engine_host_that_does_not_answer_stops_the_start():
    from src.factory.engine_container import EngineHostClient
    from src.factory.runner import check_engine_host

    def down(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to engine-host")

    for transport in (httpx.MockTransport(down),
                      httpx.MockTransport(lambda _r: httpx.Response(401, json={"detail": "no"})),
                      httpx.MockTransport(lambda _r: httpx.Response(200, json={"ok": False}))):
        client = EngineHostClient("http://engine-host:8910", "s" * 40, transport=transport)
        try:
            with pytest.raises(StartRefused, match="engine-host does not answer"):
                await check_engine_host(client)
        finally:
            await client.aclose()
    ok = EngineHostClient("http://engine-host:8910", "s" * 40, transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"ok": True, "runs": 0})
        if r.url.path == "/v1/health" and r.headers["authorization"] == "Bearer " + "s" * 40
        else httpx.Response(404)))
    try:
        await check_engine_host(ok)
    finally:
        await ok.aclose()


def test_the_client_needs_only_the_protocol_and_httpx_to_import():
    """The desktop companion vendors this module with src.factory.protocol and
    passes its own httpx client; nothing else of the server may be imported
    at module level."""
    import ast

    import src.factory.runner_client as module

    tree = ast.parse(Path(module.__file__).read_text())
    top = {n.module for n in tree.body if isinstance(n, ast.ImportFrom) and n.module}
    top |= {a.name for n in tree.body if isinstance(n, ast.Import) for a in n.names}
    assert {m for m in top if m.startswith("src")} == {"src.factory.protocol"}


def _token_file(tmp_path: Path, name: str, token: str) -> str:
    path = tmp_path / "secret" / name
    path.parent.mkdir(exist_ok=True, mode=0o700)
    path.write_text(token + "\n")
    path.chmod(0o600)
    return str(path)


def test_each_token_file_is_a_slot_and_the_checks_slot_takes_verify_only(tmp_path):
    env = _env(tmp_path)
    second = _token_file(tmp_path, "second", "cfr_" + "s" * 40)
    checks = _token_file(tmp_path, "checks", "cfr_" + "c" * 40)
    env["CELMIS_RUNNER_TOKEN_FILE"] += f", {second}"
    env["CELMIS_RUNNER_CHECKS_TOKEN_FILE"] = checks
    first, other, verify = slots_from_env(env)
    assert (first.token, first.stages) == (TOKEN, ())
    assert other.token == "cfr_" + "s" * 40 and other.stages == ()
    assert verify.token == "cfr_" + "c" * 40 and verify.stages == ("verify",)
    assert other.state_dir == first.state_dir / "slot-1"
    assert verify.state_dir == first.state_dir / "checks"
    assert stat.S_IMODE(verify.state_dir.stat().st_mode) == 0o700
    assert first.work_dir == other.work_dir == verify.work_dir
    assert slots_from_env(_env(tmp_path)) == [settings_from_env(_env(tmp_path))]


def test_two_slots_with_one_runner_s_token_are_refused(tmp_path):
    env = _env(tmp_path)
    env["CELMIS_RUNNER_CHECKS_TOKEN_FILE"] = env["CELMIS_RUNNER_TOKEN_FILE"]
    with pytest.raises(StartRefused, match="server runner of its own"):
        slots_from_env(env)


async def test_the_checks_slot_asks_for_verify_runs_only(tmp_path):
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(204)

    client = _client(tmp_path, handler)
    assert await client.claim(["claude-code"], ["verify"]) is None
    assert await client.claim(["claude-code"]) is None
    assert seen[0]["stages"] == ["verify"] and "stages" not in seen[1]
