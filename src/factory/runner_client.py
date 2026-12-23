"""The server runner's side of the runner protocol, over HTTP (design §5.1, §17.4).

The API's side is src/ee/factory/runner_api.py; the shapes are
src/factory/protocol.py. Every request carries the runner's token as a bearer
header and :data:`~src.factory.protocol.PROTOCOL_HEADER`; nothing here follows
a redirect, so the token never travels to an address nobody configured.

THE CLAIM NONCE (:class:`NonceStore`)
    A claim is a long poll, and its answer can be lost: the connection drops,
    the process is killed while the answer travels. The API hands a retry with
    the SAME nonce the run it took for the lost answer (under a new lease), and
    a claim with another nonce nothing while the runner holds a run. So the
    nonce is made once, written to a 0600 file in the runner's own state
    directory before the request goes out, sent unchanged by every retry, and
    forgotten only when an answer arrives that settles the claim: 200 (a run)
    or 204 (none). An aborted request, a 5xx, a timeout and a restart of the
    process all keep it.

THE EVENT SEQUENCE (:class:`EventUploader`)
    ``seq`` is per run, from 0, with no gaps, and the API refuses a gap. The
    numbers an engine puts on its events are not trusted for it: the uploader
    numbers every event it is given in the order it is given them, keeps them,
    and one task per run sends them in batches, in order. An answer saying the
    API holds fewer than were sent (409 with ``stored_through``) makes it send
    again from there; one saying the run is over stops it. A batch is kept
    under :data:`MAX_BATCH_BYTES` (the API's body limit is a megabyte), and one
    the API refuses for good (413, 422) is halved; a single event it refuses
    is replaced, at the same seq, by an error event saying so, so the
    sequence has no gap and the events after it still go.

THE HEARTBEAT (:func:`heartbeat_loop`)
    Every :data:`HEARTBEAT_SECONDS` while the run is worked. The answer is a
    :class:`~src.factory.protocol.Control`: ``stop`` stops the run, ``steer``
    passes a person's message to the engine. A 409 that says the run is over
    (it went stale, was cancelled, the person it works for lost access) and a
    404 (it is not this runner's any more) are a stop; a 409 that asks for the
    heartbeat again (the run changed while it was written) is retried. A
    refused runner (401, 403, 426) stops the run, then ends the loop with
    :class:`RunnerRefused`; any other failure is logged and the next beat goes.

THE DATA PLANE
    A bundle download and a series or transcript upload are retried after a
    transport error or a transient answer (5xx, 429): an upload replaces the
    whole file, so sending it again is safe.

The result goes last, after every event is acknowledged and every patch
series is uploaded: the API checks the series a result names against what it
holds.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import secrets
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from src.factory.protocol import (
    CLAIM_WAIT_SECONDS,
    LEASE_HEADER,
    MAX_EVENTS_PER_BATCH,
    PROTOCOL_HEADER,
    PROTOCOL_VERSION,
    Claim,
    Control,
    Event,
    EventType,
    LocalResult,
    RunnerHeartbeat,
    ServerResult,
)

logger = logging.getLogger(__name__)

BASE = "/api/factory/runner"
#: The runner's heartbeat on a run; the sweeper marks a run stale after four
#: missed ones (src/factory/sweeper.py).
HEARTBEAT_SECONDS = 30.0
#: A claim's read timeout is the long poll plus this much.
READ_MARGIN_SECONDS = 15.0
#: How long the client waits before it asks again after a failed request.
RETRY_SECONDS = (1.0, 2.0, 5.0, 10.0)
#: The most bytes of events one batch carries: under the API's 1 MiB body
#: limit for the runner's JSON routes (src/api/middleware.py), with room.
MAX_BATCH_BYTES = 768 * 1024
NONCE_FILE = "claim-nonce"
#: The message of the stop a heartbeat answered 409 or 404 is turned into.
RUN_IS_OVER = "the run is over"
#: The message of the stop a refused runner (401, 403, 426) is turned into.
RUNNER_REFUSED = "the instance refuses this runner"
_NONCE = re.compile(r"[A-Za-z0-9_-]{16,128}")


#: Why the process stops when the instance answers 404 to a claim.
NO_RUNNER_API = ("the instance serves no runner API: the Software Factory is off there "
                 "(CELMIS_FACTORY_ENABLED) or its licence does not grant `factory`")


class RunnerRefused(RuntimeError):
    """The instance will not take this runner: a revoked or wrong token (401),
    an owner without access (403), a protocol it does not speak (426), no
    runner API at all (404 on a claim). Only a person can change that, so the
    process stops."""


class RunOver(Exception):  # noqa: N818 — a state the runner acts on, not a fault
    """The run is over or no longer this runner's: stop working on it."""


