"""Measure the contrast of the web theme and decide whether the build may pass.

WHAT IT READS. `web/app/globals.css`, nothing else: the `@theme` block is the
light theme, the `.dark` block is laid over it. Aliases (`var(--color-x)`) are
followed inside the theme being measured, the way the browser follows them on
`<html class="dark">`.

WHAT IT CHECKS, for both themes:

  * every pair in `PAIRS` (a colour somebody reads, on a ground it is drawn on)
    reaches its WCAG 2.x floor: 4.5:1 for text (1.4.3), 3:1 for the edge of a
    control and for the focus ring (1.4.11);
  * every colour written as OKLCH carries the hex it converts to in a trailing
    comment, and the two agree. The comment is how a person compares the file
    with the design tokens, so a comment that drifted from its value is a
    wrong number in the one place people look.

A token named in `PAIRS` that the stylesheet does not define is a failure, not
a skip: a renamed variable must not turn its check off.

WHY THE RATIO IS TAKEN FROM 8-BIT sRGB. That is what the screen gets. The
OKLCH value is converted, clamped to the sRGB gamut and rounded to a byte
first, so the number printed here is the number a colour picker would give.

    python scripts/web_contrast.py            # table for both themes
    python scripts/web_contrast.py --markdown # the same, as a markdown table
"""

from __future__ import annotations

import argparse
import math
import pathlib
import re
import sys
from dataclasses import dataclass

CSS = pathlib.Path(__file__).resolve().parents[1] / "web" / "app" / "globals.css"

TEXT = 4.5
EDGE = 3.0

THEMES = ("light", "dark")

_TEXT_GROUNDS = ("background", "card", "popover", "muted", "accent", "selected", "secondary")
#: Grounds a row or chip is drawn on besides the card and the page.
_FILLS = ("accent", "selected", "muted", "popover")
_STATES = ("success", "warning", "destructive", "info", "attention")

#: (what is drawn, what it is drawn on, the floor). Names are `--color-*`
#: without the prefix.
PAIRS: tuple[tuple[str, str, float], ...] = (
    # The three ranks of text on every ground a page puts text on.
    *(("foreground", ground, TEXT) for ground in _TEXT_GROUNDS),
    *(("supporting-foreground", ground, TEXT) for ground in _TEXT_GROUNDS),
    *(("muted-foreground", ground, TEXT) for ground in _TEXT_GROUNDS),
    *(("subtle-foreground", ground, TEXT) for ground in _TEXT_GROUNDS),
    ("muted-foreground", "neutral-soft", TEXT),
    # The action colour: as a fill under its label, as link text, as a tint.
    ("primary-foreground", "primary", TEXT),
    ("primary-foreground", "primary-hover", TEXT),
    ("primary-soft-foreground", "primary-soft", TEXT),
    # Links, state labels and the soft action text also sit on the hover
    # wash, the selected row, the muted fill and the popover, not only on
    # the card and the page: a row that is hovered or chosen is where a
    # status pill is read.
    ("primary", "background", TEXT),
    ("primary", "card", TEXT),
    *((ink, ground, TEXT)
      for ink in ("primary", "primary-soft-foreground")
      for ground in _FILLS),
    # States: as text on a card, on the page, on those fills and on their
    # own tint.
    *((state, ground, TEXT) for state in _STATES for ground in ("card", "background", *_FILLS)),
    *((state, f"{state}-soft", TEXT) for state in _STATES),
    ("destructive-foreground", "danger-solid", TEXT),
    ("destructive-foreground", "danger-solid-hover", TEXT),
    # Edges that identify a control, and the focus ring.
    ("input", "card", EDGE),
    ("input", "background", EDGE),
    ("input", "popover", EDGE),
    ("input", "muted", EDGE),
    ("ring", "background", EDGE),
    ("ring", "card", EDGE),
    ("ring", "popover", EDGE),
    ("ring", "muted", EDGE),
    ("ring", "selected", EDGE),
)

