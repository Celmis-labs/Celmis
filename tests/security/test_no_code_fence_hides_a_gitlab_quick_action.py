"""No code fence lets model text run a GitLab quick action as the bot.

`defuse_prose` escaped a `/approve` line in prose and left code as it was. But
GitLab's quick-action extractor skips only a block opened by ``` at column 0
and closed by a line that is exactly ``` (`^```.+?\\n```$`). A `/approve`
inside a ~~~ fence, an indented fence, a fence that is never closed or a
````-fence was left at column 0 and ran with the connection's rights. The
suggested code of a finding was posted raw, inside a fence `_fence_for` makes
longer than any backtick run in it, so code holding ``` and a `/merge` line
sat in a ```` block GitLab does not skip.

Now a `/word` line is escaped everywhere except inside a block every GitLab
skips, and a committable GitLab suggestion that would carry one is shown as a
plain block instead, escaped like the rest.
"""

from __future__ import annotations

import re

import pytest

from src.review.commands.chat import clean_answer, defuse_prose, defuse_quick_actions
from src.review.models import Finding, FindingSeverity
from src.review.providers.base import (
    SUGGESTION_GITHUB,
    SUGGESTION_GITLAB,
    _format_finding_body,
)

_GITLAB_SKIPS = re.compile(r"^```.+?\n```$", re.MULTILINE | re.DOTALL)


def _live(text: str) -> list[str]:
    """The `/word` lines GitLab would run: those outside the blocks it skips."""
    outside = _GITLAB_SKIPS.sub("", text)
    return re.findall(r"^[ \t]*/[A-Za-z_][\w\-]*", outside, re.MULTILINE)


@pytest.mark.parametrize(
    "text",
    [
        "~~~\n/approve\n~~~",
        "   ```\n/approve\n   ```",
        " ```\n/approve\n```",
        "```\nx\n/approve\n/merge",
        "````\n/approve\n````",
        "````\n```\n/approve\n````",
        "```\n/approve\n``` ",
        "```\n/approve\n~~~",
        "~~~\n```\n~~~\n/approve\n```",
        "\t```\n/approve\n\t```",
    ],
    ids=[
        "tilde",
        "indented",
        "indented-open",
        "unclosed",
        "four-backticks",
        "four-backticks-holding-three",
        "close-with-space",
        "close-with-tilde",
        "tilde-around-backticks",
        "tab-indented",
    ],
)
def test_a_slash_line_in_a_fence_gitlab_does_not_skip_is_escaped(text):
    out = defuse_prose(text)
    assert _live(out) == [], out
    assert "`/approve`" in out


@pytest.mark.parametrize(
    "text",
    [
        "```\n/usr/bin/env python\n```",
        "```sh\n/approve\n```",
        "Run:\n```\n/approve\n```\nthen /merge",
    ],
)
def test_a_slash_line_in_a_closed_column_0_backtick_block_is_left_as_it_is(text):
    out = defuse_prose(text)
    assert _live(out) == [], out
    block = text[text.index("```") : text.rindex("```") + 3]
    assert block in out


def test_a_carriage_return_cannot_bring_a_slash_line_back_to_column_0():
    out = defuse_quick_actions("~~~\r\n/approve\r\n~~~")
    assert "\r" not in out and _live(out) == []


def test_escaping_twice_changes_nothing():
    once = defuse_prose("~~~\n/approve\n~~~\n```\n/merge\n```\n/close")
    assert defuse_prose(once) == once


def test_a_chat_answer_cut_inside_a_block_carries_no_live_line():
    # The indented ``` is no fence, but the cut counts it when it decides
    # whether to close the block it cut: it does not, and `/approve` would
    # be left after an open fence.
    text = "Note:\n    ```\n\n```\n/approve\n```\n" + "more words " * 20
    out = clean_answer(text, limit=29)
    assert _live(out) == [], out
    assert "`/approve`" in out


# ─── Suggestions and hints, which are the model's too ─────────────────


def _finding(code: str | None, hint: str | None = None) -> Finding:
    return Finding(
        file_path="a.py",
        line=1,
        severity=FindingSeverity.WARNING,
        title="t",
        body="b",
        suggested_code=code,
        suggestion=hint,
    )


def test_a_gitlab_suggestion_in_a_longer_fence_with_a_slash_line_is_not_posted_live():
    f = _finding("x = 1\n```\n/merge")  # _fence_for makes this a ```` block
    body = _format_finding_body(f, committable=SUGGESTION_GITLAB)
    assert _live(body) == [], body
    assert "suggestion:-0+" not in body, "it is no longer offered as a commit"
    assert "`/merge`" in body


def test_a_gitlab_suggestion_in_a_three_backtick_fence_stays_committable():
    f = _finding("x = 1\n/approve")
    body = _format_finding_body(f, committable=SUGGESTION_GITLAB)
    assert "```suggestion:-0+0\nx = 1\n/approve\n```" in body
    assert _live(body) == [], body