class ApiError(RuntimeError):
    """An answer the client did not expect. Transient unless it says otherwise."""

    def __init__(self, what: str, status: int, detail: Any = None) -> None:
        super().__init__(f"{what}: HTTP {status}")
        self.status = status
        self.detail = detail

    @property
    def permanent(self) -> bool:
        """Sending the same request again gets the same answer: a 4xx other
        than a timeout, a rate limit or a 409 asking for it again (the run
        changed while the request was written)."""
        return 400 <= self.status < 500 and self.status not in (408, 409, 429)


# ─── the claim nonce ─────────────────────────────────────────────────


class NonceStore:
    """The nonce of the claim in flight, in a 0600 file of ``state_dir``.

    ``state_dir`` is the runner's own (never a run's directory and never the
    agent's), so nothing an agent writes can set the nonce a claim is retried
    with."""

    def __init__(self, state_dir: Path) -> None:
        self.path = Path(state_dir) / NONCE_FILE

    def current(self) -> str:
        """The nonce of the claim not yet answered, or a new one, written
        before it is returned."""
        try:
            kept = self.path.read_text(encoding="ascii").strip()
        except (FileNotFoundError, UnicodeDecodeError):
            kept = ""
        if _NONCE.fullmatch(kept):
            return kept
        nonce = secrets.token_urlsafe(32)
        # mkstemp makes the file 0600; replacing is atomic, so a reader never
        # sees half a nonce.
        with tempfile.NamedTemporaryFile("w", dir=self.path.parent, prefix=".nonce-",
                                         delete=False, encoding="ascii") as fh:
            fh.write(nonce)
            tmp = Path(fh.name)
        tmp.replace(self.path)
        return nonce

    def clear(self) -> None:
        """The claim was answered (200 or 204): the next one is a new claim."""
        self.path.unlink(missing_ok=True)


# ─── the client ──────────────────────────────────────────────────────


def _detail(response: httpx.Response) -> Any:
    try:
        return response.json().get("detail")
    except (ValueError, AttributeError):
        return None


