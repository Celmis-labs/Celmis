"""The factory task page shows the evidence of every run, and the Celmis review
as advice (design §4.3, §7.2).

The Evidence tab draws a section per run from the task's own read (each run
comes with its evidence), so an implementation's rows stay in sight once its
checks ran. A review row gets an "Advice" pill, never the passed or failed
one, with its findings and a link. The budget row is the task's spending
against the limit the server reports. Read with comments stripped.
"""

from __future__ import annotations

import re

from tests.web.test_a_configured_reasoning_setting_survives_the_save import (
    WEB,
    _strip_comments,
)

PAGES = WEB / "app" / "(app)" / "factory"


def _code(*parts: str) -> str:
    return _strip_comments(PAGES.joinpath(*parts).read_text(encoding="utf-8"))


def test_the_evidence_tab_has_a_section_per_run() -> None:
    page = _code("[id]", "page.tsx")
    tab = page[page.index("function EvidenceTab("):page.index("function SidePanel(")]
    assert "task.runs" in tab and "runs.map((r) =>" in tab
    assert "<EvidenceList evidence={r.evidence ?? []} />" in tab
    assert "factoryApi.run(" not in tab      # one read, not the newest run alone


def test_the_task_budget_is_the_server_s_spend_against_its_limit() -> None:
    page = _code("[id]", "page.tsx")
    assert "task.budget?.limit_usd" in page and "task.budget?.spent_usd" in page


def test_a_review_is_advice_never_a_pass() -> None:
    parts = _code("_components", "parts.tsx")
    assert re.search(r'const advice = e\.source === "review";', parts)
    assert re.search(r'advice \? \(\s*<StatusPill status="skipped" label=\{t\("factory\.evidence\.advice"\)\} />',
                     parts)
    review = parts[parts.index("function ReviewAdvice("):parts.index("export function EvidenceList(")]
    assert "factory.evidence.reviewFindings" in review and "<Link href={r.url}" in review
    assert "passed" not in review


def test_the_brief_is_shown_as_the_agent_got_it_not_as_markdown() -> None:
    page = _code("[id]", "page.tsx")
    assert "<Markdown text={brief.content}" not in page
    assert '<p className="whitespace-pre-wrap break-words font-mono text-xs">{brief.content}</p>' \
        in page
