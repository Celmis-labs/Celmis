"""``packaging/build_plugins.py --check`` and ``--sync``.

The Claude Code plugin installs from the repository, so it holds copies of the skills,
the hook script and the subagent; their sources are under ``src/`` (the only folder the
server image has). ``--check`` is what CI runs: a copy that drifted is a red build with
the cure in the message.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.client_plugins import builder
from tests.plugin.contract import ROOT

CLI = ROOT / "packaging" / "build_plugins.py"
CLAUDE = ROOT / "packaging" / "claude-plugin" / "celmis-code"


@pytest.fixture
def layout(tmp_path):
    """A copy of the Claude plugin and a skills source equal to its skills."""
    plugin = tmp_path / "packaging" / "claude-plugin" / "celmis-code"
    shutil.copytree(CLAUDE, plugin)
    skills = tmp_path / "builtin_skills"
    shutil.copytree(CLAUDE / "skills", skills)
    return plugin, skills


def _cli(*args: str, cwd: Path | None = None):
    return subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True,
                          cwd=cwd or ROOT, timeout=60)


def _check(plugin: Path, skills: Path):
    return _cli("--check", "--skills-dir", str(skills), "--claude-plugin-dir", str(plugin))


def _sync(plugin: Path, skills: Path):
    return _cli("--sync", "--skills-dir", str(skills), "--claude-plugin-dir", str(plugin))


def test_equal_copies_pass(layout) -> None:
    done = _check(*layout)
    assert done.returncode == 0, done.stderr
    assert "equal their sources" in done.stdout


def test_a_changed_skill_in_the_source_fails_the_check_and_names_the_cure(layout) -> None:
    plugin, skills = layout
    path = skills / "celmis-search" / "SKILL.md"
    path.write_text(path.read_text() + "\nA line the copy lacks.\n")
    done = _check(plugin, skills)
    assert done.returncode == 1
    assert "differs: skills/celmis-search/SKILL.md" in done.stderr
    assert "--sync" in done.stderr and "build_plugins.py" in done.stderr


def test_a_new_skill_is_missing_and_a_removed_one_is_extra(layout) -> None:
    plugin, skills = layout
    (skills / "celmis-new").mkdir()
    (skills / "celmis-new" / "SKILL.md").write_text("---\nname: celmis-new\ndescription: x\n---\n")
    shutil.rmtree(skills / "celmis-docs")
    done = _check(plugin, skills)
    assert done.returncode == 1
    assert "missing: skills/celmis-new/SKILL.md" in done.stderr
    assert "extra (not in the source): skills/celmis-docs/SKILL.md" in done.stderr


def test_a_hook_script_or_subagent_that_drifted_fails_the_check(layout) -> None:
    plugin, skills = layout
    (plugin / "hooks" / "celmis_hook.py").write_text("# edited by hand\n")
    (plugin / "agents" / "celmis-explore.md").unlink()
    done = _check(plugin, skills)
    assert done.returncode == 1
    assert "differs: hooks/celmis_hook.py" in done.stderr
    assert "missing: agents/celmis-explore.md" in done.stderr


def test_a_missing_skills_source_fails_with_a_clear_message(layout, tmp_path) -> None:
    plugin, _ = layout
    done = _check(plugin, tmp_path / "nowhere")
    assert done.returncode == 1 and "does not exist" in done.stderr


def test_sync_makes_the_copies_equal_and_a_second_sync_changes_nothing(layout) -> None:
    plugin, skills = layout
    (skills / "celmis-search" / "SKILL.md").write_text("---\nname: celmis-search\ndescription: new\n---\n")
    (skills / "celmis-new").mkdir()
    (skills / "celmis-new" / "SKILL.md").write_text("---\nname: celmis-new\ndescription: x\n---\n")
    shutil.rmtree(skills / "celmis-docs")
    (plugin / "hooks" / "celmis_hook.py").write_text("# edited by hand\n")

    done = _sync(plugin, skills)
    assert done.returncode == 0, done.stderr
    assert _check(plugin, skills).returncode == 0
    assert (plugin / "skills" / "celmis-new" / "SKILL.md").is_file()
    assert not (plugin / "skills" / "celmis-docs").exists()  # removed, folder and all
    assert (plugin / "hooks" / "celmis_hook.py").read_bytes() == builder.read_hook_script()

    again = _sync(plugin, skills)
    assert again.returncode == 0 and "0 file(s)" in again.stdout


def test_sync_never_touches_files_outside_skills_hook_and_agent(layout) -> None:
    plugin, skills = layout
    keep = {p: p.read_bytes() for p in plugin.rglob("*")
            if p.is_file() and "skills" not in p.relative_to(plugin).parts
            and p.name not in {"celmis_hook.py", "celmis-explore.md"}}
    assert keep  # plugin.json, .mcp.json, README.md, bin/*, hooks.json
    assert _sync(plugin, skills).returncode == 0
    assert {p: p.read_bytes() for p in keep} == keep


@pytest.mark.skipif(not builder.BUILTIN_SKILLS.is_dir(),
                    reason="src/mcp_server/builtin_skills does not exist on this branch yet")
def test_the_repositorys_own_claude_copies_equal_the_servers_builtin_skills() -> None:
    """The CI gate. Fix a failure with `python packaging/build_plugins.py --sync`."""
    assert builder.check_claude_copies() == []


def test_the_hook_script_and_subagent_copies_in_the_repository_equal_their_sources() -> None:
    """The part of the gate that does not depend on the skills: the copies Claude Code
    installs from are byte for byte what the server serves to the other clients."""
    assert (CLAUDE / "hooks" / "celmis_hook.py").read_bytes() == builder.read_hook_script()
    assert (CLAUDE / "agents" / "celmis-explore.md").read_text() == builder.read_agent_source()


# ─── the build command ────────────────────────────────────────────────


def test_the_build_command_writes_a_package(tmp_path) -> None:
    done = _cli("--client", "codex", "--url", "https://celmis.example.com/backend",
                "--out", str(tmp_path / "o"), "--marketplace", "--skills-dir", str(CLAUDE / "skills"))
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "o" / ".agents" / "plugins" / "marketplace.json").is_file()
    assert "https://celmis.example.com/backend/mcp/" in (
        tmp_path / "o" / "plugins" / "celmis-code" / "mcp.json").read_text()


@pytest.mark.parametrize("url", ["http://celmis.example.com", "not a url", "https://u:p@celmis.example.com"])
def test_the_build_command_refuses_an_address_the_standard_forbids(url, tmp_path) -> None:
    done = _cli("--client", "cursor", "--url", url, "--out", str(tmp_path / "o"),
                "--skills-dir", str(CLAUDE / "skills"))
    assert done.returncode == 1 and done.stderr.startswith("error:")
    assert not (tmp_path / "o").exists()


@pytest.mark.parametrize("args", [
    [], ["--client", "codex"], ["--client", "codex", "--url", "https://x.example.com"],
    ["--check", "--sync"], ["--check", "--client", "codex", "--url", "https://x.example.com", "--out", "o"],
    ["--client", "emacs", "--url", "https://x.example.com", "--out", "o"],
])
def test_the_build_command_demands_one_mode_and_its_arguments(args) -> None:
    done = _cli(*args)
    assert done.returncode == 2 and "usage" in done.stderr.lower()
