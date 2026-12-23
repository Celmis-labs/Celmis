# Celmis Enterprise Edition tests. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
""""Start on my machine" (release test plan §4, Local mode): a person makes a
task's runs local; only their own runner takes them, on their own
subscription, with the remote and no token; the runner pushes the branch it
was given itself and reports it; the API's own git checks that branch on the
remote; the diff gate, then the draft PR from the pushed branch.

The "companion" here is the test: it claims through the real runner routes
with a runner registered the way `runner login` registers one, and "pushes"
by writing the commit straight into the fake origin.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.api.rbac_world import A_REPO
from tests.ee.factory_pipeline_support import (
    API,
    PLAN,
    artifact,
    decide,
    new_task,
    pipeline_world,
    remote_refs,
    runs,
    set_policy,
    sh,
    task,
    tick,
)
from tests.ee.factory_runner_support import (
    BASE,
    add_run,
    bearer,
    claim,
    grant,
    register,
    spec,
)


@pytest.fixture
async def fw(tmp_path, monkeypatch):
    async with pipeline_world(tmp_path, monkeypatch) as w:
        yield w


async def _laptop(w, who: str = "owner_a") -> str:
    r = await register(w, who)
    assert r.status_code == 201, r.text
    return r.json()["token"]


async def _on_my_machine(w, task_id: str, who: str = "owner_a", placement: str = "local"):
    return await w.client.post(f"{API}/tasks/{task_id}/placement", headers=w.h(who, "ws-a"),
                               json={"placement": placement})


async def _take(w, token: str) -> dict:
    r = await claim(w, token)
    assert r.status_code == 200, (r.status_code, r.text)
    return r.json()


async def _report(w, token: str, claimed: dict, **body) -> None:
    payload = {"placement": "local", "lease": claimed["lease"], "outcome": "complete",
               "summary": "done", "usage": {"tokens_in": 1, "tokens_out": 1, "cost_usd": 0}}
    payload.update(body)
    r = await w.client.post(f"{BASE}/runs/{claimed['run_id']}/result", json=payload,
                            headers=bearer(token))
    assert r.status_code == 200, r.text


def _push(w, tmp, claimed: dict, files: dict[str, str]) -> str:
    """What the companion does with the developer's own git: one commit on
    the base, pushed to the claim's branch without force. Returns its sha."""
    repo = claimed["repos"][0]
    work = tmp / f"laptop-{claimed['run_id'][:8]}"
    sh(tmp, "clone", "-q", str(w.origin), str(work))
    sh(work, "checkout", "-q", "-B", "work", repo["base_sha"])
    for rel, content in files.items():
        (work / rel).parent.mkdir(parents=True, exist_ok=True)
        (work / rel).write_text(content)
    sh(work, "add", "-A")
    sh(work, "-c", "user.name=Dev", "-c", "user.email=dev@example.test", "commit", "-q",
       "-m", "Retry the fetch")
    sh(work, "push", "-q", "origin", f"HEAD:refs/heads/{claimed['branch']}")
    return sh(work, "rev-parse", "HEAD").strip()


async def _to_local_implementation(w, task_id: str, laptop: str) -> dict:
    """Local plan → approved → the local implementation claimed."""
    tick(w)
    planned = await _take(w, laptop)
    assert planned["stage"] == "plan" and planned["placement"] == "local"
    await _report(w, laptop, planned, summary=PLAN, pushed=[])
    assert task(w, task_id).status == "awaiting_plan_approval"
    r = await decide(w, task_id, "plan", "approve", sha256=artifact(w, task_id, "plan").sha256)
    assert r.status_code == 200, r.text
    return await _take(w, laptop)


