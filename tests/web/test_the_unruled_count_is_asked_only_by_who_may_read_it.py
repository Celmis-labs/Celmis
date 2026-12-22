"""Teams and Code access asked /api/access/unruled for every visitor, and the
endpoint answers workspace administrators only, so every member and editor
who opened either page got a 403 in the console. The banner both pages draw
now asks only when the person can manage the workspace.

The rule is pinned on every place in web/ that asks for the count, not on the
banner's file alone: the members-and-access redesign asks from a hook of its
own, and a gate kept only in the banner would not reach it."""

from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"
BANNER = (WEB / "components" / "unruled-banner.tsx").read_text(encoding="utf-8")
SKIP = {"node_modules", ".next"}


def _askers() -> dict[Path, str]:
    found: dict[Path, str] = {}
    for path in WEB.rglob("*.ts*"):
        if SKIP & set(path.relative_to(WEB).parts) or ".test." in path.name:
            continue
        text = path.read_text(encoding="utf-8")
        if "unruledApi.list(" in text:
            found[path] = text
    return found


def test_the_banner_waits_for_the_right_to_read_the_count() -> None:
    assert "useCanManageWorkspace() === true" in BANNER
    assert "enabled: !!token && canManage," in BANNER, "the request goes out for everybody"


def test_it_draws_nothing_for_anybody_else() -> None:
    assert "if (!canManage || !q.data" in BANNER


def test_every_question_for_the_count_waits_for_the_right_to_read_it() -> None:
    askers = _askers()
    assert askers, "nothing asks for the count any more: update this test"
    for path, text in askers.items():
        for m in re.finditer(r"unruledApi\.list\(", text):
            start = text.rindex("useQuery(", 0, m.start())
            end = text.index("})", m.end())
            query = text[start:end]
            enabled = re.search(r"enabled:\s*([^\n]*)", query)
            where = path.relative_to(WEB)
            assert enabled, f"{where}: the count is asked for everybody"
            assert "canManage" in enabled.group(1), (
                f"{where}: the count is asked before knowing the person may read it "
                f"({enabled.group(1).strip()}); a member or an editor gets a 403"
            )
            assert "useCanManageWorkspace() === true" in text or "canManage === true" in enabled.group(1), (
                f"{where}: a role still loading (undefined) must count as no"
            )


def test_both_pages_still_show_the_count_to_administrators() -> None:
    for page in ("teams", "access"):
        text = (WEB / "app" / "(app)" / "admin" / page / "page.tsx").read_text(encoding="utf-8")
        assert "<UnruledBanner />" in text or "useUnruled(" in text, f"/admin/{page} lost the count"
