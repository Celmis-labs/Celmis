"""Stopping a run so that its work is kept (design §15.9, §16.7 item 6).

When the factory has to stop work it did not finish (a person's access is
taken away, a workspace's factory is switched off, the licence is about to
end), cancelling the run outright throws away what the agent wrote: the
runner is refused on its next call and its tree goes with the container.
Instead a run a SERVER runner holds is asked to stop:

* a run no runner has claimed yet (``pending``) has nothing to keep and is
  cancelled at once, with the reason;
* a run a runner holds (``active``, ``awaiting_input``) keeps its lease and
  gets ``result.stop = {"reason", "by", "at"}``; its MCP token and its model
  key go at once, since the agent is being stopped. Its runner's next heartbeat
  is answered ``stop`` with the reason (src/ee/factory/runner_service.py); an
  implementation then uploads the series of what the agent wrote so far and
  reports the run ``cancelled`` with it, and the instance pushes that series
  to the attempt's ``refs/celmis/…`` ref, where no CI runs
  (src/ee/factory/winddown.py). Whatever the runner reports, a run asked to
  stop ends ``cancelled``: an implementation that finished just then is not
  taken on to a pull request.

A run asked to stop that is not handed back within :data:`STOP_GRACE_SECONDS`
is cancelled by the wind-down worker, and a runner that stops sending
heartbeats is marked stale by the lease sweeper as before.

A run on a runner that is itself being revoked cannot report anything, and
is cancelled at once by its caller (src/factory/access.py).
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

import sqlalchemy as sa

from src.factory.states import RUN_HELD, RunStatus

#: Where the request to stop is kept on a held run: ``factory_runs.result``,
#: which is empty until the run reports.
STOP_KEY = "stop"
#: How long a runner has to hand back a run it was asked to stop.
STOP_GRACE_SECONDS = 600


def requested(run) -> str | None:  # noqa: ANN001
    """The reason ``run`` was asked to stop, or None."""
    stop = (run.result or {}).get(STOP_KEY) if isinstance(run.result, dict) else None
    if isinstance(stop, dict) and stop.get("reason"):
        return str(stop["reason"])
    return None


@dataclass(frozen=True)
class Stopped:
    #: Runs no runner held, cancelled at once.
    cancelled: tuple[str, ...] = ()
    #: Runs a runner holds, asked to stop and hand their work back.
    asked: tuple[str, ...] = ()
    #: The MCP tokens of both, revoked: a stopped agent reads nothing more.
    token_ids: tuple[str, ...] = ()

    @property
    def run_ids(self) -> tuple[str, ...]:
        return self.cancelled + self.asked


def request_stop(session, run_ids: Iterable[str], *, reason: str, by: str,
                 now: datetime | None = None) -> Stopped:
    """Stop each live run of ``run_ids``: a pending one is cancelled with
    ``reason``, a held one is asked to stop. Each change is one conditional
    UPDATE, so a claim or a result that lands meanwhile is not overwritten.
    The MCP tokens of both are revoked. The caller commits, then calls
    :func:`forget` with what this returned."""
    from src.db.models import FactoryRun
    from src.factory import run_token
    from src.factory.transitions import transition

    now = now or datetime.now(UTC)
    reason = reason[:500]
    cancelled: list[str] = []
    asked: list[str] = []
    held = [s.value for s in RUN_HELD]
    for run_id in dict.fromkeys(run_ids):
        if transition(session, FactoryRun, run_id, expected=RunStatus.PENDING.value,
                      target=RunStatus.CANCELLED, values={"status_reason": reason}, now=now):
            cancelled.append(run_id)
            continue
        run = session.get(FactoryRun, run_id, populate_existing=True)
        if run is None or run.status not in held or requested(run) is not None:
            continue
        marker = {STOP_KEY: {"reason": reason, "by": by, "at": now.isoformat()}}
        moved = session.execute(
            sa.update(FactoryRun)
            .where(FactoryRun.id == run_id, FactoryRun.status.in_(held))
            .values(result=marker, status_reason=f"stopping: {reason}"[:500])
            .execution_options(synchronize_session=False)).rowcount
        if moved == 1:
            asked.append(run_id)
    tokens = run_token.revoke_run_tokens(session, cancelled + asked, by=by, now=now)
    session.flush()
    return Stopped(tuple(cancelled), tuple(asked), tuple(tokens))


def forget(stopped: Stopped, *, background: bool = False) -> None:
    """After the commit: stop trusting the revoked MCP tokens in this process,
    and delete the runs' model keys (the agent is stopped; the runner needs
    only its lease to hand the work back). Never raises."""
    from src.factory import model_key, run_token

    # The rows are revoked; the cache and the keys expire on their own.
    with contextlib.suppress(Exception):
        run_token.forget(list(stopped.token_ids))
    with contextlib.suppress(Exception):
        model_key.forget_run_keys(list(stopped.run_ids), background=background)


def live_runs(session, *, workspace_id: str | None = None, where: Iterable = ()) -> list[str]:
    """Ids of the live runs (pending, active, awaiting input), of one workspace
    or of every workspace."""
    from src.db.models import FactoryRun
    from src.factory.states import RUN_LIVE

    query = sa.select(FactoryRun.id).where(
        FactoryRun.status.in_([s.value for s in RUN_LIVE]), *where)
    if workspace_id is not None:
        query = query.where(FactoryRun.workspace_id == workspace_id)
    return list(session.scalars(query.order_by(FactoryRun.created_at)))


__all__ = ["STOP_GRACE_SECONDS", "STOP_KEY", "Stopped", "forget", "live_runs", "request_stop",
           "requested"]
