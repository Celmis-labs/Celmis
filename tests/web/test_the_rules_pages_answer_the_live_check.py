"""The four Rules pages (rules, memories, blocking checks, deprecations) after
the live check of their redesign: what a person without the right sees, what
the open panel does after a decision, what the header and the strip say, and
the words of their fields.

Read with comments stripped: a name surviving in prose must not count as the
name surviving in code.
"""

from __future__ import annotations

import json
import re

from tests.web.test_a_configured_reasoning_setting_survives_the_save import (
    ROOT,
    WEB,
    _strip_comments,
)

APP = WEB / "app" / "(app)"
RULES = APP / "admin" / "review-rules" / "page.tsx"
FRAME = APP / "admin" / "review-rules" / "_components" / "rules-frame.tsx"
SPLIT = APP / "admin" / "review-rules" / "_components" / "split-button.tsx"
MEMORIES = APP / "memories" / "page.tsx"
CHECKS = APP / "admin" / "compliance" / "page.tsx"
DEPRECATIONS = APP / "admin" / "deprecations" / "page.tsx"
TABS = WEB / "components" / "section-tabs.tsx"
MESSAGES = WEB / "lib" / "i18n" / "messages"

PAGES = {"rules": RULES, "memories": MEMORIES, "checks": CHECKS, "deprecations": DEPRECATIONS}


def _code(path) -> str:
    return _strip_comments(path.read_text(encoding="utf-8"))


def _messages() -> dict[str, dict[str, str]]:
    return {
        p.stem: json.loads(p.read_text(encoding="utf-8"))
        for p in sorted(MESSAGES.glob("*.json"))
    }


# ─── P9-01: no write control a member or editor cannot use ───────────────


def test_checks_and_deprecations_are_written_by_global_admins_only():
    """The rule the pages draw by. If the API loosens it, the pages should too."""
    for router in ("compliance.py", "intel.py"):
        code = (ROOT / "src" / "api" / "routers" / router).read_text(encoding="utf-8")
        assert "Depends(require_admin)" in code, router
    frame = _code(FRAME)
    assert re.search(r"function useAdminScope\(\): boolean \{\s*return useNavAccess\(\)\.isAdmin;", frame)


def test_a_non_admin_is_shown_no_write_control_on_checks_and_deprecations():
    for path, key in ((CHECKS, "admin.compliance.adminOnly"), (DEPRECATIONS, "admin.deprecations.adminOnly")):
        code = _code(path)
        assert "const canWrite = useAdminScope();" in code, path.name
        assert "primary={canWrite && !firstUse ? addButton : undefined}" in code, path.name
        assert "rowMenu={canWrite ? rowMenu : undefined}" in code, path.name
        assert "action={canWrite ? addButton : undefined}" in code, path.name
        # Why the buttons are missing, in a sentence, once the list is in.
        assert f'{{list.data && !canWrite && (\n        <Callout tone="info">{{t("{key}")}}</Callout>' in code
    assert "onEdit={canWrite ? " in _code(CHECKS)
    assert "footer={onEdit ? (" in _code(CHECKS)
    assert "onScan={canWrite ? " in _code(DEPRECATIONS)
    assert "footer={onScan ? (" in _code(DEPRECATIONS)


def test_a_refused_write_is_said_in_words_not_in_the_apis_text():
    checks = _code(CHECKS)
    assert 'failureText(e, t("admin.compliance.adminOnly"))' in checks
    # The dialog and both toasts go through the one sentence.
    assert "(e as Error).message" not in checks
    assert "error={save.error ? failed(save.error) : undefined}" in checks
    deps = _code(DEPRECATIONS)
    assert 'failureText(e, t("admin.deprecations.adminOnly"))' in deps
    assert "e.message" not in deps.replace("refusal(e)", "")
    assert "refusal(create.error)" in deps


# ─── P9-02: the open panel after approve or reject ───────────────────────


def test_a_decision_that_takes_the_open_row_out_of_the_list_opens_the_next():
    for path, mutation in ((RULES, "setStatus"), (MEMORIES, "one")):
        code = _code(path)
        assert f"{mutation}.mutate({{ id, status }}" in code, path
        assert "openAfterDecision(now, String(id), status, idsAtClick)" in code, path
        # Every approve and reject on the page goes through it.
        assert "onStatus={(status) => openRow && decide(openRow.id, status)}" in code, path
        assert f"{mutation}.mutate({{ id: " not in code, path


