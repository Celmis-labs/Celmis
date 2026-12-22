"""The runner protocol is strict and bounded: a runner is a client the API does
not control, and a local one is code on somebody's laptop. The Claim says
where it runs, so the contract itself refuses the wrong mix."""

from __future__ import annotations

import math

import pytest
from pydantic import TypeAdapter, ValidationError

from src.factory.protocol import (
    INT4_MAX,
    INT8_MAX,
    MAX_EVENTS_PER_BATCH,
    MAX_TEXT,
    Claim,
    EventBatch,
    Heartbeat,
    LocalResult,
    RegisterIn,
    Result,
    ResultRefused,
    ServerResult,
    Stage,
    Usage,
    check_result,
    plan_sha256,
)

SHA = "a" * 40
LEASE = "L" * 32
PLAN = "1. do it"
BUNDLE = {"slug": "o/r", "base_sha": SHA, "bundle_url": "/api/factory/runs/r1/bundle"}
REMOTE = {"slug": "o/r", "base_sha": SHA, "remote_url": "git@github.com:o/r.git"}
PLANNED = dict(plan=PLAN, plan_sha256=plan_sha256(PLAN), allowed_paths=["src/**"],
               snapshot_hash="c" * 64)


def _claim(**over):
    base = dict(
        run_id="r1", lease=LEASE, task_id="t1", placement="server", stage="plan",
        engine="claude-code", model_source="api_key", title="Fix it", budget_usd=2.0,
        deadline_seconds=600, repos=[BUNDLE],
    )
    base.update(over)
    return Claim.model_validate(base)


def _local(**over):
    return _claim(placement="local", repos=[REMOTE], **over)


def test_unknown_fields_are_refused() -> None:
    with pytest.raises(ValidationError):
        EventBatch.model_validate({"lease": LEASE, "events": [
            {"seq": 0, "type": "message", "at": "t", "text": "hi", "shell": "rm -rf /"}]})


_REPORTS = {
    "events": (EventBatch, {"events": [{"seq": 0, "type": "message", "at": "t"}]}),
    "heartbeat": (Heartbeat, {}),
    "server_result": (ServerResult, {"outcome": "error"}),
    "local_result": (LocalResult, {"outcome": "error"}),
}


@pytest.mark.parametrize("kind", sorted(_REPORTS))
@pytest.mark.parametrize("lease", [None, 1, "", "short", "x" * 21, "has space" * 4])
def test_every_report_carries_a_real_lease(kind, lease) -> None:
    """Absent, numeric (guessable) or too short: refused on every message."""
    model, body = _REPORTS[kind]
    payload = dict(body) if lease is None else {**body, "lease": lease}
    with pytest.raises(ValidationError):
        model.model_validate(payload)
    model.model_validate({**body, "lease": LEASE})


def test_a_batch_is_consecutive_and_bounded() -> None:
    for seqs in ([2, 2], [3, 2], [0, 2]):
        with pytest.raises(ValidationError):
            EventBatch.model_validate({"lease": LEASE, "events": [
                {"seq": n, "type": "message", "at": "t"} for n in seqs]})
    EventBatch.model_validate({"lease": LEASE, "events": [
        {"seq": n, "type": "message", "at": "t"} for n in (3, 4, 5)]})
    with pytest.raises(ValidationError):
        EventBatch.model_validate({"lease": LEASE, "events": [
            {"seq": i, "type": "status", "at": "t"} for i in range(MAX_EVENTS_PER_BATCH + 1)]})
    with pytest.raises(ValidationError):
        EventBatch.model_validate({"lease": LEASE, "events": [
            {"seq": 0, "type": "message", "at": "t", "text": "x" * (MAX_TEXT + 1)}]})


def test_numbers_fit_their_columns_and_are_finite() -> None:
    with pytest.raises(ValidationError):
        EventBatch.model_validate({"lease": LEASE, "events": [
            {"seq": INT4_MAX + 1, "type": "message", "at": "t"}]})
    with pytest.raises(ValidationError):
        Usage(tokens_in=INT8_MAX + 1)
    for bad in (math.inf, math.nan):
        with pytest.raises(ValidationError):
            Usage(cost_usd=bad)
        with pytest.raises(ValidationError):
            _claim(budget_usd=bad)


def test_exactly_one_way_to_the_code() -> None:
    with pytest.raises(ValidationError):
        _claim(repos=[{"slug": "o/r", "base_sha": SHA}])
    with pytest.raises(ValidationError):
        _claim(repos=[{**BUNDLE, "remote_url": "git@github.com:o/r.git"}])


def test_a_server_runner_gets_a_bundle_never_a_remote() -> None:
    with pytest.raises(ValidationError, match="never a remote"):
        _claim(repos=[REMOTE])


def test_a_local_runner_works_from_its_own_remote() -> None:
    with pytest.raises(ValidationError, match="own remote"):
        _claim(placement="local")
    assert _local().placement == "local"


@pytest.mark.parametrize("url", [
    "https://x-access-token:ghp_secret@github.com/o/r.git",
    "https://ghp_secret@github.com/o/r.git",
    "ssh://git:password@github.com/o/r.git",
    "-uhttps://github.com/o/r.git",
    "--upload-pack=touch /tmp/x",
    "file:///etc",
    "ext::sh -c touch% /tmp/pwned",
    "http://github.com/o/r.git",
])
def test_a_remote_carries_no_credentials_and_no_tricks(url) -> None:
    with pytest.raises(ValidationError):
        _claim(placement="local", repos=[{**REMOTE, "remote_url": url}])


@pytest.mark.parametrize("url", ["git@github.com:o/r.git", "https://github.com/o/r.git",
                                 "ssh://git@gitlab.example.com/o/r.git"])
