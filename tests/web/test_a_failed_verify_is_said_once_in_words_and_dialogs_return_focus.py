"""A failed Verify is one translated sentence next to the provider, with the
backend text behind "Show details"; a dialog opened from state gives focus back."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"
CONN = WEB / "app/(app)/connections/_components"


def read(p):
    return Path(p).read_text()


def test_a_failed_verify_is_not_toasted_and_has_no_doubled_prefix():
    for path in (CONN / "code-host-row.tsx", WEB / "components/jira-connection-card.tsx"):
        src = read(path)
        assert "connections.providerError" not in src, path
        assert "toast.error(" not in src.split("const verify = useMutation")[1].split("const ")[0], path


def test_the_row_and_the_dialog_show_the_sentence_and_hide_the_raw_text():
    check = read(CONN / "use-connection-check.ts")
    assert "verifyErrorSentence(" in check
    for path in (CONN / "code-host-row.tsx", WEB / "components/jira-connection-card.tsx"):
        src = read(path)
        assert "<ErrorDetails" in src and "verifyErrorSentence(" in src


def test_the_sentences_exist_in_english_and_ukrainian():
    import json
    keys = ["badToken", "forbidden", "notFound", "network", "other"]
    for lang in ("en", "uk"):
        msgs = json.loads(read(WEB / f"lib/i18n/messages/{lang}.json"))
        for k in keys + ["showDetails", "hideDetails"]:
            assert msgs.get(f"connections.verifyError.{k}"), (lang, k)


def test_dialogs_opened_from_state_return_focus_to_their_trigger():
    expect = [
        CONN / "code-host-row.tsx",
        CONN / "side-panel.tsx",
        WEB / "components/jira-connection-card.tsx",
        WEB / "app/(app)/admin/notifications/page.tsx",
    ]
    for path in expect:
        assert "useReturnFocus(" in read(path), path
    assert "onCloseAutoFocus" in read(WEB / "app/(app)/admin/notifications/_components/channel-dialog.tsx")
