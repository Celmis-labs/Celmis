"""Dockerfile.engine and deploy/engine/: what the engine image is made of.

Static checks, so CI holds them without Docker: the managed settings the
image bakes in are the ones Celmis generates (src/factory/engine_image.py),
the adapter is installed from a lockfile at exact versions with integrity
hashes and no install script, the base is pinned by digest, the user is the
engine's own uid, and nothing named like a credential is set in the image.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from src.engine_host.config import RUNNER_UID, SANDBOX_UIDS, EngineHostConfig
from src.factory.engine_image import (
    CLAUDE_CODE_ACP_COMMAND,
    CLAUDE_CODE_SESSION_META,
    IMAGE_ENGINES,
    OPENCODE_ACP_COMMAND,
    render_managed_settings,
)

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = (ROOT / "Dockerfile.engine").read_text(encoding="utf-8")
DEPLOY = ROOT / "deploy" / "engine"


def _instructions() -> list[str]:
    """The Dockerfile without comments, continuation lines joined."""
    lines = [ln for ln in DOCKERFILE.splitlines() if not ln.lstrip().startswith("#")]
    return [s.strip() for s in "\n".join(lines).replace("\\\n", " ").splitlines() if s.strip()]


def test_the_managed_settings_in_the_image_are_the_generated_ones():
    assert (DEPLOY / "managed-settings.json").read_text(encoding="utf-8") == \
        render_managed_settings()
    assert "COPY deploy/engine/managed-settings.json /etc/claude-code/managed-settings.json" \
        in _instructions()
    settings = json.loads(render_managed_settings())
    assert {"WebFetch", "WebSearch", "Bash", "BashOutput", "KillShell"} <= set(settings["permissions"]["deny"])
    assert settings["disableAllHooks"] is True


def test_a_server_session_starts_in_the_default_mode_never_auto():
    """Every action is asked of the runner's policy over ACP: auto mode, where
    the pinned adapter starts when no mode is set, would let Claude Code's own
    check decide, and behind the forwarder it writes a notice into the agent's
    message, which became a task's clarification on the stand."""
    permissions = json.loads(render_managed_settings())["permissions"]
    assert permissions["defaultMode"] == "default"
    assert permissions["disableAutoMode"] == "disable"
    assert permissions["disableBypassPermissionsMode"] == "disable"


def test_the_session_loads_no_setting_source_and_offers_no_web_tool():
    options = CLAUDE_CODE_SESSION_META["claudeCode"]["options"]
    assert options["settingSources"] == []
    assert {"WebFetch", "WebSearch", "Bash", "BashOutput", "KillShell"} <= set(options["disallowedTools"])


def test_each_engine_is_one_exact_version_from_a_lockfile_with_hashes():
    package = json.loads((DEPLOY / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((DEPLOY / "package-lock.json").read_text(encoding="utf-8"))
    deps = package["dependencies"]
    assert sorted(deps) == ["@agentclientprotocol/claude-agent-acp", "opencode-ai"]
    assert lock["lockfileVersion"] == 3
    assert lock["packages"][""]["dependencies"] == deps
    for name, version in deps.items():
        assert re.fullmatch(r"\d+\.\d+\.\d+", version), "an exact version, no range"
        assert lock["packages"][f"node_modules/{name}"]["version"] == version
    # OpenCode's native binaries are its optional packages, at the same version.
    opencode = lock["packages"]["node_modules/opencode-ai"]
    for platform in ("opencode-linux-x64", "opencode-linux-arm64"):
        assert opencode["optionalDependencies"][platform] == deps["opencode-ai"]
        assert lock["packages"][f"node_modules/{platform}"]["version"] == deps["opencode-ai"]
    for name, entry in lock["packages"].items():
        if name:
            assert entry.get("integrity", "").startswith("sha512-"), name
            assert entry.get("resolved", "").startswith("https://registry.npmjs.org/"), name
    run = " ".join(i for i in _instructions() if i.startswith("RUN"))
    assert "npm ci --omit=dev --ignore-scripts" in run
    assert "npm install" not in run


def test_the_adapter_is_the_command_the_runner_starts():
    assert CLAUDE_CODE_ACP_COMMAND == ("claude-agent-acp",)
    assert "/usr/local/bin/claude-agent-acp" in DOCKERFILE


def test_the_image_ships_both_server_engines_as_the_commands_the_runner_starts():
    from src.factory.engines import ENGINES, Launch
    from src.factory.protocol import Placement

    assert IMAGE_ENGINES == ("claude-code", "opencode")
    for name in IMAGE_ENGINES:
        assert ENGINES[name].launch[Placement.SERVER] is Launch.ACP
    assert ENGINES["claude-code"].acp_command == CLAUDE_CODE_ACP_COMMAND
    assert ENGINES["opencode"].acp_command == OPENCODE_ACP_COMMAND == ("opencode", "acp")
    run = " ".join(i for i in _instructions() if i.startswith("RUN"))
    # Linked to the platform's binary itself: no install script put it there.
    assert '/opt/celmis-engine/node_modules/$oc/bin/opencode" /usr/local/bin/opencode' in run
    assert "oc=opencode-linux-x64" in run and "oc=opencode-linux-arm64" in run


def test_the_base_is_pinned_by_digest():
    froms = [i for i in _instructions() if i.startswith("FROM ")]
    assert froms and all(re.search(r"@sha256:[0-9a-f]{64}", f) for f in froms), froms


def test_the_image_runs_as_the_engine_s_own_user():
    args = dict(re.findall(r"^ARG (ENGINE_[UG]ID)=(\d+)$", DOCKERFILE, re.M))
    default = EngineHostConfig(image="x")
    assert int(args["ENGINE_UID"]) == default.engine_uid
    assert int(args["ENGINE_GID"]) == default.engine_gid
    uid = int(args["ENGINE_UID"])
    assert uid not in (0, RUNNER_UID) and uid not in SANDBOX_UIDS
    users = [i for i in _instructions() if i.startswith("USER ")]
    assert users[-1] == "USER ${ENGINE_UID}:${ENGINE_GID}"


def test_no_credential_is_set_in_the_image():
    names = []
    for instruction in _instructions():
        if instruction.startswith(("ENV ", "ARG ")):
            names += re.findall(r"([A-Z][A-Z0-9_]*)=", instruction)
    credentialish = [n for n in names if any(w in n for w in ("KEY", "TOKEN", "SECRET",
                                                               "PASSWORD", "AUTH"))]
    assert credentialish == []
    assert "ANTHROPIC" not in " ".join(names)
    assert not re.search(r"\bgit\b", " ".join(i for i in _instructions()
                                                if i.startswith("RUN")).replace("ripgrep", ""))


def test_the_engine_s_own_directories_are_where_engine_host_mounts_tmpfs():
    from src.engine_host.config import ENGINE_HOME
    from src.engine_host.spec import IMAGE_OWNED_ENV, container_spec

    env = dict(re.findall(r"([A-Z_]+)=(\S+)", " ".join(i for i in _instructions()
                                                       if i.startswith("ENV "))))
    assert env["HOME"] == ENGINE_HOME
    assert env["CLAUDE_CONFIG_DIR"].startswith(ENGINE_HOME + "/")
    tmpfs = container_spec(EngineHostConfig(image="x"), "r1")["HostConfig"]["Tmpfs"]
    assert ENGINE_HOME in tmpfs and "/tmp" in tmpfs
    assert {"HOME", "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME", "TMPDIR"} <= IMAGE_OWNED_ENV
