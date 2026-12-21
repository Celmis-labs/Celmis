"""Every colour and every type size in the interface comes from globals.css.

`web/app/globals.css` names the roles (primary, destructive, warning, the
`sev-*` and `status-*` scales) and says "use these, never raw Tailwind
palette classes". Nothing held anyone to it: release 3.2.9 carried 200 raw
palette classes in 41 files and 252 arbitrary font sizes, 119 of them at 9
or 10 pixels. A "running" job was amber on one page and blue on the next, a
dark theme got light-mode red, and changing a token restyled most of the
product and left the rest behind.

This reads the source and fails on:

  * a raw palette class (`text-red-600`, `dark:bg-amber-500/10`);
  * `text-white` / `bg-black` and their kin, outside four named places that
    have no token to use;
  * an arbitrary absolute font size (`text-[10px]`): the scale's floor is
    `text-2xs`, 11px;
  * a raw `shadow-md` where `shadow-[var(--shadow-md)]` exists, which is the
    one that follows the theme;
  * `--color-brand*`, the second name for `--color-primary*`;
  * a colour token with a literal fallback (`var(--color-x,#4f46e5)`).

COMMENTS ARE NOT SOURCE. `// was text-red-600` is how a file explains what it
used to do, and a guard that greps words fails on the explanation and, worse,
is satisfied by one. The source is scanned character by character with
strings tracked, so a comment marker inside a string is text and a class name
inside a comment is nothing. The scanner is tested below on its own.

It needs no Node and carries no skipif: the python job has no
`web/node_modules`, and a guard that skips there guards nothing.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"

SCANNED = ("app", "components", "ee")
SUFFIXES = (".ts", ".tsx")

PALETTE = (
    "slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|"
    "teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose"
)
#: Utilities that take a colour. `border-t-red-500` and `ring-offset-…` are
#: covered by the optional side / `offset` part.
COLOUR_UTILITY = (
    r"(?:text|bg|border(?:-[trblxyse])?|ring(?:-offset)?|outline|divide|"
    r"decoration|fill|stroke|from|via|to|shadow|accent|caret|placeholder)"
)
_START = r"(?<![\w\[\]-])(?:[\w\[\]&>~+*=.-]+:)*"  # start of a class, with variants
_END = r"(?![\w-])"

RULES: dict[str, re.Pattern[str]] = {
    "raw palette class": re.compile(
        rf"{_START}{COLOUR_UTILITY}-(?:{PALETTE})-(?:50|[1-9]00|950)(?:/\d+)?{_END}"
    ),
    "white/black instead of a token": re.compile(
        rf"{_START}{COLOUR_UTILITY}-(?:white|black)(?:/\d+)?{_END}"
    ),
    # `em` and `%` are left alone: inline code set at 0.85em of the sentence
    # around it is a ratio, not a size somebody picked.
    "arbitrary font size": re.compile(
        rf"{_START}text-\[(?:length:)?\s*\d*\.?\d+(?:px|rem|pt)\s*\]"
    ),
    "raw shadow where a token shadow exists": re.compile(
        rf"{_START}shadow-(?:xs|sm|md|lg){_END}"
    ),
    "--color-brand is --color-primary": re.compile(r"--color-brand(?![\w])(?:-[a-z]+)*"),
    "token with a literal fallback": re.compile(
        r"var\(\s*--(?:color|shadow)-[a-z-]+\s*,\s*(?!var\()[^)]*\)?"
    ),
}

#: White and black that have no token to move to: a scrim over the page, the
#: thumb of a switch, a hairline ring on the floating launcher. Named one by
#: one, so a fifth is a decision and not a habit.
NO_TOKEN_EXISTS = {
    ("app/(app)/automation/page.tsx", "bg-black/60"),
    ("components/app-shell.tsx", "bg-black/60"),
    ("components/app-shell-v2.tsx", "bg-black/60"),
    ("components/agent-widget.tsx", "ring-black/5"),
    ("components/ui/switch.tsx", "bg-white"),
}

#: Files other work has open while this guard lands. They were left untouched
#: so that work does not have to be rebased over a rename; the count is what
#: they carry today and may only fall. Delete an entry when it reaches zero.
NOT_YET: dict[str, int] = {
    "app/(app)/claude/": 20,
    "components/section-tabs.tsx": 1,
}


def strip_comments(src: str) -> str:
    """`src` with `//` and `/* */` comments blanked, strings left as they are.

    A string is `'…'`, `"…"` (both end at a newline at the latest, so an
    apostrophe in JSX text costs one line and not the file) or a template
    literal, whose `${…}` is code again. Two things that look like comment
    markers in JSX text are not: the `//` of `https://` and the `/*` of a
    glob such as `src/**/*.py`.
    """
    out: list[str] = []
    stack: list[str] = []  # "`" for a template literal, "{" for a `${` inside one
    quote = ""
    i, n = 0, len(src)
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if quote:
            out.append(ch)
            if ch == "\\" and nxt:
                out.append(nxt)
                i += 2
                continue
            if ch == quote or ch == "\n":
                quote = ""
            i += 1
            continue
        if stack and stack[-1] == "`":
            out.append(ch)
            if ch == "\\" and nxt:
                out.append(nxt)
                i += 2
                continue
            if ch == "`":
                stack.pop()
            elif ch == "$" and nxt == "{":
                out.append(nxt)
                stack.append("{")
                i += 2
                continue
            i += 1
            continue
        prev = src[i - 1] if i else ""
        if ch == "/" and nxt == "/" and prev != ":":
            end = src.find("\n", i)
            i = n if end == -1 else end
            continue
        if ch == "/" and nxt == "*" and prev != "*":
            end = src.find("*/", i + 2)
            end = n if end == -1 else end + 2
            out.append("".join("\n" if c == "\n" else " " for c in src[i:end]))
            i = end
            continue
        if ch in "'\"":
            quote = ch
        elif ch == "`":
            stack.append("`")
        elif stack and ch == "{":
            stack.append("{")
        elif stack and ch == "}" and stack[-1] == "{":
            stack.pop()
        out.append(ch)
        i += 1
    return "".join(out)


def findings_in(source: str) -> list[tuple[int, str, str]]:
    """(line, rule, text) for everything the rules reject in one file's source."""
    code = strip_comments(source)
    found = []
    for rule, pattern in RULES.items():
        for m in pattern.finditer(code):
            found.append((code.count("\n", 0, m.start()) + 1, rule, m.group(0)))
    return sorted(found)


