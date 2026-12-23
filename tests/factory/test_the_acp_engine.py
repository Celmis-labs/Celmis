"""AcpEngine against a fake ACP agent (tests/fixtures/acp/fake_agent.py).

What is held here: events come out normalised and in order; a permission
request goes round to a person or to a policy; files are served only inside the
working tree, never through ``..`` or a symlink, and not written at all in a
read-only stage; a terminal is refused unless a policy allows the command; the
agent and its commands see only the environment they were given; stopping is
idempotent and leaves no process; a broken line does not end the run.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

from src.factory import acp, acp_engine
from src.factory.acp import AcpError
from src.factory.acp_engine import AcpEngine, AcpSession, allow_commands, standard_permissions
from src.factory.engines import Engine, EngineSession, EngineSpec, EngineStart, Launch
from src.factory.protocol import (
    Claim,
    Event,
    EventType,
    ModelSource,
    Placement,
    Stage,
    plan_sha256,
)

FAKE = Path(__file__).resolve().parents[1] / "fixtures" / "acp" / "fake_agent.py"
GIVEN = {"PATH": "/usr/bin:/bin", "CELMIS_GIVEN": "yes", "HOME": "/nonexistent"}
#: Names the platform or Python itself adds to a process started with a bare
#: environment (macOS CoreFoundation; PEP 538 locale coercion).
PLATFORM_ADDED = {"__CF_USER_TEXT_ENCODING", "LC_CTYPE"}


def _spec(*args: str) -> EngineSpec:
    # Named as a real ACP engine, so a valid Claim can name it; started as the fake.
    return EngineSpec(name="opencode", title="Fake agent",
                      launch={Placement.LOCAL: Launch.ACP, Placement.SERVER: Launch.ACP},
                      acp_command=(sys.executable, "-I", str(FAKE), *args))


def _claim(stage: Stage = Stage.IMPLEMENT, engine: str = "opencode") -> Claim:
    plan = "1. change the readme"
    planned = stage in (Stage.IMPLEMENT, Stage.VERIFY)
    return Claim(
        run_id="run-1", lease="L" * 22, task_id="task-1", placement=Placement.SERVER,
        stage=stage, engine=engine, model_source=ModelSource.API_KEY,
        repos=[{"slug": "acme/app", "base_sha": "a" * 40, "bundle_url": "/bundle"}],
        title="Change the readme",
        plan=plan if planned else None,
        plan_sha256=plan_sha256(plan) if planned else None,
        allowed_paths=["README.md", "new/**"] if planned else [],
        snapshot_hash="b" * 64 if planned else None,
        branch="celmis/run-1" if stage is Stage.IMPLEMENT else None,
        budget_usd=1.0, deadline_seconds=120)


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    work = tmp_path / "tree"
    work.mkdir()
    (work / "README.md").write_text("line one\nline two\nline three\n")
    (work / ".git" / "hooks").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("the secret")
    (work / "link").symlink_to(outside / "secret.txt")
    return work


async def _drain(session: AcpSession, answer: str | None = "allow") -> list[Event]:
    events = []
    async for event in session.events():
        events.append(event)
        if event.type is EventType.PERMISSION and answer is not None:
            await session.answer(answer)
    return events


async def _run(tree: Path, *, stage: Stage = Stage.IMPLEMENT, answer: str | None = "allow",
               **options) -> tuple[list[Event], dict]:
    engine = AcpEngine(_spec("full"), **options)
    session = await engine.start(EngineStart(claim=_claim(stage), workdir=tree, env=dict(GIVEN)))
    events = await asyncio.wait_for(_drain(session, answer), 30)
    await session.stop()
    return events, _report(events)


def _report(events: list[Event]) -> dict:
    for event in events:
        if event.type is EventType.MESSAGE and "REPORT " in event.text:
            return json.loads(event.text.split("REPORT ", 1)[1])
    raise AssertionError("the fake agent sent no report")


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # A zombie still answers kill(0); ask ps whether it is really running.
    out = os.popen(f"ps -o stat= -p {pid}").read().strip()
    return bool(out) and not out.startswith("Z")


async def _gone(*pids: int) -> bool:
    for _ in range(50):
        if not any(_alive(p) for p in pids):
            return True
        await asyncio.sleep(0.1)
    return False


# ─── events ──────────────────────────────────────────────────────────


async def test_events_come_out_normalised_and_in_order(tree: Path) -> None:
    events, _ = await _run(tree)

    assert [e.seq for e in events] == list(range(len(events)))
    assert events[0].type is EventType.STATUS and events[0].data["kind"] == "started"
    assert events[-1].type is EventType.STATUS and events[-1].data["stop_reason"] == "end_turn"

    # The streamed chunks are one message, not one event per chunk.
    first_message = next(e for e in events if e.type is EventType.MESSAGE)
    assert first_message.text.endswith("Hello world")

    kinds = [(e.type, e.data.get("tool_call_id")) for e in events
             if e.type in (EventType.TOOL_USE, EventType.TOOL_RESULT)]
    assert kinds[:2] == [(EventType.TOOL_USE, "t1"), (EventType.TOOL_RESULT, "t1")]
    read_result = next(e for e in events if e.type is EventType.TOOL_RESULT)
    assert read_result.text == "read ok"
    tool_use = next(e for e in events if e.type is EventType.TOOL_USE)
    assert tool_use.data["path"] == "README.md" and tool_use.data["tool_kind"] == "read"

    plan = next(e for e in events if e.data.get("kind") == "plan")
    assert plan.text == "- [x] read the readme\n- [ ] change it"

    changed = {e.data["path"] for e in events if e.type is EventType.FILE_CHANGE}
    assert changed == {"README.md", "new/out.txt"}

    usage = next(e for e in events if e.type is EventType.USAGE)
    assert usage.data["used"] == 1200 and usage.data["cost"] == 0.02

    # The plan came before the first tool call, as the agent sent them.
    order = [e.seq for e in (plan, tool_use, read_result)]
    assert order == sorted(order)


# ─── permission ──────────────────────────────────────────────────────


async def test_a_permission_request_waits_for_a_person(tree: Path) -> None:
    events, report = await _run(tree, answer="allow")

    asks = [e for e in events if e.type is EventType.PERMISSION]
    assert len(asks) == 1
    assert asks[0].text == "Edit README" and asks[0].data["path"] == "README.md"
    assert report["permission"] == ["ok", {"outcome": {"outcome": "selected",
                                                       "optionId": "allow-once"}}]


async def test_a_person_can_deny_by_option_id(tree: Path) -> None:
    _, report = await _run(tree, answer="reject-once")
    assert report["permission"][1]["outcome"] == {"outcome": "selected",
                                                  "optionId": "reject-once"}


async def test_a_policy_answers_without_a_person(tree: Path) -> None:
    events, report = await _run(tree, answer=None, permissions=standard_permissions())

    assert not [e for e in events if e.type is EventType.PERMISSION]
    decided = [e for e in events if e.data.get("kind") == "permission"]
    assert decided[0].data["decision"] == "allow"
    assert report["permission"][1]["outcome"]["optionId"] == "allow-once"


async def test_a_permission_for_a_path_outside_the_tree_is_denied_whatever_the_policy(
        tree: Path) -> None:
    events, report = await _run(tree, permissions=lambda ask: "allow")

    assert report["permission_outside"][1]["outcome"] == {"outcome": "selected",
                                                          "optionId": "reject-once"}
    outside = next(e for e in events if e.data.get("tool_call_id") == "t3")
    assert outside.data["by"] == "outside_tree"


async def test_a_read_only_stage_denies_an_edit_whatever_the_policy(tree: Path) -> None:
    events, report = await _run(tree, stage=Stage.PLAN, permissions=lambda ask: "allow")

    assert report["permission"][1]["outcome"]["optionId"] == "reject-once"
    assert not [e for e in events if e.type is EventType.PERMISSION]


# ─── files ───────────────────────────────────────────────────────────


async def test_files_are_served_only_inside_the_working_tree(tree: Path) -> None:
    _, report = await _run(tree)

    assert report["read_inside"] == ["ok", {"content": "line one\nline two\nline three\n"}]
    assert report["read_lines"] == ["ok", {"content": "line two\n"}]
    # '..' is refused as such, even where it would land back inside.
    assert report["read_dotdot_inside"][0] == "error"
    for probe in ("read_dotdot", "read_symlink", "read_absolute"):
        status, message = report[probe]
        assert status == "error", probe
        assert "secret" not in json.dumps(message)

    assert report["write_inside"] == ["ok", {}]
    assert (tree / "new" / "out.txt").read_text() == "written"
    for probe in ("write_symlink", "write_dotdot", "write_git"):
        assert report[probe][0] == "error", probe
    assert (tree.parent / "outside" / "secret.txt").read_text() == "the secret"
    assert not (tree.parent / "outside" / "new.txt").exists()
    assert not (tree / ".git" / "hooks" / "pre-commit").exists()


async def test_a_read_only_stage_writes_nothing(tree: Path) -> None:
    events, report = await _run(tree, stage=Stage.SPEC)

    assert report["write_inside"][0] == "error"
    assert not (tree / "new").exists()
    caps = next(e.text for e in events if e.type is EventType.MESSAGE and "CAPS " in e.text)
    assert '"writeTextFile": false' in caps
    refused = [e for e in events if e.data.get("kind") == "refused"
               and e.data.get("op") == "fs/write_text_file"]
    assert refused


async def test_a_symlink_swapped_in_after_the_check_is_not_followed(tree: Path) -> None:
    # The race the component-by-component open closes: the path resolved
    # inside, then became a symlink to the outside before the open.
    from src.factory.acp import RpcRefusal
    from src.factory.acp_engine import _Tree

    t = _Tree(tree)
    rel = t.locate(str(tree / "README.md"))
    (tree / "README.md").unlink()
    (tree / "README.md").symlink_to(tree.parent / "outside" / "secret.txt")
    with pytest.raises(RpcRefusal):
        t.read(rel, None, None)
    with pytest.raises(RpcRefusal):
        t.write(rel, "pwned")
    assert (tree.parent / "outside" / "secret.txt").read_text() == "the secret"


# ─── terminals ───────────────────────────────────────────────────────


async def test_a_terminal_is_refused_by_default(tree: Path) -> None:
    events, report = await _run(tree)

    assert report["terminal"][0] == "error"
    assert report["terminal_other"][0] == "error"
    assert not [e for e in events if e.type is EventType.COMMAND]


async def test_a_terminal_runs_what_the_policy_allows_and_nothing_else(tree: Path) -> None:
    events, report = await _run(tree, commands=allow_commands([(sys.executable, "-c")]))

    assert report["terminal"][0] == "ok"
    assert report["terminal_exit"] == ["ok", {"exitCode": 0, "signal": None}]
    seen = set(json.loads(report["terminal_output"][1]["output"]))
    # The command got the run's environment and nothing of the runner's.
    assert seen - PLATFORM_ADDED == set(GIVEN)
    assert report["terminal_other"][0] == "error"      # rm -rf . is not on the list
    command = next(e for e in events if e.type is EventType.COMMAND)
    assert command.data["exit_code"] == 0


async def test_an_allowed_command_is_still_refused_in_a_read_only_stage(tree: Path) -> None:
    _, report = await _run(tree, stage=Stage.PLAN,
                           commands=allow_commands([(sys.executable, "-c")]))
    assert report["terminal"][0] == "error"


async def _mcp(tree: Path, *, stage: Stage = Stage.IMPLEMENT, **options) -> tuple[list, dict]:
    engine = AcpEngine(_spec("mcp"), **options)
    session = await engine.start(EngineStart(claim=_claim(stage), workdir=tree, env=dict(GIVEN)))
    events = await asyncio.wait_for(_drain(session), 30)
    await session.stop()
    return events, _report(events)


async def test_run_command_is_served_over_acp_and_runs_what_the_policy_allows(tree: Path) -> None:
    events, report = await _mcp(tree, command_tool=True,
                                commands=allow_commands([(sys.executable, "-c")]))

    assert report["servers"] == [{"type": "acp", "name": "celmis",
                                  "serverId": "celmis-commands"}]
    # The prompt names the tool, not "no terminal command runs here".
    assert acp_engine.SANDBOX_TERMINAL in report["prompt"]
    assert acp_engine.NO_TERMINAL not in report["prompt"]
    assert report["discover"] == ["ok", {"result": {
        "supportedVersions": ["2026-07-28"], "capabilities": {"tools": {}},
        "serverInfo": {"name": "celmis", "version": "1"}}}]
    [tool] = report["tools"][1]["result"]["tools"]
    assert tool["name"] == "run_command" and tool["inputSchema"]["required"] == ["argv"]
    run = report["run"][1]["result"]
    assert run["isError"] is True
    assert run["content"][0]["text"] == "from the command\n\n(exit code 3)"
    refused = report["refused"][1]["result"]
    assert refused["isError"] is True and "not allowed" in refused["content"][0]["text"]
    assert report["no_argv"][1]["result"]["isError"] is True
    assert report["unknown"][0] == "error"
    # A command the tool ran is reported like a terminal's.
    [command] = [e for e in events if e.type is EventType.COMMAND]
    assert command.data["exit_code"] == 3


async def test_commands_that_ended_hold_no_terminal_and_a_timed_out_one_frees_its_own(
        tree: Path) -> None:
    """More run_command calls than terminals may run at once, the first of
    them stopped at its time limit: every one runs."""
    engine = AcpEngine(_spec("mcp-many"), command_tool=True, command_timeout=1.0,
                       commands=allow_commands([(sys.executable, "-c")]))
    session = await engine.start(EngineStart(claim=_claim(Stage.IMPLEMENT), workdir=tree,
                                             env=dict(GIVEN)))
    events = await asyncio.wait_for(_drain(session), 60)
    await session.stop()
    texts = _report(events)["texts"]
    assert len(texts) == 1 + 12 > acp_engine.MAX_TERMINALS
    assert texts[0].endswith("(stopped after 1 s)")
    assert texts[1:] == [f"command {n}\n\n(exit code 0)" for n in range(12)]


@pytest.mark.parametrize("stage,options", [
    (Stage.IMPLEMENT, {}),                                         # not offered
    (Stage.IMPLEMENT, {"command_tool": True}),                     # no command policy
    (Stage.PLAN, {"command_tool": True,
                  "commands": allow_commands([(sys.executable, "-c")])}),   # read-only
])
async def test_run_command_is_not_declared_without_a_policy_or_in_a_read_only_stage(
        tree: Path, stage: Stage, options: dict) -> None:
    events, report = await _mcp(tree, stage=stage, **options)

    assert report["servers"] == []
    assert acp_engine.NO_TERMINAL in report["prompt"]
    assert report["unknown"][0] == "error"
    assert not [e for e in events if e.type is EventType.COMMAND]


async def test_the_engine_and_its_session_meet_the_contract(tree: Path) -> None:
    engine = AcpEngine(_spec("full"))
    assert isinstance(engine, Engine)
    session = await engine.start(EngineStart(claim=_claim(), workdir=tree, env=dict(GIVEN)))
    try:
        assert isinstance(session, EngineSession)
    finally:
        await session.stop()


# ─── environment and lifetime ────────────────────────────────────────


async def test_the_agent_sees_only_the_environment_it_was_given(
        tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CELMIS_PARENT_MARKER", "leaked")
    _, report = await _run(tree)

    assert report["marker"] is None
    assert report["given"] == "yes"
    assert set(report["env"]) - PLATFORM_ADDED == set(GIVEN)


async def _pids_of(session: AcpSession) -> tuple[int, int]:
    async for event in session.events():
        if event.type is EventType.MESSAGE and "PIDS " in event.text:
            agent, child = event.text.split("PIDS ", 1)[1].split()[:2]
            return int(agent), int(child)
    raise AssertionError("no PIDS line")


@pytest.mark.parametrize("stubborn", [False, True], ids=["honours-cancel", "ignores-sigterm"])
async def test_stop_is_idempotent_and_leaves_no_process(
        tree: Path, stubborn: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acp_engine, "CANCEL_GRACE", 0.5)
    monkeypatch.setattr(acp, "TERMINATE_GRACE", 0.5)
    args = ("hang", "stubborn") if stubborn else ("hang",)
    engine = AcpEngine(_spec(*args))
    session = await engine.start(EngineStart(claim=_claim(), workdir=tree, env=dict(GIVEN)))
    # The engine flushes streamed text when something else happens; the
    # agent's one line arrives as soon as stop ends the stream, so read it
    # while stopping.
    stopping = asyncio.gather(session.stop(), session.stop())
    agent, child = await asyncio.wait_for(_pids_of(session), 20)
    await asyncio.wait_for(stopping, 20)
    await session.stop()

    assert session.pid == agent
    assert await _gone(agent, child), "a process outlived stop()"


async def test_stop_after_the_turn_ended_is_harmless(tree: Path) -> None:
    engine = AcpEngine(_spec("full"))
    session = await engine.start(EngineStart(claim=_claim(), workdir=tree, env=dict(GIVEN)))
    await asyncio.wait_for(_drain(session), 30)
    await session.stop()
    await session.stop()
    assert await _gone(session.pid)


async def test_a_malformed_or_oversized_line_does_not_end_the_run(tree: Path) -> None:
    engine = AcpEngine(_spec("garbage"), max_line=1024)
    session = await engine.start(EngineStart(claim=_claim(), workdir=tree, env=dict(GIVEN)))
    events = await asyncio.wait_for(_drain(session), 30)

    assert any(e.type is EventType.MESSAGE and "survived" in e.text for e in events)
    assert not any("y" * 100 in e.text for e in events)
    assert events[-1].data.get("stop_reason") == "end_turn"
    assert session._conn.dropped >= 5


async def test_verify_starts_no_agent_and_a_claim_for_another_engine_is_refused(
        tree: Path) -> None:
    engine = AcpEngine(_spec("full"))
    with pytest.raises(AcpError):
        await engine.start(EngineStart(claim=_claim(Stage.VERIFY), workdir=tree, env=GIVEN))
    with pytest.raises(AcpError):
        await engine.start(EngineStart(claim=_claim(engine="codex"), workdir=tree, env=GIVEN))


async def test_an_engine_that_is_not_installed_fails_to_start(tree: Path) -> None:
    spec = EngineSpec(name="opencode", title="Missing", launch={Placement.SERVER: Launch.ACP},
                      acp_command=("celmis-no-such-agent",))
    with pytest.raises(OSError):
        await AcpEngine(spec).start(EngineStart(claim=_claim(), workdir=tree, env=dict(GIVEN)))



async def test_a_refused_model_key_says_who_fixes_it_not_to_sign_in(tree: Path) -> None:
    """On the server there is no /login to run: the run's error names the
    key and the settings page instead."""
    from src.factory.acp_engine import KEY_REFUSED

    engine = AcpEngine(_spec("badkey"))
    session = await engine.start(EngineStart(claim=_claim(), workdir=tree, env=dict(GIVEN)))
    events = await asyncio.wait_for(_drain(session), 30)
    await session.stop()
    [error] = [e for e in events if e.type is EventType.ERROR]
    assert error.text.startswith(KEY_REFUSED) and "Authentication required" in error.text


def test_the_prompt_always_names_the_language_a_reviewer_reads():
    """A CLAUDE.md that says which language to answer in does not choose the
    language of the questions, the spec, the plan and the commits: the prompt
    names the workspace's language, or the task's own when there is none."""
    plain = acp_engine.default_prompt(_claim(Stage.CLARIFY))
    assert "in the language the task above is written in, whatever a CLAUDE.md" in plain
    chosen = acp_engine.default_prompt(_claim(Stage.CLARIFY).model_copy(update={"language": "en"}))
    assert "in the language en, whatever a CLAUDE.md" in chosen


def test_the_plan_prompt_asks_for_the_files_section_the_pipeline_reads():
    """A plan without ``## Files`` gives the approved change an empty
    boundary: the plan stage's prompt asks for it, in the pipeline's words."""
    from src.factory.protocol import PLAN_FORMAT

    assert "## Files" in PLAN_FORMAT
    assert PLAN_FORMAT in acp_engine.default_prompt(_claim(Stage.PLAN))
    assert PLAN_FORMAT not in acp_engine.default_prompt(_claim(Stage.IMPLEMENT))


def test_a_server_agent_is_told_to_read_with_its_tools_not_a_shell():
    """No command runs on the server and the tree has no .git: an agent that
    tried `ls` or `git ls-files` learnt nothing and asked the person instead."""
    for stage in (Stage.CLARIFY, Stage.PLAN, Stage.IMPLEMENT):
        prompt = acp_engine.default_prompt(_claim(stage))
        assert "No terminal command runs here" in prompt and "Glob and Grep" in prompt
    local = _claim(Stage.PLAN).model_copy(update={"placement": Placement.LOCAL})
    assert "No terminal command runs here" not in acp_engine.default_prompt(local)


def test_an_implementation_is_asked_to_say_what_it_could_not_finish_and_gets_the_work_so_far():
    from src.factory import acp_engine
    from src.factory.protocol import UNFINISHED_FORMAT, UNFINISHED_PREFIX

    claim = _claim(Stage.IMPLEMENT)
    prompt = acp_engine.default_prompt(claim)
    assert UNFINISHED_FORMAT in prompt and UNFINISHED_PREFIX in prompt
    assert UNFINISHED_FORMAT not in acp_engine.default_prompt(_claim(Stage.PLAN))
    assert "<previous_work>" not in prompt
    carried = claim.model_copy(update={"previous_work": "From abc\n+half done\n"})
    prompt = acp_engine.default_prompt(carried)
    assert "<previous_work>" in prompt and "+half done" in prompt
    assert "git am" not in prompt                 # no terminal runs on the server
    assert "money budget" in prompt and "sent it back" not in prompt


def test_a_change_sent_back_from_the_diff_review_comes_with_the_reason_and_its_series():
    from src.factory import acp_engine

    claim = _claim(Stage.IMPLEMENT).model_copy(update={
        "changes_requested": "run npm install for the lock file", "previous_work": "From x\n"})
    prompt = acp_engine.default_prompt(claim)

    assert "sent it back" in prompt and "run npm install for the lock file" in prompt
    assert "<previous_work>" in prompt and "money budget" not in prompt