def test_a_gitlab_suggestion_with_backticks_and_no_slash_line_stays_committable():
    f = _finding("x = ```1```", hint="do\n```\n/merge")
    body = _format_finding_body(f, committable=SUGGESTION_GITLAB)
    assert "````suggestion:-0+0\nx = ```1```\n````" in body
    assert _live(body) == [], body


@pytest.mark.parametrize("committable", [None, SUGGESTION_GITLAB])
def test_a_hint_in_a_longer_fence_carries_no_live_line(committable):
    f = _finding(None, hint="use\n```\n/approve")
    body = _format_finding_body(f, committable=committable)
    assert _live(body) == [], body


def test_a_plain_block_of_suggested_code_carries_no_live_line():
    f = _finding("~~~\n/approve")
    body = _format_finding_body(f)
    assert _live(body) == [], body


def test_a_github_suggestion_is_posted_byte_for_byte():
    code = "x = 1\n```\n/usr/bin/env"
    body = _format_finding_body(_finding(code), committable=SUGGESTION_GITHUB)
    assert f"````suggestion\n{code}\n````" in body


# ─── Where the line-by-line reading of fences and CommonMark part ─────


def _paragraph_lines(text: str) -> list[str]:
    """The `/word` lines a GitLab that reads the note as Markdown would run:
    those in a top-level paragraph. A CommonMark parser decides, not another
    regex; it comes in through rich, so the skip only bites without it."""
    MarkdownIt = pytest.importorskip("markdown_it").MarkdownIt  # noqa: N806

    lines = text.split("\n")
    out: list[str] = []
    for tok in MarkdownIt("commonmark").parse(text):
        if tok.type == "paragraph_open" and tok.level == 0 and tok.map:
            out += [ln for ln in lines[tok.map[0]:tok.map[1]]
                    if re.match(r"/[A-Za-z_]", ln)]
    return out


@pytest.mark.parametrize(
    "text",
    [
        # The list item ends at " ```", fence and all; CommonMark opens a
        # fence there, closes it at the next ``` and reads /approve as a
        # paragraph, while the line reading had paired the two ``` around it.
        "- a\n  ```\n ```\n```\n/approve\n```",
        "- a\n   ```\n ```\n  - b\n```\n/approve\n```  ",
        # An HTML block takes the ``` line in, a blank line ends it.
        "<div>\n```\n\n/approve\n```",
        # GitLab-only blocks the line reading does not see.
        ">>>\n```\n>>>\n```\n```\n/approve\n```",
        "---\n```\n---\n```\n```\n/approve\n```",
    ],
    ids=["list-fence", "nested-list-fence", "html-block", "multiline-quote", "front-matter"],
)
def test_a_block_only_the_line_reading_sees_hides_no_slash_line(text):
    out = defuse_quick_actions(text)
    assert _paragraph_lines(out) == [], out
    assert "`/approve`" in out


def test_a_chat_answer_with_a_fence_in_a_list_carries_no_live_line():
    out = clean_answer("Steps:\n\n- a\n  ```\n ```\n```\n/approve\n```")
    assert _paragraph_lines(out) == [] and _live(out) == [], out


def test_a_finding_body_with_a_fence_in_a_list_carries_no_live_line():
    f = _finding(None)
    f.body = "- a\n  ```\n ```\n```\n/approve\n```"
    for committable in (None, SUGGESTION_GITLAB):
        body = _format_finding_body(f, committable=committable)
        assert _paragraph_lines(body) == [], body


def test_a_closed_block_at_column_0_after_plain_prose_is_still_exempt():
    text = "Run this, as root:\n\n```sh\n/usr/bin/env python\n```"
    assert defuse_quick_actions(text) == text


# ─── The summary and the description, which are posted as us too ──────


def test_an_overview_that_starts_with_a_slash_word_is_escaped():
    from src.review.pr_summary import sanitize_prose

    assert sanitize_prose("/approve this change", 600) == "`/approve` this change"
    assert sanitize_prose("Adds /approve support", 600) == "Adds /approve support"


def test_a_complement_cut_inside_a_block_carries_no_live_line():
    from types import SimpleNamespace

    from src.review.pr_summary import COMPLEMENT_MAX_CHARS, complement_description

    raw = "intro\n\n```\n/approve\n" + "x" * COMPLEMENT_MAX_CHARS + "\n```\n"
    client = SimpleNamespace(generate=lambda **kw: SimpleNamespace(
        text=raw, input_tokens=1, output_tokens=1, cost_usd=None))
    pr = SimpleNamespace(number=1, repo_slug="acme/api")
    out = complement_description(pr, "author", "insights", llm_client=client)
    assert out.text and _live(out.text) == [], out.text[:80]


def test_a_merged_description_cannot_unpair_the_authors_block():
    from src.review.pr_actions import _complemented

    merged = defuse_prose("Merged summary.\n\n```")   # a fence it left open
    out = _complemented("Author text\n\n```\n/approve\n```", "insights",
                        lambda author, insights: merged)
    assert _live(out) == [] and _paragraph_lines(out) == [], out
