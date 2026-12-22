"""The Claude connect dialog on /claude: what it starts on, and what it refuses.

Two things the live check found:

  * Escape, then "Connect" again, opened on the Workspace scope picked last
    time. Closing reset the token and the checkbox and forgot the scope.

  * Workspace scope plus a subscription token (sk-ant-oat…) left Save on. The
    server refuses that pair (src/agent/connection.py save_token: a shared
    slot holds an API key only), so the only answer was a 400 toast after the
    click. Save is now off and the reason sits under the field.

The decision itself is tested in claude-connection-logic.test.ts. Read as
source here: what is asserted is that the component uses that decision for
Save, the checkbox and the message, and resets the scope on close.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPONENTS = ROOT / "web" / "app" / "(app)" / "claude" / "_components"
DIALOG = COMPONENTS / "claude-connection.tsx"
LOGIC = COMPONENTS / "claude-connection-logic.ts"
CONNECTION = ROOT / "src" / "agent" / "connection.py"


def _source() -> str:
    return DIALOG.read_text(encoding="utf-8")


def _body(src: str, name: str) -> str:
    m = re.search(rf"const {name} = \([^)]*\) => \{{(.*?)\}};\n", src, re.S)
    assert m, f"{name} not found in {DIALOG.name}"
    return m.group(1)


def test_closing_the_dialog_resets_the_scope_to_its_default() -> None:
    src = _source()
    reset = _body(src, "resetForm")
    assert "setScope(DEFAULT_CONNECT_SCOPE)" in reset
    assert 'setOat("")' in reset and "resetAck()" in reset
    assert "resetForm()" in _body(src, "changeOpen"), (
        "closing the dialog (Escape, Cancel, the cross) must reset the whole form")
    assert "useState<ConnectScope>(DEFAULT_CONNECT_SCOPE)" in src


def test_a_saved_token_also_starts_the_next_dialog_over() -> None:
    src = _source()
    success = re.search(r"onSuccess: \(\) => \{(.*?)\n    \},", src, re.S)
    assert success and "resetForm()" in success.group(1)


def test_save_follows_the_shared_decision() -> None:
    src = _source()
    assert "connectFormState(" in src
    assert "submitDisabled={!canSave}" in src
    # The prefix test lives in one place, next to its tests.
    assert "sk-ant-oat" not in src.replace('placeholder="sk-ant-api…"', "")


def test_the_reason_is_under_the_key_field_and_the_callout_does_not_repeat_it() -> None:
    src = _source()
    field = re.search(
        r"<Field\s+label=\{t\(\"claude\.connection\.key\"\)\}\s+"
        r"error=\{workspaceRefusesToken \? t\(\"claude\.workspaceWarning\"\) : undefined\}",
        src)
    assert field, "the key field must carry the workspace warning as its error"
    assert ('{scope === "workspace" && !workspaceRefusesToken && (\n'
            '          <Callout tone="warning" variant="soft">{t("claude.workspaceWarning")}</Callout>'
            ) in src


def test_the_acknowledgement_checkbox_is_shown_by_needs_ack() -> None:
    src = _source()
    block = re.search(r"\{needsAck && \((.*?)\n        \)\}", src, re.S)
    assert block, "the terms callout must be shown by needsAck"
    body = block.group(1)
    assert "<Checkbox" in body and "checked={acknowledged}" in body
    assert 't("claude.subscriptionTermsAccept")' in body


def test_the_page_and_the_server_agree_on_the_prefix() -> None:
    logic = LOGIC.read_text(encoding="utf-8")
    server = re.search(r'^TOKEN_PREFIX = "([^"]+)"', CONNECTION.read_text(encoding="utf-8"), re.M)
    assert server
    assert f'SUBSCRIPTION_TOKEN_PREFIX = "{server.group(1)}"' in logic
    # And the server still refuses the pair the page disables.
    assert 'if scope != "personal" and kind == KIND_OAUTH:' in CONNECTION.read_text(encoding="utf-8")
