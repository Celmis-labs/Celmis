"""The command palette opens the thing a row names, and every tab row names
its panel.

Live-check findings of the release run:

* NAV-7: a repository row opened /repositories and a pull-request row opened
  /pull-requests, not the item found. A repository row opens the
  repository's page; a pull-request row opens the list narrowed to that pull
  request by its exact number (there is no page per pull request), and the
  list reads that link, again when it is followed a second time.
* NAV-8: Enter typed before any row was drawn did nothing, and a waiting
  Enter opened the first row when the answer dropped the row it was pressed
  on.
* NAV-6: tab rows on /claude and in Add repository had no `aria-controls` and
  no `tabpanel`. Each tab names its panel and the panel is labelled by its tab.
* F4: the second line of the "visible to admins only" banner was the warning
  colour at 80% opacity, 3.7:1 at 12px in the light theme.

The rules themselves (the link, the ids) are tested in vitest next to the
code; these hold the pages to using them.
"""

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"


def read(rel: str) -> str:
    return (WEB / rel).read_text(encoding="utf-8")


def test_a_pull_request_row_opens_that_pull_request():
    src = read("components/command-palette/command-palette.tsx")
    assert "href: pullRequestListHref(pr)" in src
    assert 'href: "/pull-requests"' not in src, "a PR row opens the bare list again"
    assert "href: repoHref(r.slug)" in src, "a repository row no longer opens its own page"


def test_the_pull_request_list_starts_narrowed_by_its_link():
    src = read("app/(app)/pull-requests/page.tsx")
    assert "useSearchParams()" in src
    assert "pullRequestListFilters(params)" in src
    assert "useState(linked.q)" in src and "useState(linked.repo)" in src
    # useSearchParams on a prerendered page needs a Suspense boundary.
    assert re.search(r"<Suspense[^>]*>\s*<PullRequestsInner />", src)


def test_the_palette_keeps_the_highlight_on_the_row_and_waits_for_the_answer():
    src = read("components/command-palette/command-palette.tsx")
    assert "activeIndex(options, activeKey)" in src, "the highlight is a position again"
    assert "enterAction(" in src
    assert "pickWhenSettled" in src


def test_enter_with_no_rows_drawn_yet_reaches_the_wait():
    # paletteStep leaves Enter unhandled on an empty list; Enter gated on it
    # never reached enterAction's "wait", so Enter typed before the first
    # answer did nothing at all.
    src = read("components/command-palette/command-palette.tsx")
    body = src[src.index("const onKeyDown ="):src.index("const status =")]
    enter = body.index('if (e.key === "Enter")')
    assert enter < body.index("paletteStep("), "Enter is gated on the list step again"
    branch = body[enter:body.index("paletteStep(")]
    assert "enterAction(item, { prsSettled, reposSettled })" in branch
    assert "waitingEnter(options, activeKey)" in branch
    assert "step.pick" not in body


def test_a_waiting_enter_opens_only_the_row_it_was_pressed_on():
    src = read("components/command-palette/command-palette.tsx")
    assert "settledEnter(options, waiting)" in src
    # Not whatever row the highlight fell back to once the answer came in.
    assert "go(options[current])" not in src


def test_a_link_to_one_pull_request_is_its_exact_number():
    src = read("app/(app)/pull-requests/page.tsx")
    assert "useState(linked.number)" in src
    assert "number: number ?? undefined" in src, "the list is asked by search text alone again"
    # Editing the search field searches what is typed, not the linked number.
    assert "onChange={(e) => { setNumber(null); pick(setQ)(e.target.value); }}" in src


def test_the_same_link_followed_again_narrows_the_list_again():
    src = read("app/(app)/pull-requests/page.tsx")
    assert "listLinkStep(link, linkKey)" in src
    assert 'router.replace("/pull-requests", { scroll: false })' in src
    pick = src[src.index("const pick ="):src.index("return (", src.index("const pick ="))]
    assert "leaveLink();" in pick, "a filter change keeps the link on the URL again"
    assert "onPick={(b) => { setBucket(b); setOffset(0); leaveLink(); }}" in src


def test_the_claude_tabs_have_panels():
    src = read("app/(app)/claude/page.tsx")
    assert '<TabsContent value="sessions"' in src
    assert '<TabsContent value="onec"' in src
    # The panels are inside the Tabs, or they could not register with it.
    tabs = src[src.index("<Tabs value={view}"):src.index("</Tabs>")]
    assert '<TabsContent value="sessions"' in tabs and '<TabsContent value="onec"' in tabs


def test_the_add_repository_tabs_name_their_panel():
    src = read("app/(app)/repositories/_components/add-repo-dialog.tsx")
    assert 'semantics="tabs"' in src
    assert "panelId={panelId}" in src
    assert "segmentedPanelProps(panelId, way)" in src


def test_the_chats_page_has_no_tab_row_without_panels():
    # /chats switches to the 1C check with a toggle button, not a tab row.
    src = read("app/(app)/chats/page.tsx")
    assert "TabsTrigger" not in src and 'role="tab"' not in src
    assert "aria-pressed={onec}" in src


def test_the_unruled_banner_second_line_is_a_token_not_a_fade():
    src = read("components/unruled-banner.tsx")
    second = re.search(r'<div className="(mt-1 text-xs[^"]*)"', src)
    assert second, "the banner's second line is gone"
    classes = second.group(1).split()
    assert not any(c.startswith("opacity-") for c in classes), classes
    assert "text-[var(--color-muted-foreground)]" in classes, classes