class RunnerClient:
    """One runner's HTTP client. ``http`` may be given (tests pass one over
    the app's ASGI transport); otherwise one is made for ``base_url``."""

    def __init__(self, base_url: str, token: str, *, state_dir: Path,
                 http: httpx.AsyncClient | None = None,
                 claim_wait: int = CLAIM_WAIT_SECONDS,
                 retry: tuple[float, ...] = RETRY_SECONDS) -> None:
        if not 0 <= claim_wait <= CLAIM_WAIT_SECONDS:
            raise ValueError(f"a claim waits 0 to {CLAIM_WAIT_SECONDS} seconds")
        self.claim_wait = claim_wait
        #: The waits between tries of a data-plane request.
        self.retry = retry
        self.nonces = NonceStore(state_dir)
        self._headers = {"Authorization": f"Bearer {token}",
                         PROTOCOL_HEADER: str(PROTOCOL_VERSION)}
        self._own = http is None
        if http is None:
            # The egress-checked client, allowed this one host: the instance.
            # Imported here, not at the top: a client outside this repository
            # (the desktop companion) passes its own `http` and needs nothing
            # beyond this module, src.factory.protocol and httpx.
            from src.http import build_async_client
            http = build_async_client(
                base_url=base_url, follow_redirects=False,
                extra_allowed_hosts=[urlsplit(base_url).hostname or ""],
                # The read timeout outlasts the long poll, or every empty claim
                # would end as a timeout and look like a lost answer.
                timeout=httpx.Timeout(connect=10.0,
                                      read=CLAIM_WAIT_SECONDS + READ_MARGIN_SECONDS,
                                      write=60.0, pool=10.0))
        self._http = http

    def __repr__(self) -> str:
        return "RunnerClient(…)"

    async def aclose(self) -> None:
        if self._own:
            await self._http.aclose()

    def _lease(self, lease: str) -> dict[str, str]:
        return {**self._headers, LEASE_HEADER: lease}

    async def _post(self, path: str, body: dict, **kw: Any) -> httpx.Response:
        return await self._http.post(f"{BASE}{path}", json=body, headers=self._headers, **kw)

    @staticmethod
    def _refused(response: httpx.Response) -> None:
        if response.status_code in (401, 403, 426):
            raise RunnerRefused(f"the instance refuses this runner (HTTP {response.status_code}): "
                                f"{_detail(response)}")

    # ── claim and the runner's own heartbeat ──────────────────────

    async def claim(self, engines: list[str], stages: list[str] | None = None) -> Claim | None:
        """At most one run (of ``stages`` only, when given). The nonce is kept
        until a 200 or a 204 arrives; a transport error is raised with it
        kept, for the caller to retry."""
        nonce = self.nonces.current()
        body: dict = {"engines": list(engines), "nonce": nonce}
        if stages:
            body["stages"] = list(stages)
        r = await self._post("/claim", body, params={"wait": self.claim_wait})
        if r.status_code == 204:
            self.nonces.clear()
            return None
        if r.status_code == 200:
            # Validated before the nonce goes: an answer this runner cannot
            # read (an API of another version) is asked for again with the
            # same nonce, so the run it took is not left held by nobody.
            claim = Claim.model_validate(r.json())
            self.nonces.clear()
            return claim
        self._refused(r)
        if r.status_code == 404:
            # No runner API at all: the factory is off on the instance
            # (CELMIS_FACTORY_ENABLED) or its licence does not grant it. Only
            # the operator changes that, so the process stops, not retries.
            raise RunnerRefused(NO_RUNNER_API)
        raise ApiError("claim", r.status_code, _detail(r))

    async def whoami(self) -> dict:
        """The runner the token belongs to, changing nothing; ApiError (401,
        426) when the instance does not take it."""
        r = await self._http.get(f"{BASE}/whoami", headers=self._headers)
        self._refused(r)
        if r.status_code != 200:
            raise ApiError("whoami", r.status_code, _detail(r))
        return r.json()

    async def runner_heartbeat(self, holding: list[str] | None = None) -> None:
        """The runner is alive. ``holding``, when given, is every run it works
        now (an empty list on its first heartbeat after it starts): a run the
        API counts as held by it and not among them ends stale."""
        body = None if holding is None else RunnerHeartbeat(holding=holding).model_dump()
        r = await self._http.post(f"{BASE}/heartbeat", headers=self._headers, json=body)
        self._refused(r)

    # ── one run ───────────────────────────────────────────────────

    async def heartbeat(self, run_id: str, lease: str) -> Control:
        """The run's Control. A 404, and a 409 that says the run is over (its
        detail is an object), are a stop; a 409 asking for the heartbeat again
        (its detail is a sentence) is an :class:`ApiError`, retried."""
        r = await self._post(f"/runs/{run_id}/heartbeat", {"lease": lease})
        if r.status_code == 200:
            return Control.model_validate(r.json())
        detail = _detail(r)
        if r.status_code == 404 or (r.status_code == 409 and isinstance(detail, dict)):
            return Control(action="stop", message=RUN_IS_OVER)
        self._refused(r)
        raise ApiError("heartbeat", r.status_code, detail)

    async def send_events(self, run_id: str, lease: str, events: list[Event]) -> int:
        """Send ``events``; returns the highest seq the API holds. Raises
        :class:`RunOver` when the run is over."""
        body = {"lease": lease, "events": [e.model_dump(mode="json") for e in events]}
        r = await self._post(f"/runs/{run_id}/events", body)
        if r.status_code == 200:
            return int(r.json()["stored_through"])
        detail = _detail(r)
        if r.status_code == 409 and isinstance(detail, dict) and "stored_through" in detail:
            return int(detail["stored_through"])
        if r.status_code == 404 or (r.status_code == 409 and isinstance(detail, dict)):
            raise RunOver(str(detail))
        self._refused(r)
        raise ApiError("events", r.status_code, detail)

    async def result(self, run_id: str, result: ServerResult | LocalResult) -> str:
        """Report the result; returns the status the run finished in."""
        r = await self._post(f"/runs/{run_id}/result", result.model_dump(mode="json"))
        if r.status_code == 200:
            return str(r.json().get("status", ""))
        detail = _detail(r)
        if r.status_code == 404 or (r.status_code == 409 and isinstance(detail, dict)):
            raise RunOver(str(detail))
        self._refused(r)
        raise ApiError("result", r.status_code, detail)

    # ── the run's data plane ──────────────────────────────────────

    async def _retrying(self, what: str, call: Callable[[], Awaitable[Any]]) -> Any:
        """``call()``, tried again after a transport error or a transient
        answer, :attr:`retry` times; the last failure is raised."""
        waits = iter(self.retry)
        while True:
            try:
                return await call()
            except (httpx.HTTPError, ApiError) as exc:
                if isinstance(exc, ApiError) and exc.permanent:
                    raise
                delay = next(waits, None)
                if delay is None:
                    raise
                logger.warning("factory_runner_retry what=%s err=%s retry_in=%s", what,
                               type(exc).__name__, delay)
                await asyncio.sleep(delay)

    async def download_bundle(self, url: str, lease: str, dest: Path, *, max_bytes: int) -> int:
        """Stream the bundle at ``url`` (a path on this instance) into
        ``dest``; returns its size. Refused past ``max_bytes``; a download
        cut short is started again from the beginning."""
        if not url.startswith(f"{BASE}/runs/"):
            raise ValueError("a bundle is fetched from this instance's runner API only")

        async def once() -> int:
            dest.unlink(missing_ok=True)
            return await self._download(url, lease, dest, max_bytes)

        return await self._retrying("bundle", once)

    async def _download(self, url: str, lease: str, dest: Path, max_bytes: int) -> int:
        size = 0
        async with self._http.stream("GET", url, headers=self._lease(lease)) as r:
            if r.status_code != 200:
                await r.aread()
                if r.status_code == 409:
                    raise RunOver("the run is over")
                self._refused(r)
                raise ApiError("bundle", r.status_code, _detail(r))
            with dest.open("xb") as fh:
                async for chunk in r.aiter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise ValueError(f"the bundle is larger than {max_bytes} bytes")
                    fh.write(chunk)
        return size

    async def _put(self, path: str, lease: str, data: bytes, what: str) -> str:
        async def once() -> str:
            r = await self._http.put(f"{BASE}{path}", content=data,
                                     headers={**self._lease(lease),
                                              "Content-Type": "application/octet-stream"})
            if r.status_code == 200:
                return str(r.json()["sha256"])
            if r.status_code in (404, 409):
                raise RunOver(f"{what}: HTTP {r.status_code}")
            self._refused(r)
            raise ApiError(what, r.status_code, _detail(r))

        # The upload replaces the whole file: sending it again is safe.
        return await self._retrying(what, once)

    async def put_patch(self, run_id: str, lease: str, slug: str, data: bytes) -> str:
        return await self._put(f"/runs/{run_id}/patches/{slug}", lease, data, "patch")

    async def put_transcript(self, run_id: str, lease: str, data: bytes) -> str:
        return await self._put(f"/runs/{run_id}/transcript", lease, data, "transcript")

    async def get_transcript(self, run_id: str, lease: str) -> bytes | None:
        async def once() -> bytes | None:
            r = await self._http.get(f"{BASE}/runs/{run_id}/transcript",
                                     headers=self._lease(lease))
            if r.status_code == 200:
                return r.content
            if r.status_code == 404:
                return None
            if r.status_code == 409:
                raise RunOver("transcript: the run is over")
            self._refused(r)
            raise ApiError("transcript", r.status_code, _detail(r))

        return await self._retrying("transcript", once)