def findings(web: Path = WEB) -> list[tuple[str, int, str, str]]:
    """(file, line, rule, text) over `web/app`, `web/components`, `web/ee`."""
    found = []
    for top in SCANNED:
        for path in sorted((web / top).rglob("*")):
            if path.suffix not in SUFFIXES or not path.is_file():
                continue
            rel = path.relative_to(web).as_posix()
            for line, rule, text in findings_in(path.read_text(encoding="utf-8")):
                if (rel, text.rsplit(":", 1)[-1]) in NO_TOKEN_EXISTS:
                    continue
                found.append((rel, line, rule, text))
    return found


def _not_yet(rel: str) -> str | None:
    return next((key for key in NOT_YET if rel.startswith(key)), None)


def test_no_page_paints_with_a_raw_palette_class_or_an_arbitrary_size():
    offenders = [f for f in findings() if _not_yet(f[0]) is None]
    assert not offenders, (
        f"{len(offenders)} place(s) bypass the tokens in web/app/globals.css "
        "(roles and sizes are described in its header):\n  "
        + "\n  ".join(f"{rel}:{line}  {text}  ({rule})" for rel, line, rule, text in offenders)
    )


def test_the_files_left_for_later_do_not_get_worse():
    carried = Counter(key for f in findings() if (key := _not_yet(f[0])))
    for key, allowed in NOT_YET.items():
        assert carried[key] <= allowed, (
            f"{key} now carries {carried[key]} raw classes or sizes; it was "
            f"left at {allowed} and may only go down"
        )


def test_every_exception_still_names_something_real():
    """An allowance that matches nothing is a hole waiting for its file."""
    for rel, text in NO_TOKEN_EXISTS:
        code = strip_comments((WEB / rel).read_text(encoding="utf-8"))
        assert text in code, f"{rel} no longer has {text}; drop it from NO_TOKEN_EXISTS"
    for key in NOT_YET:
        assert (WEB / key).exists(), f"{key} is gone; drop it from NOT_YET"


# ── the scanner itself ──────────────────────────────────────────────────────


def _texts(source: str) -> list[str]:
    return [text for _line, _rule, text in findings_in(source)]


def test_a_class_named_only_in_a_comment_is_not_a_finding():
    source = """
      // this used to be text-red-600 and text-[10px]
      /* and before that bg-amber-500/10,
         with shadow-md and var(--color-brand) */
      const a = <p className="text-[var(--color-destructive)]">{/* text-white */}</p>;
    """
    assert _texts(source) == []


def test_a_class_in_a_string_is_a_finding_whatever_surrounds_it():
    source = (
        'const tone = ok ? "text-emerald-600" : "dark:text-red-400"; // text-blue-600\n'
        "const cls = `rounded ${on ? 'hover:bg-amber-500/10' : \"sm:text-[9px]\"} border`;\n"
        '<a href="https://example.com/x" className="text-white shadow-lg">x</a>\n'
        "<code>src/**/*.py</code> <b className=\"border-t-zinc-900\">y</b>\n"
        "<p>it's here</p>\n"
        '<i className="ring-[var(--color-brand,#4f46e5)]" />\n'
    )
    assert sorted(_texts(source)) == sorted([
        "text-emerald-600",
        "dark:text-red-400",
        "hover:bg-amber-500/10",
        "sm:text-[9px]",
        "text-white",
        "shadow-lg",
        "border-t-zinc-900",
        "--color-brand",
        "var(--color-brand,#4f46e5)",
    ])


def test_what_the_tokens_look_like_is_not_a_finding():
    source = """
      <div className="text-2xs text-dense text-xs text-[0.85em] text-[var(--color-warning)]
        border-[var(--color-destructive)]/40 bg-[var(--color-status-running-soft)]
        shadow-[var(--shadow-md)] transition-shadow hover:shadow-[var(--shadow-lg)]
        bg-[var(--color-popover,var(--color-background))] text-primary bg-popover" />
      const mode = "shadow"; const amber = palette["amber-500"];
    """
    assert _texts(source) == []