async def test_a_task_started_on_my_machine_reaches_a_draft_pr_from_the_branch_i_pushed(
        fw, tmp_path):
    laptop = await _laptop(fw)
    grant(fw, "editor_a")
    someone_else = await _laptop(fw, "editor_a")
    task_id = await new_task(fw)
    r = await _on_my_machine(fw, task_id)
    assert r.status_code == 200, r.text
    tick(fw)

    # Nobody else's runner takes it: not the server's, not another person's.
    assert (await claim(fw, fw.runner_token)).status_code == 204
    assert (await claim(fw, someone_else)).status_code == 204
    planned = await _take(fw, laptop)
    assert planned["placement"] == "local" and planned["model_source"] == "subscription"
    assert planned["engine"] == "claude-code"
    assert planned["repos"] == [{"slug": A_REPO, "base_sha": fw.base_sha, "base_ref": "main", "bundle_url": None,
                                 "remote_url": "https://git.example.test/aco/app.git"}]
    assert planned["setting_sources"] == ["user"] and planned["mcp_token"]
    assert planned["model_key"] is None and planned["model_base_url"] is None
    assert planned["branch"] is None and planned["verify_commands"] == []
    await _report(fw, laptop, planned, summary=PLAN, pushed=[])
    plan = artifact(fw, task_id, "plan")
    r = await decide(fw, task_id, "plan", "approve", sha256=plan.sha256)
    assert r.status_code == 200, r.text

    claimed = await _take(fw, laptop)
    assert claimed["stage"] == "implement" and claimed["placement"] == "local"
    assert claimed["branch"].startswith("celmis/T-") and claimed["branch"].endswith("-a1")
    assert claimed["plan"] == PLAN and claimed["allowed_paths"] and claimed["snapshot_hash"]
    text = str(claimed)
    assert "file://" not in text and "x-access-token" not in text

    head = _push(fw, tmp_path, claimed, {"app.py": "def fetch():\n    return 2\n"})
    await _report(fw, laptop, claimed, summary="Made the fetch retry twice.",
                  pushed=[{"repo_slug": A_REPO, "branch": claimed["branch"], "head_sha": head}])
    tick(fw)

    assert task(fw, task_id).status == "awaiting_diff_review"
    diff = artifact(fw, task_id, "diff")
    assert "return 2" in diff.content and claimed["branch"] in diff.content
    assert diff.structured["repos"][A_REPO]["head_sha"] == head
    assert diff.structured["repos"][A_REPO]["local"] is True
    # Celmis pushed nothing of its own: no refs/celmis, only the developer's branch.
    refs = remote_refs(fw)
    assert refs[f"refs/heads/{claimed['branch']}"] == head
    assert not [r for r in refs if r.startswith("refs/celmis/")]

    r = await decide(fw, task_id, "diff", "approve", sha256=diff.sha256)
    assert r.status_code == 200, r.text
    assert task(fw, task_id).status == "pr_open"
    [pull] = fw.hosting.pulls
    assert pull["head"] == claimed["branch"] and pull["base"] == "main"
    assert "developer's own machine" in pull["body"]
    # The plan named no check and the policy has none: the PR says so, why.
    assert "- Checks: none ran. The plan named no `## Verify` commands" in pull["body"]
    assert remote_refs(fw)[f"refs/heads/{claimed['branch']}"] == head


async def test_a_reported_head_the_remote_does_not_have_is_a_failed_attempt(fw, tmp_path):
    laptop = await _laptop(fw)
    task_id = await new_task(fw)
    assert (await _on_my_machine(fw, task_id)).status_code == 200
    claimed = await _to_local_implementation(fw, task_id, laptop)
    _push(fw, tmp_path, claimed, {"app.py": "def fetch():\n    return 2\n"})
    await _report(fw, laptop, claimed, summary="Made the fetch retry twice.",
                  pushed=[{"repo_slug": A_REPO, "branch": claimed["branch"],
                           "head_sha": "b" * 40}])
    tick(fw)

    assert task(fw, task_id).status == "implementing"
    implementations = [r for r in runs(fw, task_id) if r.stage == "implement"]
    assert [r.attempt for r in implementations] == [1, 2]
    assert implementations[1].placement == "local" and implementations[1].status == "pending"
    from src.db.models import FactoryEvidence

    with Session(fw.engine) as s:
        evidence = s.scalars(select(FactoryEvidence).where(
            FactoryEvidence.run_id == claimed["run_id"])).all()
    [failed] = [e for e in evidence if e.kind == "patches"]
    assert failed.outcome == "failed" and "not the reported" in failed.detail["reason"]
    assert artifact(fw, task_id, "diff") is None and fw.hosting.pulls == []


