"""Review runs: dates/durations follow the app locale; dialogs hand focus back."""
from pathlib import Path

REVIEWS = Path(__file__).resolve().parents[2] / "web" / "app" / "(app)" / "reviews"
WEB = Path(__file__).resolve().parents[2] / "web"


def test_the_stage_timeline_formats_with_the_app_locale():
    src = (WEB / "components" / "review-timeline.tsx").read_text()
    assert "formatDuration(s.duration_ms, locale)" in src
    assert "formatDateTime(s.started_at, locale)" in src
    rail = (REVIEWS / "_components" / "run-rail.tsx").read_text()
    assert "formatDuration(runDurationMs(run), locale)" in rail


def test_the_pull_requests_tab_is_translated_in_ukrainian():
    uk = (WEB / "lib" / "i18n" / "messages" / "uk.json").read_text()
    assert '"prs.navLabel": "Пул-реквести"' in uk


def test_the_dialogs_and_the_finding_sheet_return_focus_to_their_opener():
    for name in ("run-review-dialog.tsx", "setup-dialogs.tsx", "findings-tab.tsx"):
        assert "onCloseAutoFocus={restoreFocus(" in (REVIEWS / "_components" / name).read_text(), name