def test_ordinary_remotes_are_accepted(url) -> None:
    _claim(placement="local", repos=[{**REMOTE, "remote_url": url}])


def test_a_server_claim_never_carries_a_subscription() -> None:
    with pytest.raises(ValidationError, match="own machine"):
        _claim(model_source="subscription")
    assert _local(model_source="subscription").model_source == "subscription"


def test_an_engine_the_table_refuses_is_refused_in_the_claim() -> None:
    with pytest.raises(ValidationError):
        _local(engine="codex", model_source="subscription")
    with pytest.raises(ValidationError):
        _claim(engine="no-such-engine")


def test_settings_files_by_placement() -> None:
    """Server: none, and none may be asked for. Local: the user's own by
    default; the instance may ask for none, never for project or local
    settings, which the developer chooses on the laptop (design §17.1 item 2)."""
    assert _claim().settings == []
    with pytest.raises(ValidationError):
        _claim(setting_sources=["user"])
    assert _local().settings == ["user"]
    assert _local(setting_sources=[]).settings == []
    for asked in (["user", "project"], ["project"], ["local"]):
        with pytest.raises(ValidationError, match="developer's choice"):
            _local(setting_sources=asked)


@pytest.mark.parametrize("stage", ["implement", "verify"])
@pytest.mark.parametrize("missing", ["plan", "plan_sha256", "allowed_paths", "snapshot_hash"])
def test_building_and_verifying_need_the_approved_plan(stage, missing) -> None:
    fields = {**PLANNED, "branch": "celmis/t1/r1"}
    del fields[missing]
    with pytest.raises(ValidationError):
        _claim(stage=stage, **fields)


def test_the_plan_must_be_the_approved_one() -> None:
    with pytest.raises(ValidationError, match="not the one"):
        _claim(stage="implement", branch="celmis/t1/r1",
               **{**PLANNED, "plan": "1. do something else"})


def test_implement_needs_its_assigned_branch() -> None:
    with pytest.raises(ValidationError, match="branch"):
        _claim(stage="implement", **PLANNED)
    claim = _claim(stage="implement", branch="celmis/t1/r1", **PLANNED)
    assert claim.read_only is False and claim.runs_agent


def test_verify_starts_no_agent_and_writes_nothing() -> None:
    claim = _claim(stage="verify", **PLANNED)
    assert claim.read_only and not claim.runs_agent


def test_the_thinking_stages_are_read_only() -> None:
    for stage in (Stage.CLARIFY, Stage.SPEC, Stage.PLAN):
        assert _claim(stage=stage).read_only


@pytest.mark.parametrize("branch", [
    "main", "celmis/", "-celmis/x", "celmis/../main", "celmis/x.lock", "celmis/x/",
    "celmis/.hidden", "celmis/a@{1}", "celmis//x", "celmis/a b", "refs/heads/main",
])
def test_a_branch_is_a_plain_ref_under_the_factory_prefix(branch) -> None:
    with pytest.raises(ValidationError):
        LocalResult.model_validate({"lease": LEASE, "outcome": "error", "pushed": [
            {"repo_slug": "o/r", "branch": branch, "head_sha": SHA}]})


def test_a_client_cannot_register_a_server_runner() -> None:
    with pytest.raises(ValidationError):
        RegisterIn.model_validate({"name": "box", "placement": "server"})
    assert RegisterIn.model_validate({"name": "laptop"}).placement == "local"


def test_results_are_told_apart_by_placement() -> None:
    adapter = TypeAdapter(Result)
    server = adapter.validate_python({"placement": "server", "lease": LEASE, "outcome": "complete",
                                      "summary": "done", "patches": [
                                          {"repo_slug": "o/r", "sha256": "b" * 64, "commits": 2}]})
    local = adapter.validate_python({"placement": "local", "lease": LEASE, "outcome": "complete",
                                     "summary": "done", "pushed": [
                                         {"repo_slug": "o/r", "branch": "celmis/t1", "head_sha": SHA}]})
    assert isinstance(server, ServerResult) and isinstance(local, LocalResult)
    with pytest.raises(ValidationError):
        adapter.validate_python({"placement": "server", "lease": LEASE, "outcome": "complete",
                                 "summary": "done", "pushed": []})


@pytest.mark.parametrize("model", [ServerResult, LocalResult])
def test_a_complete_run_says_what_it_did(model) -> None:
    with pytest.raises(ValidationError):
        model.model_validate({"lease": LEASE, "outcome": "complete"})


def _pushed(branch="celmis/t1/r1", slug="o/r"):
    return LocalResult.model_validate({"lease": LEASE, "outcome": "complete", "summary": "ok",
                                       "pushed": [{"repo_slug": slug, "branch": branch,
                                                   "head_sha": SHA}]})


def test_a_result_answers_its_own_claim() -> None:
    claim = _local(stage="implement", branch="celmis/t1/r1", **PLANNED)
    check_result(claim, _pushed())
    with pytest.raises(ResultRefused, match="branch"):
        # A stale attempt's branch, or any other.
        check_result(claim, _pushed(branch="celmis/t1/r0"))
    with pytest.raises(ResultRefused, match="repository"):
        check_result(claim, _pushed(slug="o/other"))
    server_claim = _claim(stage="implement", branch="celmis/t1/r1", **PLANNED)
    with pytest.raises(ResultRefused, match="placement"):
        check_result(server_claim, _pushed())
    with pytest.raises(ResultRefused, match="repository"):
        check_result(server_claim, ServerResult.model_validate(
            {"lease": LEASE, "outcome": "complete", "summary": "ok",
             "patches": [{"repo_slug": "o/other", "sha256": "b" * 64, "commits": 1}]}))