_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_DECLARATION = re.compile(r"(--[\w-]+)\s*:\s*([^;{}]+);")
_OKLCH = re.compile(r"oklch\(\s*([\d.]+%?)\s+([\d.]+)\s+([\d.]+)\s*\)")
_VAR = re.compile(r"var\(\s*(--[\w-]+)\s*\)")
#: A colour declaration with a trailing comment, read from the raw text: the
#: comment is the thing under test here, so it is not stripped first.
_ANNOTATED = re.compile(
    r"^[ \t]*(--color-[\w-]+)\s*:\s*(oklch\([^)]*\))\s*;[ \t]*(?:/\*(.*?)\*/)?[ \t]*$", re.M
)
_HEX = re.compile(r"#[0-9a-fA-F]{6}\b")


def _block(css: str, opener: str) -> str:
    """The body of the first top-level block that starts with `opener`, in
    stylesheet text that has had its comments removed."""
    match = re.search(rf"(?m)^{re.escape(opener)}\s*\{{", css)
    if match is None:
        raise ValueError(f"no `{opener} {{` block in the stylesheet")
    depth, start = 1, match.end()
    for index in range(start, len(css)):
        if css[index] == "{":
            depth += 1
        elif css[index] == "}":
            depth -= 1
            if depth == 0:
                return css[start:index]
    raise ValueError(f"the `{opener}` block is never closed")


def _mask_comments(css: str) -> str:
    """Comments replaced by spaces of the same length, so offsets into the
    result are offsets into the original."""
    return _COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), css)


def declarations(css: str) -> dict[str, dict[str, str]]:
    """`{"light": {...}, "dark": {...}}`: every custom property of each theme,
    unresolved. Dark starts from light, as the cascade does."""
    code = _mask_comments(css)
    light = dict(_DECLARATION.findall(_block(code, "@theme")))
    dark = {**light, **dict(_DECLARATION.findall(_block(code, ".dark")))}
    return {"light": {k: v.strip() for k, v in light.items()},
            "dark": {k: v.strip() for k, v in dark.items()}}


def oklch_to_rgb(lightness: float, chroma: float, hue: float) -> tuple[int, int, int]:
    """OKLCH to 8-bit sRGB (Björn Ottosson's OKLab matrices), clamped."""
    a = chroma * math.cos(math.radians(hue))
    b = chroma * math.sin(math.radians(hue))
    l_ = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    linear = (
        4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
        -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
        -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_,
    )

    def encode(channel: float) -> int:
        channel = min(1.0, max(0.0, channel))
        srgb = 12.92 * channel if channel <= 0.0031308 else 1.055 * channel ** (1 / 2.4) - 0.055
        return round(255 * min(1.0, max(0.0, srgb)))

    r, g, b_ = (encode(c) for c in linear)
    return r, g, b_


def to_hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def parse_colour(value: str) -> tuple[int, int, int]:
    """An `oklch(L C H)` or `#rrggbb` literal as 8-bit sRGB. Anything else (a
    translucent colour, a keyword) is refused: its contrast depends on what is
    under it, and a guess would be a number nobody measured."""
    value = value.strip()
    match = _OKLCH.fullmatch(value)
    if match:
        raw = match.group(1)
        lightness = float(raw[:-1]) / 100 if raw.endswith("%") else float(raw)
        return oklch_to_rgb(lightness, float(match.group(2)), float(match.group(3)))
    if _HEX.fullmatch(value):
        return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)
    raise ValueError(f"not an opaque oklch() or hex colour: {value!r}")


def resolve(name: str, theme: dict[str, str]) -> tuple[int, int, int]:
    """The colour a `--color-*` property ends up as in one theme."""
    seen: list[str] = []
    prop = name
    while True:
        if prop in seen:
            raise ValueError(f"{name} refers to itself through {' -> '.join(seen)}")
        seen.append(prop)
        if prop not in theme:
            raise KeyError(f"{prop} is not defined (reached from {name})")
        alias = _VAR.fullmatch(theme[prop])
        if alias is None:
            return parse_colour(theme[prop])
        prop = alias.group(1)


