"""Members and teams, Code access, Sharing and the invitation page, as checked live.

  * /admin/access is for owners and admins of the workspace (every write and
    /api/access/unruled are `require_workspace_admin`). Anybody else is told
    whom to ask, and the page asks nothing the API would refuse.
  * The invite dialog keeps its link view inside the same dialog, so closing it
    gives focus back to "Invite people"; an address the API refuses is said
    under the field, not as pydantic's text in a toast.
  * The Invitations count is of the invitations still waiting, the revoke
    confirmation says "Revoke", and a phone card carries the state, the uses and
    the end.
  * Deleting a team does not refetch the deleted team's own queries (each a 404).
  * The installation administrator is told where to add a licence, not to ask
    an administrator.
  * "Joined ..." survives the full page load that ends accepting an invitation.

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
WORKSPACES = APP / "admin" / "workspaces" / "_components"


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
    assert "useWorkspaceManageState()" in gate
    assert "if (role.canManage === true) return <AccessView />;" in gate
    assert "admin.access.forbiddenTitle" in gate and "admin.access.forbiddenDesc" in gate
    assert "<LockedState" in gate
    # Nothing is asked before the role is known, and a refused role asks nothing.
    for request in ("useUnruled()", "useQuery(", "useMutation(", "<LimitsPanel"):
        assert request not in gate, request
    view = _after(page, "function AccessView")
    assert "useUnruled()" in view


@pytest.mark.parametrize("page_dir, view", [("access", "function AccessView"), ("sharing", "function SharingView")])
def test_a_membership_that_cannot_be_read_is_an_error_with_a_retry(page_dir: str, view: str) -> None:
    page = _code(APP / "admin" / page_dir / "page.tsx")
    gate = page[page.index("export default function"):page.index(view)]
    assert "<ErrorState error={role.error} onRetry={role.retry} retrying={role.retrying} />" in gate
    # The error comes first: `canManage` is undefined then too, and is not loading.
    assert gate.index("role.failed ?") < gate.index("role.canManage === undefined ?")
    hook = _code(WEB / "lib" / "use-workspace-role.ts")
    assert "failed: me.isError" in hook


@pytest.mark.parametrize("page_dir, key", [("access", "admin.access.forbiddenDesc"), ("sharing", "sharing.forbiddenDesc")])
def test_the_refusal_says_whom_to_ask_once(page_dir: str, key: str) -> None:
    page = _code(APP / "admin" / page_dir / "page.tsx")
    locked = _after(page, "<LockedState")
    locked = locked[:locked.index("/>")]
    # The page's own words replace the generic "Ask a workspace administrator".
    assert f'reason={{t("{key}")}}' in locked
    assert "description=" not in locked


def test_code_access_names_a_repository_the_way_its_dialog_does() -> None:
    page = _code(APP / "admin" / "access" / "page.tsx")
    assert "repoLabel(r.rule.repo_slug, repos.data ?? [])" in page
    assert ': r.rule.repo_slug : r.label' not in page


# ─── the invite dialog ───────────────────────────────────────────────


def test_the_link_view_stays_in_the_dialog_that_was_opened() -> None:
    dialog = _code(WORKSPACES / "invite-dialog.tsx")
    invite = _after(dialog, "export function InviteDialog")
    assert "<InviteLinkDialog" not in invite
    assert "<InviteLinkBody link={link} />" in invite
    assert "oneTimeSecret" in invite


def test_a_refused_address_is_said_under_the_field() -> None:
    dialog = _code(WORKSPACES / "invite-dialog.tsx")
    assert 'if (kind === "email" && rejectedEmail(e)) setEmailError(t("invite.emailRejected"));' in dialog
    assert "error={emailError ?? undefined}" in dialog
    assert "setEmailError(null)" in dialog


# ─── the Invitations tab ─────────────────────────────────────────────


def test_the_invitations_count_is_of_those_still_waiting() -> None:
    frame = _code(WORKSPACES / "members-frame.tsx")
    assert "pendingInvites(invites.data).length" in frame
    assert "openInvites(invites.data).length" not in frame


def test_revoking_says_revoke_and_a_phone_card_keeps_the_state() -> None:
    tab = _code(WORKSPACES / "invitations-tab.tsx")
    confirm = _after(tab, 'title: t("admin.workspaces.revokeInviteConfirm")')
    assert 'confirmLabel: t("admin.workspaces.revokeInvite")' in confirm[:300]
    assert "cardMeta={(i) => [statePill(i), usedText(i), expiresText(i)]}" in tab
    en = json.loads((MESSAGES / "en.json").read_text(encoding="utf-8"))
    assert en["admin.workspaces.revokeInviteConfirm"] == "Revoke this invitation?"


# ─── Teams ───────────────────────────────────────────────────────────


def test_deleting_a_team_does_not_ask_for_the_deleted_team_again() -> None:
    page = _code(APP / "admin" / "teams" / "page.tsx")
    remove = _after(page, "const remove = useMutation(")
    remove = remove[:remove.index("});")]
    assert "forgetDeletedTeam(qc, id)" in remove
    assert 'invalidateQueries({ queryKey: ["teams"] })' not in remove


def test_the_unruled_count_is_asked_only_for_owners_and_admins() -> None:
    # GET /api/access/unruled is `require_workspace_admin`: the Teams tab, which
    # members and editors may read, called the hook for them too and got a 403.
    # The hook reads the role itself, so no caller can send it for them.
    notice = _code(APP / "admin" / "access" / "_components" / "unruled-notice.tsx")
    hook = _after(notice, "export function useUnruled()")
    hook = hook[:hook.index("});")]
    assert "useCanManageWorkspace()" in hook
    assert "enabled: asksForUnruled(token, canManage)" in hook
    assert "enabled: !!token," not in hook
    rule = _after(notice, "export function asksForUnruled(")
    rule = rule[:rule.index("}")]
    assert "canManage === true" in rule
    teams = _code(APP / "admin" / "teams" / "page.tsx")
    assert "useUnruled()" in teams
    assert "{canManage && unruled.data && (" in teams


# ─── Sharing ─────────────────────────────────────────────────────────


def test_the_installation_administrator_is_told_where_to_add_a_licence() -> None:
    page = _code(APP / "admin" / "sharing" / "page.tsx")
    assert "session?.isAdmin" in page
    assert "reason={licenceReason}" in page
    assert 'href="/admin/health"' in page
    # Sent to System status only where it takes a key: the licence routes are
    # mounted and the licence is not set in the API's environment.
    assert 'isAdmin && !featureOff(caps.data, "license")' in page
    assert "licenceHintKey(isAdmin, licenceRoutes, licence.data?.managed_by_env)" in page
    assert 'action={hint === "sharing.licenceAddYourself" ? (' in page
    sharing = _code(WEB / "lib" / "sharing.ts")
    assert '"sharing.licenceInEnv"' in sharing
    locked = _code(WEB / "components" / "ui" / "locked-state.tsx")
    assert "reasonOverride ??" in locked


# ─── the invitation page ─────────────────────────────────────────────


def test_joined_survives_the_full_page_load() -> None:
    view = _code(WEB / "app" / "invite" / "[token]" / "invite-view.tsx")
    accept = _after(view, "const accept = async")
    keep, go = accept.index("keepFlash(window.sessionStorage"), accept.index('window.location.assign("/dashboard")')
    assert keep < go
    assert 'toast.success(t("invite.joined"' not in view
    dashboard = _code(APP / "dashboard" / "page.tsx")
    assert "takeFlash(window.sessionStorage)" in dashboard
    assert "toast.success(message)" in dashboard


# ─── every language ──────────────────────────────────────────────────


@pytest.mark.parametrize("locale", sorted(p.stem for p in MESSAGES.glob("*.json")))
@pytest.mark.parametrize("key", [
    "admin.access.forbiddenTitle", "admin.access.forbiddenDesc",
    "invite.emailRejected", "sharing.licenceAddYourself", "sharing.licenceInEnv",
])
def test_the_new_sentences_are_in_every_language(locale: str, key: str) -> None:
    messages = json.loads((MESSAGES / f"{locale}.json").read_text(encoding="utf-8"))
    assert messages.get(key, "").strip(), f"{locale} has no {key}"
    if locale != "en":
        en = json.loads((MESSAGES / "en.json").read_text(encoding="utf-8"))
        assert messages[key] != en[key], f"{locale} copies the English {key}"