class HttpSessionStore:
    """The engine's transcript of one run, kept by the API (design §17.4
    item 6: a SessionStore over HTTP instead of a database). JSON lines of
    the run's normalised events."""

    def __init__(self, client: RunnerClient, run_id: str, lease: str) -> None:
        self._client, self._run, self._lease = client, run_id, lease

    async def save(self, events: list[Event]) -> str:
        data = "".join(json.dumps(e.model_dump(mode="json"), ensure_ascii=False) + "\n"
                       for e in events).encode("utf-8")
        return await self._client.put_transcript(self._run, self._lease, data)

    async def load(self) -> list[Event]:
        data = await self._client.get_transcript(self._run, self._lease)
        if not data:
            return []
        return [Event.model_validate_json(line) for line in data.splitlines() if line.strip()]


# ─── the run's events ────────────────────────────────────────────────


class EventUploader:
    """Owns one run's event sequence: numbers each event it is given, and one
    task sends them in order. Not thread-safe; one event loop."""

    def __init__(self, client: RunnerClient, run_id: str, lease: str, *,
                 batch: int = MAX_EVENTS_PER_BATCH,
                 max_bytes: int = MAX_BATCH_BYTES,
                 retry: tuple[float, ...] = RETRY_SECONDS) -> None:
        self._client, self._run, self._lease = client, run_id, lease
        self._batch = max(1, min(batch, MAX_EVENTS_PER_BATCH))
        self._max_bytes = max(1, max_bytes)
        #: The most events the next batch carries: halved by a batch the API
        #: refused for good, back to ``batch`` after one it took.
        self._limit = self._batch
        self._retry = retry
        self.events: list[Event] = []
        self._sizes: list[int] = []
        #: The highest seq the API said it holds.
        self.acked = -1
        self.over = False
        #: Set when the instance refused this runner while events were sent.
        self.refused: RunnerRefused | None = None
        self._wake = asyncio.Event()
        self._idle = asyncio.Event()
        self._idle.set()
        self._task: asyncio.Task[None] | None = None

    def add(self, event: Event) -> Event:
        """Take ``event``, numbered as the next of this run whatever seq it
        came with."""
        numbered = event.model_copy(update={"seq": len(self.events)})
        self._keep(numbered)
        self._idle.clear()
        self._wake.set()
        return numbered

    def _keep(self, event: Event, at: int | None = None) -> None:
        size = len(event.model_dump_json()) + 1
        if at is None:
            self.events.append(event)
            self._sizes.append(size)
        else:
            self.events[at], self._sizes[at] = event, size

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._send_all(), name=f"events-{self._run}")

    def _chunk(self) -> list[Event]:
        """The next batch: from the first event the API does not hold, at most
        ``_limit`` events and :data:`MAX_BATCH_BYTES` of them (one event at
        least, whatever its size)."""
        start = self.acked + 1
        size, end = 0, start
        while end < len(self.events) and end - start < self._limit:
            if end > start and size + self._sizes[end] > self._max_bytes:
                break
            size += self._sizes[end]
            end += 1
        return self.events[start:end]

    def _refused_for_good(self, chunk: list[Event], exc: ApiError) -> None:
        """The API will never take ``chunk`` as it is: send half of it, or
        put an error event in the place of the one event it refuses."""
        if len(chunk) > 1:
            self._limit = max(1, len(chunk) // 2)
            return
        refused = chunk[0]
        if refused.data.get("kind") == "refused_event":
            # Even the stand-in is refused: nothing this runner sends will do.
            logger.error("factory_runner_events_refused run=%s status=%s", self._run, exc.status)
            self.over = True
            return
        logger.warning("factory_runner_event_left_out run=%s seq=%s status=%s", self._run,
                       refused.seq, exc.status)
        self._keep(Event(seq=refused.seq, type=EventType.ERROR, at=refused.at,
                         text=f"a {refused.type.value} event the API refused (HTTP {exc.status}) "
                              "was left out",
                         data={"kind": "refused_event"}), at=refused.seq)

    async def _send_all(self) -> None:
        failures = 0
        while not self.over:
            if self.acked >= len(self.events) - 1:
                self._idle.set()
                self._wake.clear()
                await self._wake.wait()
                continue
            chunk = self._chunk()
            try:
                stored = await self._client.send_events(self._run, self._lease, chunk)
            except RunOver:
                self.over = True
                break
            except RunnerRefused as exc:
                self.refused = exc
                self.over = True
                break
            except ApiError as exc:
                if exc.permanent:
                    self._refused_for_good(chunk, exc)
                    continue
                failures = await self._wait(failures, exc)
                continue
            except Exception as exc:  # noqa: BLE001 — the uploader outlives any one answer
                failures = await self._wait(failures, exc)
                continue
            failures = 0
            self._limit = self._batch
            # What the API holds, whatever it was sent: a resend starts there.
            self.acked = min(max(stored, -1), len(self.events) - 1)
        self._idle.set()

    async def _wait(self, failures: int, exc: Exception) -> int:
        delay = self._retry[min(failures, len(self._retry) - 1)] if self._retry else 0
        logger.warning("factory_runner_events_retry run=%s err=%s", self._run,
                       type(exc).__name__)
        await asyncio.sleep(delay)
        return failures + 1

    async def flush(self, timeout: float = 60.0) -> bool:
        """Wait until every event is acknowledged (or the run is over).
        Returns whether they all were."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._idle.wait(), timeout)
        return self.acked >= len(self.events) - 1

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task


async def heartbeat_loop(client: RunnerClient, run_id: str, lease: str, *,
                         on_stop: Callable[[str], Awaitable[None]],
                         on_steer: Callable[[str], Awaitable[None]],
                         every: float = HEARTBEAT_SECONDS) -> None:
    """Heartbeat until cancelled or told to stop (``on_stop`` is called once,
    then the loop ends). A failed heartbeat, whatever failed, is tried again
    at the next beat; a refused runner stops the run, then the loop raises
    :class:`RunnerRefused`."""
    while True:
        try:
            control = await client.heartbeat(run_id, lease)
        except RunnerRefused:
            await on_stop(RUNNER_REFUSED)
            raise
        except Exception as exc:  # noqa: BLE001 — a heartbeat never ends the loop by failing
            logger.warning("factory_runner_heartbeat_failed run=%s err=%s", run_id,
                           type(exc).__name__)
        else:
            if control.action == "stop":
                await on_stop(control.message or "stopped by the instance")
                return
            if control.action == "steer" and control.message:
                try:
                    await on_steer(control.message)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("factory_runner_steer_failed run=%s err=%s", run_id,
                                   type(exc).__name__)
        await asyncio.sleep(every)


__all__ = [
    "HEARTBEAT_SECONDS",
    "MAX_BATCH_BYTES",
    "NONCE_FILE",
    "NO_RUNNER_API",
    "RUNNER_REFUSED",
    "RUN_IS_OVER",
    "ApiError",
    "EventUploader",
    "HttpSessionStore",
    "NonceStore",
    "RunOver",
    "RunnerClient",
    "RunnerRefused",
    "heartbeat_loop",
]
