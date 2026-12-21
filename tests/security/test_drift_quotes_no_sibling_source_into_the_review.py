"""Cross-repo drift greps a PR's removed literals through sibling repositories.

The literal is the PR author's to choose, and it went to `grep -rnF` with no
`--`: a value starting with "-" was an option, and `--regexp=` is an empty
pattern that matches every line of every file. Each matched sibling line was
then rendered into the architect's prompt as `repo/file:line — excerpt`, and the
model writes the review comment the PR's author (on a public repository,
anybody) reads. The sibling's source is not theirs to read.
"""

from __future__ import annotations

from pathlib import Path

from src.review.cross_repo_drift import (
    DriftHit,
    DriftMatch,
    DriftReport,
    _grep_repo,
    extract_removed_values,
)

SIBLING_LINE = 'INTERNAL_URL = "https://billing.corp.internal/v2"  # sibling source'


def _sibling(tmp_path: Path) -> Path:
    repo = tmp_path / "sibling"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "settings.py").write_text(SIBLING_LINE + "\nOTHER = 1\n")
    return repo


def test_a_literal_that_looks_like_an_option_is_a_literal(tmp_path) -> None:
    repo = _sibling(tmp_path)
    assert _grep_repo("--regexp=", repo, "corp_billing") == []
    assert _grep_repo("-e.", repo, "corp_billing") == []


def test_a_removed_literal_starting_with_a_dash_is_not_searched_for() -> None:
    from types import SimpleNamespace

    hunk = SimpleNamespace(file_path="app.py", content='@@ -1,1 +1,0 @@\n-x = "--regexp="\n')
    pr = SimpleNamespace(hunks=[hunk], number=7)
    assert extract_removed_values(pr) == []


def test_the_prompt_names_where_a_value_is_still_used_and_quotes_none_of_it() -> None:
    report = DriftReport(
        group_name="platform", repos_scanned=["corp_billing"], elapsed_seconds=0.1,
        hits=[DriftHit(value="billing.corp.internal", pr_file="app.py", pr_line=3,
                       matches=[DriftMatch(other_repo_slug="corp_billing", file="src/settings.py",
                                           line=1, excerpt=SIBLING_LINE)])])
    prompt = report.to_markdown()
    assert "corp_billing/src/settings.py:1" in prompt
    assert "sibling source" not in prompt and "INTERNAL_URL" not in prompt