def test_the_move_after_a_decision_reads_the_page_when_the_request_returns():
    """Approve, then close the panel or type a search before the answer: the
    success handler used the click's `set` and `openId`, reopened the closed
    panel and put the old query string back."""
    latest = _code(WEB / "lib" / "use-latest.ts")
    assert "useLayoutEffect(() => {\n    ref.current = value;\n  });" in latest
    for path in (RULES, MEMORIES):
        code = _code(path)
        assert 'import { useLatest } from "@/lib/use-latest";' in code, path
        assert "const latest = useLatest({ openId, filter, set, ids: visible.map((r) => String(r.id)) });" in code, path
        decide = code.split("const decide = ", 1)[1].split("\n  };", 1)[0]
        handler = decide.split("onSuccess:", 1)[1]
        assert "const now = latest.current;" in handler, path
        assert "if (move) now.set(move);" in handler, path
        # Nothing of the click's render is read once the request is back.
        assert "openId" not in handler and "filter" not in handler.replace("now.filter", ""), path
        assert re.search(r"[^.]set\(", handler) is None, path
        # Deleting the open row closes the panel the same way.
        assert "if (now.openId === String(" in code, path


# ─── P9-03 / M-11: the title is the name of the open kind ────────────────


def test_the_title_is_the_kind_the_strip_marks_as_current():
    frame = _code(FRAME)
    assert "title={t(`admin.reviewRules.kind.${current}`)}" in frame
    assert 'title={t("admin.reviewRules.pageTitle")}' not in frame
    for kind, path in PAGES.items():
        code = _code(path)
        assert re.search(rf'<RulesHeader\s+current="{kind}"', code), path
        assert f'current="{kind}"' in code.split("<RulesKindNav", 1)[1], path


# ─── M-02: the scope picker is not in the header ─────────────────────────


def test_the_scope_picker_sits_with_the_list_not_beside_the_title():
    frame = _code(FRAME)
    header = frame.split("export function RulesHeader", 1)[1].split("export function", 1)[0]
    assert "secondary" not in header and "scope" not in header
    for path in (RULES, MEMORIES):
        code = _code(path)
        nav = code.split("<RulesKindNav", 1)[1].split("/>", 1)[0]
        assert "scope={<ScopeSelect" in nav, path


# ─── P9-04 / M-04: the kind strip and the keyboard, the current tab in view ─


def test_the_kind_strip_moves_with_the_arrows_and_keeps_the_current_kind_in_view():
    frame = _code(FRAME)
    assert "onKeyDown={onKeyDown}" in frame
    assert "stripKeyTarget(e.key, at, links.length)" in frame
    assert "keepCurrentInView(navRef.current)" in frame
    tabs = _code(TABS)
    assert "keepCurrentInView(rowRef.current)" in tabs
    assert "ref={rowRef}" in tabs


# ─── P9-07 / M-08: a long title is read in full in the panel ─────────────


def test_panel_titles_wrap_instead_of_being_cut():
    frame = _code(FRAME)
    title = frame.split("export function PanelTitle", 1)[1].split("export function", 1)[0]
    assert "whitespace-normal" in title and "break-words" in title
    assert "title={text}" in title
    assert "title={<PanelTitle text={rule.title} />}" in _code(RULES)
    assert "title={<PanelTitle text={row.name} />}" in _code(CHECKS)
    assert "title={<PanelTitle text={row.symbol} mono />}" in _code(DEPRECATIONS)


# ─── P9-08: the room in the prompt says what it counts ───────────────────


def test_the_prompt_room_says_it_counts_the_workspace_memories_too():
    code = _code(MEMORIES)
    assert 't("memories.budgetHintRepo", { repo })' in code
    assert 't("memories.budgetHintWorkspace")' in code
    for lang, m in _messages().items():
        assert "{repo}" in m["memories.budgetHintRepo"], lang


# ─── P9-12 / M-17 / M-18: the words ──────────────────────────────────────


def test_the_empty_memories_list_does_not_point_at_a_button_above_it():
    en = _messages()["en"]
    assert "above" not in en["memories.emptyDesc"]


def test_the_locked_memories_page_does_not_say_who_may_open_it_twice():
    """LockedState already says "Only {role} can open it."; the description
    says what the page is."""
    for lang, m in _messages().items():
        assert m["memories.forbiddenDesc"] != m["memories.lockedRole"], lang
    en = _messages()["en"]["memories.forbiddenDesc"]
    assert not re.search(r"owner|admin|editor|access", en, re.I)


def test_ukrainian_memories_say_robochyi_prostir_like_the_rest_of_the_page():
    uk = _messages()["uk"]
    for key, value in uk.items():
        if key.startswith("memories.") or key.startswith("admin.reviewRules."):
            assert "оркспейс" not in value, key
    assert uk["memories.scope.workspace"] == uk["admin.reviewRules.scopeWorkspaceShort"]


