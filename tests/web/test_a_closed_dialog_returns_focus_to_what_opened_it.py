"""A dialog opened from state has no DialogTrigger, so Radix put focus on <body>
when it closed. The shared Dialog now remembers the opener and returns to it;
a secret field and a file drop hand focus to the control that replaces the one
that was pressed; the Close label of the corner X is translated."""

from __future__ import annotations

from pathlib import Path

UI = Path(__file__).resolve().parents[2] / "web" / "components" / "ui"


def _src(name: str) -> str:
    return (UI / name).read_text()


def test_dialog_returns_focus_to_the_opener():
    s = _src("dialog.tsx")
    assert "focusReturnTarget(openerRef.current)" in s
    assert "onCloseAutoFocus?.(e)" in s  # the caller's handler runs first
    assert "e.defaultPrevented" in s  # and its preventDefault is respected


def test_dialog_close_label_is_translated():
    s = _src("dialog.tsx")
    assert 'closeLabel = "Close"' not in s
    assert 't("ui.forms.dialog.close")' in s


def test_secret_cancel_focuses_replace():
    s = _src("secret-field.tsx")
    assert "replaceRef.current?.focus()" in s
    assert "focusReplace.current = true" in s


def test_file_remove_focuses_the_chooser():
    s = _src("file-drop.tsx")
    assert "chooser.current?.focus()" in s
    assert "refocus.current = true" in s
