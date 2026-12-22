"""The command palette opens the thing a row names, and every tab row names
its panel.

Live-check findings of the release run:

* NAV-7: a repository row opened /repositories and a pull-request row opened
  /pull-requests, not the item found. A repository row opens the
  repository's page; a pull-request row opens the list narrowed to that pull
  request's repository and exact number, with its side panel open (there is
  no page per pull request). The list keeps its filters and the open row in
  the URL, so the link works again when it is followed a second time.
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
    link = (WEB / "lib/pr-list-link.ts").read_text(encoding="utf-8")
    # The row's id is what the page's side panel opens on (`open`).
    assert "open: pr.id" in link, "the link no longer opens the pull request's panel"
    src = read("app/(app)/pull-requests/page.tsx")
    assert "useUrlFilters(PR_FILTER_SCHEMA)" in src, "the filters are no longer read from the URL"
    assert 'useUrlParam("open")' in src, "the open row is no longer read from the URL"
    # useSearchParams on a prerendered page needs a Suspense boundary.
    assert re.search(r"<Suspense[^>]*>\s*<PullRequests />", src)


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
    logic = read("app/(app)/pull-requests/_components/pr-logic.ts")
    schema = logic[logic.index("export const PR_FILTER_SCHEMA"):logic.index("} as const;")]
    assert "number: {}" in schema, "the page no longer reads ?number= from its link"
    src = read("app/(app)/pull-requests/page.tsx")
    assert "toPrNumber(values.number as string)" in src
    assert "number: number ?? undefined" in src, "the list is asked by search text alone again"
    # The narrowing shows as a filter of its own, with a chip that removes it.
    assert 'id: "number"' in src and 'onChange: pick("number")' in src
    assert "|| number)" in src, "Clear filters does not count the linked number"


def test_the_same_link_followed_again_narrows_the_list_again():
    # Nothing but the URL holds the filters or the open row: following the
    # link replaces them all, after a filter change or a closed panel alike.
    src = read("app/(app)/pull-requests/page.tsx")
    assert "useState(linked" not in src and "listLinkStep" not in src
    pick = src[src.index("const pick ="):src.index("};", src.index("const pick ="))]
    assert "set({ [key]: v })" in pick, "a filter change no longer goes into the URL"
    assert "onClose={() => setOpenId(null)}" in src, "closing the panel no longer leaves the URL"


def test_the_claude_tabs_have_panels():
    # The Sessions redesign (#33) dropped the Sessions / Check a 1C file tabs:
    # the 1C check is its own page, /claude/check. What stays true: a tab on
    # /claude names a panel that exists, inside its Tabs.
    src = read("app/(app)/claude/page.tsx")
    triggers = re.findall(r'<TabsTrigger value="([^"]+)"', src)
    for value in triggers:
        assert f'<TabsContent value="{value}"' in src, value
    if triggers:
        tabs = src[src.index("<Tabs "):src.rindex("</Tabs>")]
        assert all(f'<TabsContent value="{v}"' in tabs for v in triggers)
    assert (WEB / "app" / "(app)" / "claude" / "check" / "page.tsx").exists()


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
