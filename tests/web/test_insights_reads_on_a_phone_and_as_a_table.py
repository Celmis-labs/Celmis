"""Insights (/analytics and /productivity) reads on a phone, by touch and as a table.

Each test pins one thing a live check found missing:

* the Data sources row wraps, so a 390px phone does not scroll sideways;
* a chart's description is never cut to one line with the rest in a tooltip,
  which a touch screen does not show;
* every chart has the table view, a real <thead> of <th scope="col"> cells,
  and its toggle says "Hide table" while open;
* with no repository switched on the page does not also say "nothing happened
  in the last 30 days";
* a phone card names every figure it shows and says "repo #number" once;
* the Reviews subtitle names the cost only to whoever is shown it, and does
  not change its wording while the role loads;
* the Data sources note does not link to Review settings, which has no
  Data sources section yet and would open on General.

Read with comments stripped, so a comment describing a rule cannot stand in
for the rule.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"
EE = WEB / "ee" / "analytics"


def _code(path: Path) -> str:
    source = path.read_text(encoding="utf-8")
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    source = re.sub(r"\{/\*.*?\*/\}", "", source, flags=re.S)
    return re.sub(r"^\s*//.*$", "", source, flags=re.M)


def _en() -> dict[str, str]:
    return json.loads((WEB / "lib" / "i18n" / "messages" / "en.json").read_text(encoding="utf-8"))


def test_the_data_sources_buttons_wrap_instead_of_widening_the_page() -> None:
    sync = _code(EE / "productivity-sync.tsx")
    # The div that opens right before the "Sync now" button holds the row.
    before = sync[: sync.index('<Button size="sm" variant="outline" loading={run.isPending')]
    row = re.findall(r'<div className="([^"]*)">\s*$', before)
    assert row, "the row of sync buttons is gone"
    assert "flex-wrap" in row[-1].split()
    assert 'CardHeader className="flex flex-row flex-wrap' in sync


def test_a_chart_description_is_shown_in_full_not_in_a_tooltip() -> None:
    card = _code(WEB / "components" / "chart-card.tsx")
    para = re.search(r"\{description && \(\s*<p([^>]*)>", card)
    assert para, "the description paragraph is gone"
    attrs = para.group(1)
    assert "title=" not in attrs
    assert "truncate" not in attrs and "line-clamp-1" not in attrs


def test_the_table_view_has_a_head_and_says_what_its_toggle_will_do() -> None:
    table = _code(WEB / "components" / "chart-table.tsx")
    assert "<THead>" in table and "<TH " in table and 'scope="col"' in table
    assert 't(open ? "analytics.tableHide" : "analytics.tableView")' in table
    assert "onToggle=" in table
    en = _en()
    assert en["analytics.tableView"] == "Show as table"
    assert en["analytics.tableHide"] == "Hide table"


def test_every_chart_of_both_views_ends_in_the_shared_table() -> None:
    reviews = _code(EE / "analytics-view.tsx")
    delivery = _code(EE / "productivity-charts.tsx")
    assert "<details" not in reviews and "<details" not in delivery, "a table view of its own"
    # Daily bars, outcomes, and the horizontal bars (severity, category).
    for name in ("function DailyBars", "function OutcomeBar", "function HBars"):
        body = reviews[reviews.index(name) :]
        body = body[: body.find("\nfunction ", 1) if body.find("\nfunction ", 1) > 0 else len(body)]
        assert "<ChartTable" in body, f"{name} has no table view"
    # Stacked bars, lines, size buckets and deployments.
    for name in ("function StackedBars", "function LineSeries", "function SizeBars", "function DeployTimeline"):
        body = delivery[delivery.index(name) :]
        nxt = body.find("\nexport function ", 1)
        body = body[: nxt if nxt > 0 else len(body)]
        assert "<TableView" in body, f"{name} has no table view"
    assert "<ChartTable" in delivery


def test_with_no_repository_switched_on_the_page_does_not_report_a_quiet_period() -> None:
    view = _code(EE / "productivity-view.tsx")
    assert 'quiet && !noRepos && <p' in view
    assert 't(noRepos ? "productivity.insights.notMeasured" : "productivity.emptyShort")' in view
    assert _en()["productivity.insights.notMeasured"]


def test_a_phone_card_names_its_figures_and_says_the_pull_request_once() -> None:
    view = _code(EE / "productivity-view.tsx")
    devs = view[view.index("function DeveloperTable") :]
    for col in ("merged", "lines", "median", "reviews", "comments"):
        line = re.search(rf'\{{ id: "{col}",[^\n]*', devs)
        assert line and 'cards: "hide"' in line.group(0), f"{col} would be a bare number on a card"
    assert '`${t("productivity.col.merged")} ${d.prs_merged}`' in devs
    prs = view[view.index("function PrTable") : view.index("function DeveloperTable")]
    meta = prs[prs.index("cardMeta=") : prs.index("loading=")]
    assert "p.repo" not in meta, "the card's first line already says repo #number"


def test_the_reviews_subtitle_names_the_cost_only_to_whoever_sees_it() -> None:
    frame = _code(EE / "insights-frame.tsx")
    header = frame[frame.index("export function InsightsHeader") : frame.index("export function InsightsToolbar")]
    # The role hook is undefined while it loads, so an owner would first read
    # the no-cost subtitle. The summary says it exactly: it carries cost_usd
    # when, and only when, the cost tile is shown.
    assert "useCanManageWorkspace" not in header
    assert "seesCost = false" in header
    assert "subtitleKey(view, seesCost)" in header
    reviews = _code(EE / "analytics-view.tsx")
    assert '<InsightsHeader view="reviews" seesCost={!!summary.data?.cost_usd} />' in reviews
    assert "{s.cost_usd && (" in reviews, "the cost tile no longer follows cost_usd"
    en = _en()
    assert "cost" in en["analytics.insights.subtitleReviews"]
    assert "cost" not in en["analytics.insights.subtitleReviewsNoCost"]


def test_the_data_sources_note_does_not_send_you_to_a_page_without_them() -> None:
    view = _code(EE / "productivity-view.tsx")
    block = view[view.index('<section id="data-sources"') :]
    block = block[: block.index("</section>")]
    assert 'href="/review-settings"' not in block
    assert "<Link" not in block
    assert 't("productivity.insights.movingLater")' in block
    note = _en()["productivity.insights.movingLater"]
    assert "Review settings" in note and "here" in note
    assert "productivity.insights.movingTo" not in _en()