def test_the_deprecation_dialog_has_a_description_of_its_own():
    """Without one FormDialog repeats the title as the spoken description."""
    assert 'description={t("admin.deprecations.newDesc")}' in _code(DEPRECATIONS)


# ─── P9-11 / M-09: "Optional" once ───────────────────────────────────────


OPTIONAL_LABELS = {
    "admin.compliance.labelDescription": CHECKS,
    "admin.deprecations.replacementLabel": DEPRECATIONS,
    "admin.reviewRules.labelGlob": RULES,
    "admin.reviewRules.labelGood": RULES,
    "admin.reviewRules.labelBad": RULES,
    "memories.labelGlob": MEMORIES,
}


def test_an_optional_field_says_optional_once():
    for lang, m in _messages().items():
        for key in OPTIONAL_LABELS:
            assert not re.search(r"[(（]", m[key]), f"{lang} {key}: {m[key]!r}"
    for key, path in OPTIONAL_LABELS.items():
        code = _code(path)
        at = code.index(f'label={{t("{key}")}}')
        field = code[at:code.index("/>", at)]
        assert "optional" in field, f"{key} is optional and its field does not say so"


def test_check_severities_are_words_not_raw_values():
    for lang, m in _messages().items():
        assert m["admin.compliance.severityError"] != "error", lang
        assert m["admin.compliance.severityWarn"] != "warn", lang


# ─── P9-13: an unavailable way to add a rule can be reached ──────────────


def test_unavailable_menu_items_stay_focusable_and_do_nothing():
    code = _code(SPLIT)
    item = code.split("<DropdownMenuItem", 1)[1].split(">", 1)[0]
    assert "disabled={" not in item.replace("aria-disabled={", "")
    assert "aria-disabled={item.disabled || undefined}" in item
    assert "e.preventDefault()" in code


# ─── M-07: the library dialog's buttons stay on screen ───────────────────


def test_the_library_list_scrolls_between_a_fixed_header_and_footer():
    code = _code(RULES)
    library = code.split("function LibraryDialog", 1)[1]
    assert "max-h-[85vh]" not in library
    assert '<DialogContent size="md" className="flex flex-col overflow-hidden">' in library
    assert "min-h-0 flex-1" in library and "overflow-y-auto" in library
    assert '<DialogFooter className="flex shrink-0' in library


# ─── M-14: a table at 768px shows its first column and its state ─────────


def test_narrow_tables_leave_out_their_secondary_columns():
    assert 'useMediaQuery("(min-width: 1280px)", true)' in _code(FRAME)
    for path, dropped in (
        (RULES, '["severity", "source"]'),
        (MEMORIES, '["source"]'),
        (CHECKS, '["severity", "blocking"]'),
        (DEPRECATIONS, '["replacement", "removal"]'),
    ):
        code = _code(path)
        assert "const wide = useWideTable();" in code, path
        assert f"], wide, {dropped});" in code, path


def test_below_xl_the_first_column_takes_only_the_room_that_is_left():
    """A nowrap name capped at 34rem made the column as wide as the name, so
    at 768px State was still off screen. Below xl the column fills what the
    other columns leave (w-full + max-w-0) and the name is cut there."""
    for path, cap in ((RULES, "34rem"), (MEMORIES, "40rem"), (CHECKS, "30rem"), (DEPRECATIONS, "28rem")):
        code = _code(path)
        first = code.split("columnsForWidth<", 1)[1].split("priority: 1", 1)[1].split("\n    },", 1)[0]
        assert re.search(r'className: "w-full min-w-\[8rem\] max-w-0 xl:w-auto xl:min-w-\[\d+rem\] xl:max-w-none"', first), path
        assert f"block truncate" in first and f"xl:max-w-[{cap}]" in first, path
        assert f" max-w-[{cap}]" not in first, path


# ─── P9-01: an empty list does not tell a reader to add one ──────────────


def test_the_empty_list_asks_only_who_can_act_to_add_one():
    for path, key in ((CHECKS, "admin.compliance"), (DEPRECATIONS, "admin.deprecations")):
        code = _code(path)
        assert f'description={{t(canWrite ? "{key}.emptyDesc" : "{key}.emptyDescReadOnly")}}' in code, path
    for lang, m in _messages().items():
        for key in ("admin.compliance.emptyDescReadOnly", "admin.deprecations.emptyDescReadOnly"):
            assert m[key].strip() and m[key] != m[key.replace("ReadOnly", "")], (lang, key)
    en = _messages()["en"]
    for key in ("admin.compliance.emptyDescReadOnly", "admin.deprecations.emptyDescReadOnly"):
        assert not re.match(r"(Add|Mark)\b", en[key]), key