def luminance(rgb: tuple[int, int, int]) -> float:
    def linear(byte: int) -> float:
        c = byte / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(one: tuple[int, int, int], other: tuple[int, int, int]) -> float:
    hi, lo = sorted((luminance(one), luminance(other)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@dataclass(frozen=True)
class Row:
    theme: str
    ink: str
    ground: str
    floor: float
    ink_hex: str = ""
    ground_hex: str = ""
    ratio: float = 0.0
    error: str = ""

    @property
    def ok(self) -> bool:
        # Compared as printed: a pair shown as "4.50" must not fail as 4.4996.
        return not self.error and round(self.ratio, 2) >= self.floor

    @property
    def kind(self) -> str:
        return "text" if self.floor == TEXT else "edge"


def measure(css: str, pairs: tuple[tuple[str, str, float], ...] = PAIRS) -> list[Row]:
    themes = declarations(css)
    rows: list[Row] = []
    for theme in THEMES:
        for ink, ground, floor in pairs:
            try:
                ink_rgb = resolve(f"--color-{ink}", themes[theme])
                ground_rgb = resolve(f"--color-{ground}", themes[theme])
            except (KeyError, ValueError) as exc:
                rows.append(Row(theme, ink, ground, floor, error=str(exc)))
                continue
            rows.append(Row(theme, ink, ground, floor, to_hex(ink_rgb), to_hex(ground_rgb),
                            contrast(ink_rgb, ground_rgb)))
    return rows


def hex_comment_problems(css: str) -> list[str]:
    """Colours whose trailing comment is missing a hex, or names a different
    one from what the OKLCH value converts to. Only the two theme blocks are
    read."""
    code = _mask_comments(css)
    problems: list[str] = []
    for opener in ("@theme", ".dark"):
        body = _block(code, opener)
        start = code.index(body)
        raw = css[start:start + len(body)]
        for match in _ANNOTATED.finditer(raw):
            name, value, comment = match.group(1), match.group(2), match.group(3) or ""
            try:
                actual = to_hex(parse_colour(value))
            except ValueError as exc:
                problems.append(f"{opener} {name}: {exc}")
                continue
            stated = _HEX.search(comment)
            if stated is None:
                problems.append(f"{opener} {name}: {value} has no hex in its comment "
                                f"(it converts to {actual})")
            elif stated.group().lower() != actual:
                problems.append(f"{opener} {name}: the comment says {stated.group()}, "
                                f"{value} converts to {actual}")
    return problems


def render(rows: list[Row], markdown: bool = False) -> str:
    lines: list[str] = []
    if markdown:
        lines += ["| Theme | Text or edge | On | Colours | Ratio | Floor | |",
                  "|---|---|---|---|---|---|---|"]
    for row in rows:
        verdict = "ok" if row.ok else "FAIL"
        if row.error:
            detail, ratio = row.error, "n/a"
        else:
            detail, ratio = f"{row.ink_hex} on {row.ground_hex}", f"{row.ratio:.2f}:1"
        if markdown:
            lines.append(f"| {row.theme} | `{row.ink}` | `{row.ground}` | {detail} | {ratio} "
                         f"| {row.floor:g}:1 ({row.kind}) | {verdict} |")
        else:
            lines.append(f"{row.theme:<5} {row.ink:<24} on {row.ground:<19} {detail:<22} "
                         f"{ratio:>8}  >= {row.floor:g} {row.kind:<4} {verdict}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--css", type=pathlib.Path, default=CSS, help="stylesheet to measure")
    parser.add_argument("--markdown", action="store_true", help="print a markdown table")
    args = parser.parse_args()

    css = args.css.read_text(encoding="utf-8")
    rows = measure(css)
    print(render(rows, markdown=args.markdown))
    failed = [row for row in rows if not row.ok]
    drifted = hex_comment_problems(css)
    for problem in drifted:
        print(f"hex comment: {problem}", file=sys.stderr)
    print(f"\n{len(rows)} pairs in {len(THEMES)} themes, {len(failed)} under their floor, "
          f"{len(drifted)} hex comments wrong.", file=sys.stderr)
    return 1 if failed or drifted else 0


if __name__ == "__main__":
    raise SystemExit(main())