async def test_a_pushed_protected_path_waits_at_the_diff_gate_whatever_the_policy(fw, tmp_path):
    set_policy(fw, push_before_diff_review=True)
    laptop = await _laptop(fw)
    task_id = await new_task(fw)
    assert (await _on_my_machine(fw, task_id)).status_code == 200
    claimed = await _to_local_implementation(fw, task_id, laptop)
    head = _push(fw, tmp_path, claimed, {"app.py": "def fetch():\n    return 2\n",
                                         ".github/workflows/ci.yml": "on: push\n"})
    await _report(fw, laptop, claimed, summary="Made the fetch retry twice.",
                  pushed=[{"repo_slug": A_REPO, "branch": claimed["branch"], "head_sha": head}])
    tick(fw)

    current = task(fw, task_id)
    assert current.status == "awaiting_diff_review", current.status_reason
    assert "protected paths" in current.status_reason
    diff = artifact(fw, task_id, "diff")
    assert ".github/workflows/ci.yml" in diff.content and diff.structured["gated"] is True
    assert fw.hosting.pulls == []


async def test_a_run_refused_on_the_laptop_cancels_the_task_with_its_reason(fw):
    laptop = await _laptop(fw)
    task_id = await new_task(fw)
    assert (await _on_my_machine(fw, task_id)).status_code == 200
    tick(fw)
    planned = await _take(fw, laptop)
    await _report(fw, laptop, planned, outcome="cancelled",
                  summary="not confirmed in the terminal")
    current = task(fw, task_id)
    assert current.status == "cancelled" and "not confirmed" in current.status_reason


async def test_a_second_task_on_my_own_subscription_is_refused_while_one_runs(fw):
    await _laptop(fw)
    first = await new_task(fw, "First")
    assert (await _on_my_machine(fw, first)).status_code == 200
    tick(fw)        # its plan run is made, on my machine
    second = await new_task(fw, "Second")
    r = await _on_my_machine(fw, second)
    assert r.status_code == 409 and "already have a run on your own machine" in r.text, r.text
    # Back to the server, the first one's pending run is made again there.
    assert (await _on_my_machine(fw, first, placement="server")).status_code == 200
    plans = [r for r in runs(fw, first) if r.stage == "plan"]
    assert [(r.placement, r.status) for r in plans] == [("local", "cancelled"),
                                                         ("server", "pending")]
    assert (await _on_my_machine(fw, second)).status_code == 200


async def test_one_person_holds_one_subscription_run_at_a_time_on_any_runner(fw):
    one, two = await _laptop(fw), await _laptop(fw)
    for _ in range(2):
        add_run(fw, model_source="subscription", claim_spec=spec("local"))
    first = await claim(fw, one)
    assert first.status_code == 200, first.text
    assert (await claim(fw, two)).status_code == 204


async def test_without_a_runner_of_my_own_the_task_stays_on_the_server(fw):
    task_id = await new_task(fw)
    r = await _on_my_machine(fw, task_id)
    assert r.status_code == 409 and "runner login" in r.text, r.text
    assert artifact(fw, task_id, "placement") is None


