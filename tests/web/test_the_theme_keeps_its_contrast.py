"""The theme's colours stay readable, and its typefaces stay inside the instance.

The colours in `web/app/globals.css` are the design tokens, written as OKLCH
with the token's hex in a comment. Two things can go wrong without anybody
seeing it in a diff:

* A VALUE IS NUDGED. A grey that is a little lighter, a ground that is a
  little darker, and the meta text of every page is under 4.5:1 in one of the
  two themes. `scripts/web_contrast.py` measures the pairs a person reads and
  fails under the WCAG floors: 4.5:1 for text, 3:1 for the edge of a control
  and for the focus ring.
* A COMMENT STOPS BEING TRUE. The hex after a value is how the file is compared
  with the tokens, and the ratios in the header are quoted from this check. A
  hex that no longer matches its OKLCH is a wrong number in the place people
  read.

The script is the measurement; this file is where it runs in CI (the python
job needs no `node_modules` for it) and where the script itself is attacked: a
check that cannot fail proves nothing, so each kind of breakage is put into a
copy of the stylesheet and the check must go red.

The same reasoning holds the fonts: they are files in `web/app/fonts`, loaded
with `next/font/local`, so that an instance built in a closed network needs no
request to Google. One import of `next/font/google` undoes that silently, on
whichever machine happens to have a network.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import web_contrast as wc

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
CSS_PATH = WEB / "app" / "globals.css"
LAYOUT = WEB / "app" / "layout.tsx"
MANIFEST = WEB / "app" / "manifest.ts"
FONTS = WEB / "app" / "fonts"
SCRIPT = ROOT / "scripts" / "web_contrast.py"

CSS = CSS_PATH.read_text(encoding="utf-8")


def _code(path: Path) -> str:
    """The file minus its prose: a name that survives only in a comment about
    its absence must not count as the name in the code."""
    src = path.read_text(encoding="utf-8")
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", src)


def _set(css: str, block: str, name: str, value: str) -> str:
    """`css` with one declaration of one theme block replaced, comment and all."""
    start = css.index(f"\n{block} {{")
    pattern = re.compile(rf"(?m)^(\s*{re.escape(name)}\s*:)[^;]*;.*$")
    changed, count = pattern.subn(rf"\g<1> {value};", css[start:], count=1)
    assert count == 1, f"{name} is not declared in {block}"
    return css[:start] + changed


# ── the stylesheet as it is ───────────────────────────────────────────────


def test_every_documented_pair_reaches_its_floor_in_both_themes() -> None:
    rows = wc.measure(CSS)
    assert {row.theme for row in rows} == {"light", "dark"}
    assert len(rows) == 2 * len(wc.PAIRS)
    failed = [row for row in rows if not row.ok]
    assert not failed, "under the WCAG floor:\n" + wc.render(failed)


def test_every_hex_comment_is_the_colour_its_value_converts_to() -> None:
    assert wc.hex_comment_problems(CSS) == []


def test_the_pairs_cover_text_edges_and_the_focus_ring() -> None:
    floors = {(ink, ground): floor for ink, ground, floor in wc.PAIRS}
    assert floors[("muted-foreground", "card")] == 4.5
    assert floors[("primary-foreground", "primary")] == 4.5
    assert floors[("destructive-foreground", "danger-solid")] == 4.5
    assert floors[("input", "card")] == 3.0
    assert floors[("ring", "background")] == 3.0
    for state in ("success", "warning", "destructive", "info", "attention"):
        assert floors[(state, f"{state}-soft")] == 4.5


def test_the_pairs_cover_states_and_the_action_on_every_fill_a_row_is_drawn_on() -> None:
    pairs = {(ink, ground): floor for ink, ground, floor in wc.PAIRS}
    assert len(pairs) == len(wc.PAIRS), "a pair is listed twice"
    for ground in ("accent", "selected", "muted", "popover"):
        for ink in ("success", "warning", "destructive", "info", "attention",
                    "primary", "primary-soft-foreground"):
            assert pairs[(ink, ground)] == 4.5, f"{ink} on {ground} is not measured"
    assert pairs[("input", "muted")] == 3.0
    assert pairs[("ring", "selected")] == 3.0


def test_light_success_on_the_selected_row_is_text_that_can_be_read() -> None:
    rows = {(r.theme, r.ink, r.ground): r for r in wc.measure(CSS)}
    assert rows[("light", "success", "selected")].ratio >= 4.5


def test_a_muted_fill_can_be_seen_on_a_card_in_dark() -> None:
    # In dark `muted` is a raised fill, not a well (see the header of
    # globals.css): the skeleton, the hover wash and the code chip are drawn
    # with it, and at 1.04:1 on the card they were not there.
    dark = wc.declarations(CSS)["dark"]
    muted, card = (wc.resolve(f"--color-{n}", dark) for n in ("muted", "card"))
    assert wc.luminance(muted) > wc.luminance(card)
    assert wc.contrast(muted, card) >= 1.15
    # ... and the text that sits on it still reads.
    for ink in ("foreground", "supporting-foreground", "muted-foreground"):
        assert wc.contrast(wc.resolve(f"--color-{ink}", dark), muted) >= 4.5


def test_the_skeleton_is_filled_with_a_token_that_shows_on_a_card_in_both_themes() -> None:
    fill = re.search(r"bg-\[var\(--color-([\w-]+)\)\]", _code(WEB / "components" / "ui" / "skeleton.tsx"))
    assert fill, "skeleton.tsx fills with no colour token"
    for theme, tokens in wc.declarations(CSS).items():
        ratio = wc.contrast(wc.resolve(f"--color-{fill.group(1)}", tokens),
                            wc.resolve("--color-card", tokens))
        assert ratio >= 1.15, f"the skeleton is {ratio:.2f}:1 on a card in {theme}"


def test_bare_rounded_is_the_chip_radius_and_cards_do_not_read_it() -> None:
    # Tailwind 4 derives `rounded` from --radius. It is 4px (chips, code
    # boxes), so a stylesheet rule that wants the card corner names --radius-xl.
    theme = wc.declarations(CSS)["light"]
    assert theme["--radius"] == "0.25rem"
    assert theme["--radius-xl"] == "0.625rem"
    code = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    assert "var(--radius)" not in code
    assert "calc(var(--radius)" not in code


def test_the_script_passes_on_the_repository_and_prints_every_pair() -> None:
    proc = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True,
                          timeout=60, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(proc.stdout.strip().splitlines()) == 2 * len(wc.PAIRS)
    assert "FAIL" not in proc.stdout


# ── the arithmetic ────────────────────────────────────────────────────────


def test_the_arithmetic_agrees_with_known_values() -> None:
    assert wc.contrast((0, 0, 0), (255, 255, 255)) == pytest.approx(21.0)
    assert wc.contrast((255, 255, 255), (255, 255, 255)) == pytest.approx(1.0)
    # #767676 on white is the textbook "just passes AA" grey.
    assert wc.contrast((0x76, 0x76, 0x76), (255, 255, 255)) == pytest.approx(4.54, abs=0.01)
    assert wc.to_hex(wc.parse_colour("oklch(1 0 0)")) == "#ffffff"
    assert wc.to_hex(wc.parse_colour("oklch(0 0 0)")) == "#000000"
    # Reference conversions of saturated colours, not ones from this theme.
    assert wc.to_hex(wc.parse_colour("oklch(0.62796 0.25768 29.234)")) == "#ff0000"
    assert wc.to_hex(wc.parse_colour("oklch(0.45201 0.31321 264.052)")) == "#0000ff"
    assert wc.to_hex(wc.parse_colour("oklch(62.796% 0.25768 29.234)")) == "#ff0000"


def test_a_translucent_colour_is_refused_rather_than_guessed() -> None:
    with pytest.raises(ValueError):
        wc.parse_colour("oklch(0.5 0.1 160 / 0.5)")
    with pytest.raises(ValueError):
        wc.parse_colour("transparent")


# ── the check must be able to fail ────────────────────────────────────────


def test_text_that_is_too_pale_fails_in_the_theme_it_is_pale_in() -> None:
    # #8e9992 is the dark theme's meta text; on a white card it is 2.9:1.
    broken = _set(CSS, "@theme", "--color-muted-foreground", "oklch(0.6719 0.0162 158.06)")
    failed = [row for row in wc.measure(broken) if not row.ok]
    assert failed
    assert {row.theme for row in failed} == {"light"}
    assert ("muted-foreground", "card") in {(row.ink, row.ground) for row in failed}
    # The aliases follow: a queued pill reads the same variable.
    assert ("muted-foreground", "neutral-soft") in {(row.ink, row.ground) for row in failed}


def test_a_dark_override_is_measured_in_dark_only() -> None:
    broken = _set(CSS, ".dark", "--color-input", "oklch(0.317 0.0173 165.97)")
    failed = [row for row in wc.measure(broken) if not row.ok]
    assert failed
    assert {row.theme for row in failed} == {"dark"}
    assert {row.ink for row in failed} == {"input"}
    assert all(row.floor == 3.0 for row in failed)


def test_a_missing_token_is_a_failure_not_a_skip() -> None:
    rows = wc.measure(CSS, pairs=(("no-such-token", "card", 4.5),))
    assert len(rows) == 2
    assert all(not row.ok and "not defined" in row.error for row in rows)
    renamed = CSS.replace("--color-ring:", "--color-focus:")
    failed = [row for row in wc.measure(renamed) if not row.ok]
    assert {row.ink for row in failed} == {"ring"}
    assert len(failed) == 2 * sum(1 for ink, _, _ in wc.PAIRS if ink == "ring")


def test_a_value_named_only_in_a_comment_is_not_read() -> None:
    # A passing value inside a comment must not rescue the real, failing one.
    broken = _set(CSS, "@theme", "--color-muted-foreground", "oklch(0.9 0 0)")
    broken = broken.replace("@theme {", "@theme {\n  /* --color-muted-foreground: oklch(0.2 0 0); */", 1)
    assert wc.declarations(broken)["light"]["--color-muted-foreground"] == "oklch(0.9 0 0)"
    assert any(row.ink == "muted-foreground" and not row.ok for row in wc.measure(broken))


def test_a_hex_comment_that_drifted_or_went_missing_is_reported() -> None:
    drifted = CSS.replace("/* #fbfcfb */", "/* #fafafa */", 1)
    assert drifted != CSS
    problems = wc.hex_comment_problems(drifted)
    assert len(problems) == 1 and "--color-background" in problems[0] and "#fbfcfb" in problems[0]

    bare = _set(CSS, ".dark", "--color-card", "oklch(0.1851 0.0088 169.2)")
    problems = wc.hex_comment_problems(bare)
    assert len(problems) == 1 and "--color-card" in problems[0] and "no hex" in problems[0]


def test_the_script_exits_non_zero_on_a_stylesheet_that_fails(tmp_path: Path) -> None:
    broken = tmp_path / "globals.css"
    broken.write_text(_set(CSS, "@theme", "--color-foreground", "oklch(0.9 0 0)"), encoding="utf-8")
    proc = subprocess.run([sys.executable, str(SCRIPT), "--css", str(broken)],
                          capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 1
    assert "FAIL" in proc.stdout


# ── what repeats a colour outside the stylesheet ──────────────────────────


def test_the_installed_app_opens_on_the_dark_canvas() -> None:
    canvas = wc.to_hex(wc.resolve("--color-background", wc.declarations(CSS)["dark"]))
    manifest = _code(MANIFEST)
    for key in ("background_color", "theme_color"):
        match = re.search(rf'{key}:\s*"(#[0-9a-fA-F]{{6}})"', manifest)
        assert match, f"{key} is not a hex literal in manifest.ts"
        assert match.group(1).lower() == canvas, f"{key} is not the dark canvas {canvas}"


# ── the typefaces are files of this repository ────────────────────────────


def test_no_font_is_fetched_from_google_at_build_time() -> None:
    offenders = [
        str(path.relative_to(ROOT))
        for folder in ("app", "components", "lib", "ee")
        for pattern in ("*.ts", "*.tsx")
        for path in (WEB / folder).rglob(pattern)
        if "node_modules" not in path.parts and "next/font/google" in _code(path)
    ]
    assert not offenders, f"next/font/google downloads at build time: {offenders}"
    assert 'from "next/font/local"' in _code(LAYOUT)


def test_every_font_the_layout_names_is_in_the_repository_with_its_licence() -> None:
    named = re.findall(r'"\./fonts/([\w.-]+\.woff2)"', _code(LAYOUT))
    assert len(named) == 4, named
    for name in named:
        assert (FONTS / name).is_file(), f"app/fonts/{name} is named in layout.tsx and missing"
    shipped = sorted(p.name for p in FONTS.glob("*.woff2"))
    assert shipped == sorted(named), "a font file nobody loads, or one loaded and not shipped"
    for family in {name.split("-")[0] for name in named}:
        licence = FONTS / f"{family}-OFL.txt"
        assert licence.is_file(), f"{family} is shipped without its licence text"
        assert "SIL OPEN FONT LICENSE Version 1.1" in licence.read_text(encoding="utf-8")


def test_the_theme_reads_the_two_families_the_layout_provides() -> None:
    layout = _code(LAYOUT)
    theme = wc.declarations(CSS)["light"]
    for token in ("--font-sans", "--font-mono"):
        match = re.fullmatch(r"var\((--font-[\w-]+)\)", theme[token])
        assert match, f"{token} is {theme[token]!r}, not a variable from next/font"
        assert f'variable: "{match.group(1)}"' in layout, f"{match.group(1)} is set by no font"


def test_provenance_states_the_sha256_of_every_shipped_font() -> None:
    provenance = (ROOT / "PROVENANCE.md").read_text(encoding="utf-8")
    for path in sorted(FONTS.glob("*.woff2")):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest in provenance, f"PROVENANCE.md does not state the sha256 of {path.name}"
    assert "github.com/Omnibus-Type/Archivo" in provenance
    assert "googlefonts/Archivo" not in provenance
