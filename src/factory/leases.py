"""When the API believes a runner (design §5.1, §15.2).

A run is handed to one runner by one claim, and the claim hands out a LEASE:
an unguessable token of which only the hash is stored on the run. Every later
message from the runner carries it. A report is accepted only when all three
hold:

  * it comes from the runner the run was handed to (the runner's own token
    authenticated the request);
  * the run is not finished (a run that went STALE, was cancelled or ended
    takes nothing more: a new attempt is a new run with its own lease);
  * the lease is that run's lease.

Events carry a per-run ``seq`` from 0 with no gaps. A batch that starts at or
below what is stored is a resend: what is already stored is dropped, the rest
is new. A batch that starts above ``last_seq + 1`` means events were lost on
the way; it is refused, and the answer says where to resend from.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from src.factory.protocol import Event, EventBatch
from src.factory.states import RUN_FINISHED, RunStatus


class StaleLease(PermissionError):
    """Not this run's runner, not this run's lease, or the run is over."""


class SeqGap(ValueError):
    """Events between what is stored and this batch never arrived."""

    def __init__(self, stored_through: int) -> None:
        super().__init__(f"events after seq {stored_through} are missing; resend from there")
        self.stored_through = stored_through


def new_lease() -> tuple[str, str]:
    """(token for the runner, hash for the run row)."""
    token = secrets.token_urlsafe(24)
    return token, lease_hash(token)


def lease_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def check_report(*, run_status: RunStatus | str, run_runner_id: str | None,
                 run_lease_hash: str, runner_id: str, lease: str) -> None:
    """Raise StaleLease unless this runner may report on this run now."""
    if RunStatus(run_status) in RUN_FINISHED:
        raise StaleLease("the run is over")
    if run_runner_id is None or not hmac.compare_digest(run_runner_id, runner_id):
        raise StaleLease("the run was not handed to this runner")
    if not run_lease_hash or not hmac.compare_digest(run_lease_hash, lease_hash(lease)):
        raise StaleLease("not this run's lease")


def new_events(last_seq: int, batch: EventBatch) -> list[Event]:
    """The events of ``batch`` not yet stored, given the run's ``last_seq``."""
    first = batch.events[0].seq
    if first > last_seq + 1:
        raise SeqGap(last_seq)
    return [e for e in batch.events if e.seq > last_seq]


__all__ = ["SeqGap", "StaleLease", "check_report", "lease_hash", "new_events", "new_lease"]
