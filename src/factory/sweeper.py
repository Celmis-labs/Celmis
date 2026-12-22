"""The lease sweeper (design §17.7 item 7).

A runner that holds a run (ACTIVE, or AWAITING_INPUT while a person answers)
sends a heartbeat. One that stops — a laptop closed, a container killed —
leaves a run that holds its task for ever, since at most one run of a task is
live. Every :data:`SWEEP_EVERY_SECONDS` this marks such runs STALE: no
heartbeat for :func:`stale_after_seconds` (``CELMIS_FACTORY_LEASE_SECONDS``,
120 by default: four missed heartbeats at the runner's 30 s). A STALE run is
finished: its lease is void, a runner that comes back is refused, its MCP
token is revoked and its model key deleted, and the task decides on a new attempt (§17.7 item 6).

Each run moves through :func:`src.factory.transitions.transition` with the
cutoff in the UPDATE itself, so a heartbeat that lands between the read and
the write keeps its run, and two API replicas sweeping at once mark a run
stale once.

This is not ``mark_orphaned_sessions`` (src/agent/runner.py), which tidies
the in-app agent's sessions once at start-up.
"""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa

from src.factory.states import RUN_HELD, RunStatus

logger = logging.getLogger(__name__)

SWEEP_EVERY_SECONDS = 30.0
DEFAULT_STALE_AFTER_SECONDS = 120
_ENV_STALE_AFTER = "CELMIS_FACTORY_LEASE_SECONDS"
STALE_REASON = "no heartbeat from the runner"

_TASK: asyncio.Task | None = None


def stale_after_seconds() -> int:
    try:
        value = int(os.environ.get(_ENV_STALE_AFTER, "") or DEFAULT_STALE_AFTER_SECONDS)
    except ValueError:
        value = DEFAULT_STALE_AFTER_SECONDS
    # Never below two sweeps: a run is not stale between two of its heartbeats.
    return max(int(2 * SWEEP_EVERY_SECONDS), value)


def _last_sign_of_life():
    from src.db.models import FactoryRun

    return sa.func.coalesce(FactoryRun.heartbeat_at, FactoryRun.started_at, FactoryRun.created_at)


def sweep_stale_runs(session, *, now: datetime | None = None,
                     stale_after: int | None = None,
                     reason: str = STALE_REASON) -> list[str]:
    """Mark every held run without a heartbeat since the cutoff STALE (with
    ``reason``), revoke its MCP token, commit. Returns the ids of the runs it
    marked."""
    from src.db.models import FactoryRun
    from src.factory import model_key, run_token
    from src.factory.transitions import transition

    now = now or datetime.now(UTC)
    cutoff = now - timedelta(seconds=stale_after if stale_after is not None
                             else stale_after_seconds())
    held = [s.value for s in RUN_HELD]
    candidates = session.execute(sa.select(FactoryRun.id, FactoryRun.status).where(
        FactoryRun.status.in_(held), _last_sign_of_life() < cutoff)).all()
    marked: list[str] = []
    for run_id, status in candidates:
        if transition(session, FactoryRun, run_id, expected=status, target=RunStatus.STALE,
                      where=[_last_sign_of_life() < cutoff],
                      values={"status_reason": reason}, now=now):
            marked.append(run_id)
    revoked = run_token.revoke_run_tokens(session, marked, by="factory:lease-sweeper", now=now)
    session.commit()
    run_token.forget(revoked)
    model_key.forget_run_keys(marked)
    return marked


#: Every this many sweeps, also the run keys LiteLLM still holds for runs
#: that ended or are gone (src/factory/model_key.py: sweep_orphans): one
#: /model/info call, every ten minutes.
ORPHAN_SWEEP_EVERY = 20
_sweeps = 0


def _sweep_once() -> list[str]:
    from sqlalchemy.orm import Session

    from src.access.resolver import _sync_engine

    global _sweeps
    _sweeps += 1
    with Session(_sync_engine()) as s:
        marked = sweep_stale_runs(s)
        if _sweeps % ORPHAN_SWEEP_EVERY == 1:
            from src.factory import model_key

            model_key.sweep_orphans(s)
        return marked


#: Why a run held when the API started with the factory off was ended.
OFF_REASON = "the Software Factory is off on this server (CELMIS_FACTORY_ENABLED)"


def wind_down(session, *, now: datetime | None = None) -> list[str]:
    """With the factory off there is no runner API, so a run held when it was
    turned off can never send a heartbeat or a result, and no sweeper runs to
    notice. Once, at start-up: end every held run STALE (:data:`OFF_REASON`),
    revoke its MCP token, and delete the run keys LiteLLM still holds for
    runs that ended. Nothing, not even a call to LiteLLM, on an installation
    that has never had a run. Returns the ids of the runs it ended."""
    from src.db.models import FactoryRun
    from src.factory import model_key

    if session.execute(sa.select(FactoryRun.id).limit(1)).first() is None:
        return []
    now = now or datetime.now(UTC)
    marked = sweep_stale_runs(session, now=now, stale_after=0, reason=OFF_REASON)
    model_key.sweep_orphans(session, now=now)
    return marked


def wind_down_once() -> list[str]:
    """:func:`wind_down` on an engine of its own, disposed after (it runs once,
    on a thread, and leaves the process's shared engine as it found it).
    Nothing without a database configured. Never raises."""
    from sqlalchemy.orm import Session

    from src.db.session import get_database_url

    if not os.environ.get("DATABASE_URL", "").strip():
        return []
    try:
        engine = sa.create_engine(get_database_url().replace(
            "postgresql+asyncpg://", "postgresql+psycopg://"), pool_pre_ping=True)
        try:
            with Session(engine) as s:
                marked = wind_down(s)
        finally:
            engine.dispose()
    except Exception as exc:  # noqa: BLE001 — the next start tries again
        logger.warning("factory_wind_down_failed err=%s", type(exc).__name__)
        return []
    if marked:
        logger.info("factory_runs_ended_while_off count=%d runs=%s", len(marked), ",".join(marked))
    return marked


async def _run_forever() -> None:
    while True:
        try:
            marked = await asyncio.to_thread(_sweep_once)
            if marked:
                logger.info("factory_runs_stale count=%d runs=%s", len(marked), ",".join(marked))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — the next sweep tries again
            logger.warning("factory_lease_sweep_failed err=%s", type(exc).__name__)
        await asyncio.sleep(SWEEP_EVERY_SECONDS)


def start_lease_sweeper() -> None:
    """Start the sweep on the running loop. Idempotent."""
    global _TASK
    if _TASK is not None and not _TASK.done():
        return
    _TASK = asyncio.get_event_loop().create_task(_run_forever(), name="factory-lease-sweeper")
    logger.info("factory_lease_sweeper_started every=%ss stale_after=%ss",
                SWEEP_EVERY_SECONDS, stale_after_seconds())


def stop_lease_sweeper() -> None:
    """For tests and shutdown."""
    global _TASK
    if _TASK is not None and not _TASK.done():
        _TASK.cancel()
    _TASK = None


__all__ = ["DEFAULT_STALE_AFTER_SECONDS", "OFF_REASON", "STALE_REASON", "SWEEP_EVERY_SECONDS",
           "start_lease_sweeper", "stale_after_seconds", "stop_lease_sweeper",
           "sweep_stale_runs", "wind_down", "wind_down_once"]
