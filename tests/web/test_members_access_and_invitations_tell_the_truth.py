"""Code access, Teams and Sharing, as checked live.

  * /admin/access is for owners and admins of the workspace (every write and
    /api/access/unruled are `require_workspace_admin`). Anybody else is told
    whom to ask, and the page asks nothing the API would refuse.
  * Deleting a team does not refetch the deleted team's own queries (each a 404).
  * The installation administrator is told where to add a licence, not to ask
    an administrator.

Read with comments stripped, so a comment describing the rule cannot stand in
for the rule.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "web"
APP = WEB / "app" / "(app)"
MESSAGES = WEB / "lib" / "i18n" / "messages"


def _code(path: Path) -> str:
    source = path.read_text(encoding="utf-8")
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"^\s*//.*$", "", source, flags=re.M)


def _after(text: str, marker: str) -> str:
    assert marker in text, marker
    return text[text.index(marker):]


# ─── Code access ─────────────────────────────────────────────────────


def test_code_access_is_drawn_only_for_owners_and_admins() -> None:
    page = _code(APP / "admin" / "access" / "page.tsx")
    gate = page[page.index("export default function AccessPage"):page.index("function AccessView")]
    assert "useCanManageWorkspace()" in gate
    assert "if (canManage === true) return <AccessView />;" in gate
    assert "admin.access.forbiddenTitle" in gate and "admin.access.forbiddenDesc" in gate
    assert "<LockedState" in gate
    # Nothing is asked before the role is known, and a refused role asks nothing.
    for request in ("useUnruled()", "useQuery(", "useMutation(", "<LimitsPanel"):
        assert request not in gate, request
    view = _after(page, "function AccessView")
    assert "useUnruled()" in view


def test_code_access_names_a_repository_the_way_its_dialog_does() -> None:
    page = _code(APP / "admin" / "access" / "page.tsx")
    assert "repoLabel(r.rule.repo_slug, repos.data ?? [])" in page
    assert ': r.rule.repo_slug : r.label' not in page


# ─── Teams ───────────────────────────────────────────────────────────


def test_deleting_a_team_does_not_ask_for_the_deleted_team_again() -> None:
    page = _code(APP / "admin" / "teams" / "page.tsx")
    remove = _after(page, "const remove = useMutation(")
    remove = remove[:remove.index("});")]
    assert "forgetDeletedTeam(qc, id)" in remove
    assert 'invalidateQueries({ queryKey: ["teams"] })' not in remove


# ─── Sharing ─────────────────────────────────────────────────────────


def test_the_installation_administrator_is_told_where_to_add_a_licence() -> None:
    page = _code(APP / "admin" / "sharing" / "page.tsx")
    assert "session?.isAdmin" in page
    assert 'reason={addsLicence ? t("sharing.licenceAddYourself") : undefined}' in page
    assert 'href="/admin/health"' in page
    locked = _code(WEB / "components" / "ui" / "locked-state.tsx")
    assert "reasonOverride ??" in locked


# ─── every language ──────────────────────────────────────────────────


@pytest.mark.parametrize("locale", sorted(p.stem for p in MESSAGES.glob("*.json")))
@pytest.mark.parametrize("key", [
    "admin.access.forbiddenTitle", "admin.access.forbiddenDesc",
    "sharing.licenceAddYourself",
])
def test_the_new_sentences_are_in_every_language(locale: str, key: str) -> None:
    messages = json.loads((MESSAGES / f"{locale}.json").read_text(encoding="utf-8"))
    assert messages.get(key, "").strip(), f"{locale} has no {key}"
    if locale != "en":
        en = json.loads((MESSAGES / "en.json").read_text(encoding="utf-8"))
        assert messages[key] != en[key], f"{locale} copies the English {key}"