async def test_the_checks_run_by_the_system_run_on_the_pushed_head_on_the_server(fw, tmp_path):
    from src.factory import run_files
    from tests.ee.factory_pipeline_support import report, take

    set_policy(fw, verify_commands=["ruff check ."])
    laptop = await _laptop(fw)
    task_id = await new_task(fw)
    assert (await _on_my_machine(fw, task_id)).status_code == 200
    claimed = await _to_local_implementation(fw, task_id, laptop)
    # The checks are the server's: a local claim carries none.
    assert claimed["verify_commands"] == []
    head = _push(fw, tmp_path, claimed, {"app.py": "def fetch():\n    return 2\n"})
    await _report(fw, laptop, claimed, summary="Made the fetch retry twice.",
                  pushed=[{"repo_slug": A_REPO, "branch": claimed["branch"], "head_sha": head}])
    tick(fw)

    assert task(fw, task_id).status == "verifying"
    assert (await claim(fw, laptop)).status_code == 204      # never the companion's
    verify = await take(fw)
    assert verify["stage"] == "verify" and verify["placement"] == "server"
    assert verify["repos"][0]["base_sha"] == head and verify["verify_commands"] == ["ruff check ."]
    bundle = run_files.path(verify["run_id"], f"bundle/{A_REPO}")
    assert head in sh(tmp_path, "bundle", "list-heads", str(bundle))
    await report(fw, verify, summary="1 of 1 passed", checks=[
        {"kind": "check", "command": "ruff check .", "outcome": "passed", "exit_code": 0,
         "output": ""}], usage={"tokens_in": 0, "tokens_out": 0, "cost_usd": 0})
    tick(fw)
    assert task(fw, task_id).status == "awaiting_diff_review"
    diff = artifact(fw, task_id, "diff")
    assert diff.structured["checks_passed"] is True
    r = await decide(fw, task_id, "diff", "approve", sha256=diff.sha256)
    assert r.status_code == 200, r.text
    [pull] = fw.hosting.pulls
    assert "Checks run by Celmis on its own server, on this commit, offline; each passed:" \
        in pull["body"] and "ruff check ." in pull["body"]


async def test_a_run_on_my_subscription_spends_none_of_the_task_s_limit(fw, tmp_path):
    # One run's budget is the whole limit: a subscription run's CLI estimate,
    # counted, would leave no room for the next run.
    set_policy(fw, run_budget_usd=1.0, task_cost_multiple=1)
    laptop = await _laptop(fw)
    task_id = await new_task(fw)
    assert (await _on_my_machine(fw, task_id)).status_code == 200
    tick(fw)
    planned = await _take(fw, laptop)
    await _report(fw, laptop, planned, summary=PLAN, pushed=[],
                  usage={"tokens_in": 1, "tokens_out": 1, "cost_usd": 0.4})
    r = await decide(fw, task_id, "plan", "approve", sha256=artifact(fw, task_id, "plan").sha256)
    assert r.status_code == 200, r.text
    claimed = await _take(fw, laptop)
    assert claimed["stage"] == "implement" and task(fw, task_id).status == "implementing"

    from src.api.routers import factory as reads

    if not any(getattr(x, "path", "") == f"{API}/tasks/{{task_id}}" for x in fw.app.routes):
        fw.app.include_router(reads.router)
    r = await fw.client.get(f"{API}/tasks/{task_id}", headers=fw.h("owner_a", "ws-a"))
    assert r.status_code == 200, r.text
    assert r.json()["budget"] == {"spent_usd": 0.0, "limit_usd": 1.0, "subscription_usd": 0.4}


async def test_a_run_on_my_subscription_is_not_refused_for_a_run_budget_it_never_spends(
        fw, tmp_path):
    # The server's plan spent half the limit; a server run's budget would pass
    # it, a run on the person's own subscription spends none of it.
    from tests.ee.factory_pipeline_support import report, take

    set_policy(fw, run_budget_usd=1.0, task_cost_multiple=1)
    laptop = await _laptop(fw)
    task_id = await new_task(fw)
    tick(fw)
    await report(fw, await take(fw), summary=PLAN,
                 usage={"tokens_in": 1, "tokens_out": 1, "cost_usd": 0.5})
    assert task(fw, task_id).status == "awaiting_plan_approval"
    assert (await _on_my_machine(fw, task_id)).status_code == 200

    r = await decide(fw, task_id, "plan", "approve", sha256=artifact(fw, task_id, "plan").sha256)

    assert r.status_code == 200, r.text
    assert task(fw, task_id).status == "implementing", task(fw, task_id).status_reason
    claimed = await _take(fw, laptop)
    assert claimed["stage"] == "implement" and claimed["placement"] == "local"
