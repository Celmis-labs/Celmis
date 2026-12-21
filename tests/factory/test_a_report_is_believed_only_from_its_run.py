"""When the API believes a runner: its own run, that run's lease, a run not
over; and events with no gaps, so a lost batch is noticed, not skipped."""

from __future__ import annotations

import pytest

from src.factory.leases import (
    SeqGap,
    StaleLease,
    check_report,
    lease_hash,
    new_events,
    new_lease,
)
from src.factory.protocol import EventBatch
from src.factory.states import RUN_FINISHED, RunStatus


def _ok(**over):
    token, hashed = new_lease()
    args = dict(run_status="active", run_runner_id="runner-1", run_lease_hash=hashed,
                runner_id="runner-1", lease=token)
    args.update(over)
    check_report(**args)


def test_the_run_s_own_runner_with_its_lease_is_believed() -> None:
    _ok()
    _ok(run_status="awaiting_input")


def test_leases_are_unguessable_and_kept_only_as_a_hash() -> None:
    (a, ha), (b, hb) = new_lease(), new_lease()
    assert a != b and ha != hb and len(a) >= 22
    assert ha == lease_hash(a) and a not in ha


def test_an_older_attempt_s_lease_is_refused() -> None:
    old, _ = new_lease()
    with pytest.raises(StaleLease, match="lease"):
        _ok(lease=old)


def test_another_runner_is_refused_even_with_the_lease() -> None:
    with pytest.raises(StaleLease, match="runner"):
        _ok(runner_id="runner-2")
    with pytest.raises(StaleLease, match="runner"):
        _ok(run_runner_id=None)


@pytest.mark.parametrize("status", sorted(RUN_FINISHED))
def test_a_finished_run_takes_nothing_more(status) -> None:
    with pytest.raises(StaleLease, match="over"):
        _ok(run_status=status)


def test_a_run_without_a_lease_believes_nobody() -> None:
    with pytest.raises(StaleLease):
        _ok(run_lease_hash="")


def _batch(*seqs):
    return EventBatch.model_validate({"lease": "L" * 32, "events": [
        {"seq": n, "type": "message", "at": "t"} for n in seqs]})


def test_a_resent_batch_stores_only_what_is_new() -> None:
    assert [e.seq for e in new_events(-1, _batch(0, 1, 2))] == [0, 1, 2]
    assert [e.seq for e in new_events(1, _batch(0, 1, 2, 3))] == [2, 3]
    assert new_events(3, _batch(0, 1)) == []


def test_a_gap_is_refused_with_where_to_resend_from() -> None:
    with pytest.raises(SeqGap) as gap:
        new_events(1, _batch(5, 6))
    assert gap.value.stored_through == 1


def test_stale_is_not_a_way_back() -> None:
    assert RunStatus.STALE in RUN_FINISHED
