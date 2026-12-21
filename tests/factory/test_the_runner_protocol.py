"""The runner protocol is strict and bounded: a runner is a client the API does
not control, and a local one is code on somebody's laptop."""

from __future__ import annotations

import pytest
from pydantic import TypeAdapter, ValidationError

from src.factory.protocol import (
    MAX_EVENTS_PER_BATCH,
    MAX_TEXT,
    Claim,
    EventBatch,
    LocalResult,
    Result,
    ServerResult,
    Stage,
)

SHA = "a" * 40


def _claim(**over):
    base = dict(
        run_id="r1", lease=1, task_id="t1", stage="plan", engine="claude-code",
        model_source="api_key", title="Fix it", budget_usd=2.0, deadline_seconds=600,
        repos=[{"slug": "o/r", "base_sha": SHA, "bundle_url": "/api/factory/runs/r1/bundle"}],
    )
    base.update(over)
    return Claim.model_validate(base)


def test_unknown_fields_are_refused() -> None:
    with pytest.raises(ValidationError):
        EventBatch.model_validate({"lease": 1, "events": [
            {"seq": 0, "type": "message", "at": "t", "text": "hi", "shell": "rm -rf /"}]})


def test_a_report_without_a_lease_is_refused() -> None:
    with pytest.raises(ValidationError):
        EventBatch.model_validate({"events": [{"seq": 0, "type": "message", "at": "t"}]})


def test_a_batch_must_be_in_order_and_bounded() -> None:
    with pytest.raises(ValidationError):
        EventBatch.model_validate({"lease": 1, "events": [
            {"seq": 2, "type": "message", "at": "t"}, {"seq": 2, "type": "message", "at": "t"}]})
    with pytest.raises(ValidationError):
        EventBatch.model_validate({"lease": 1, "events": [
            {"seq": i, "type": "status", "at": "t"} for i in range(MAX_EVENTS_PER_BATCH + 1)]})
    with pytest.raises(ValidationError):
        EventBatch.model_validate({"lease": 1, "events": [
            {"seq": 0, "type": "message", "at": "t", "text": "x" * (MAX_TEXT + 1)}]})


def test_a_server_runner_gets_a_bundle_never_a_remote() -> None:
    """Exactly one way to the code per repository: a bundle for the server
    runner (no git token), the developer's own remote for a local one."""
    with pytest.raises(ValidationError):
        _claim(repos=[{"slug": "o/r", "base_sha": SHA}])
    with pytest.raises(ValidationError):
        _claim(repos=[{"slug": "o/r", "base_sha": SHA, "bundle_url": "/b", "remote_url": "git@x"}])


def test_building_needs_the_approved_plan() -> None:
    with pytest.raises(ValidationError):
        _claim(stage="implement")
    assert _claim(stage="implement", plan="1. do it").read_only is False


def test_the_thinking_stages_are_read_only() -> None:
    for stage in (Stage.CLARIFY, Stage.SPEC, Stage.PLAN):
        assert _claim(stage=stage).read_only


def test_a_local_runner_does_not_load_the_branch_s_project_settings_by_default() -> None:
    assert _claim().setting_sources == ["user"]


def test_results_are_told_apart_by_placement() -> None:
    adapter = TypeAdapter(Result)
    server = adapter.validate_python({"placement": "server", "lease": 1, "outcome": "complete",
                                      "summary": "done", "patches": [
                                          {"repo_slug": "o/r", "sha256": "b" * 64, "commits": 2}]})
    local = adapter.validate_python({"placement": "local", "lease": 1, "outcome": "complete",
                                     "summary": "done", "pushed": [
                                         {"repo_slug": "o/r", "branch": "celmis/t1", "head_sha": SHA}]})
    assert isinstance(server, ServerResult) and isinstance(local, LocalResult)
    with pytest.raises(ValidationError):
        adapter.validate_python({"placement": "server", "lease": 1, "outcome": "complete",
                                 "summary": "done", "pushed": []})


def test_a_complete_run_says_what_it_did() -> None:
    with pytest.raises(ValidationError):
        ServerResult.model_validate({"lease": 1, "outcome": "complete"})
