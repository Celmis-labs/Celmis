"""An uploaded repository has no git host, so its page offers nothing that needs one.

Live check: on /repositories/<upload> the Webhook tab and "Install webhook"
were offered (the manual dialog opened with empty values), the Pull requests
tab called GET /pulls on every load and got a 400, the Branches tab showed a
permanent "local clone still holds the old branch" note, and the Versions
card was a bare icon. Also: the Related list said "Issues" in Ukrainian, and
dates followed the browser's language instead of the interface's.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
REPOS = WEB / "app" / "(app)" / "repositories"
PAGE = (REPOS / "[slug]" / "page.tsx").read_text()
MENU = (REPOS / "_components" / "repo-menu.tsx").read_text()
MESSAGES = WEB / "lib" / "i18n" / "messages"


def test_pull_list_and_webhook_render_only_for_hosted_repositories():
    assert re.search(r'tabs\.includes\("pulls"\) && \(\s*<TabsContent value="pulls">\s*<PullList', PAGE)
    assert re.search(r'tabs\.includes\("webhook"\) && \(\s*<TabsContent value="webhook"', PAGE)


def test_the_row_menu_hides_host_actions_for_uploads():
    for action in ("branch", "pulls", "webhook"):
        assert f'hosted && item("{action}"' in MENU


def test_the_reindex_note_waits_for_a_branch_change():
    assert "{branchPending && (" in PAGE
    assert not re.search(r'</Section>\s*<p[^>]*>\s*\{t\("repositories.branchReindexHint"\)', PAGE)


def test_versions_are_listed_with_an_empty_state():
    assert "repoVersionsApi.list" in PAGE and 'repoVersions.none' in PAGE


def test_dates_use_the_interface_language():
    for f in [PAGE, *(REPOS / "_components").glob("*.tsx")]:
        text = f if isinstance(f, str) else f.read_text()
        assert "formatDateTime" not in text


def test_the_related_issues_label_is_translated():
    assert 'repositories.railIssues' in PAGE
    en = json.loads((MESSAGES / "en.json").read_text())
    uk = json.loads((MESSAGES / "uk.json").read_text())
    assert en["repositories.railIssues"] == "Issues"
    assert uk["repositories.railIssues"] not in ("", "Issues")
