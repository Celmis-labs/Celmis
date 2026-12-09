"""An answer with hits ends with ONE `next:` line naming the call that follows.

A search answer that stops at `path:lines  signature` invites an agent to stop there: the body of
the symbol is one `read_symbol` away and nothing said so (a real agent called `search_code`,
got the path, the lines and the signature of a procedure and never read it). So:

* `find` names `read_symbol` (the body) and `refs` (the callers) for its top hit;
* `outline` of a file names them for a symbol of the file, of a directory it names the outline
  of the first file;
* `read_symbol` names `refs`;
* a caller who may read no code of the hit file is sent to `refs` alone;
* an answer without hits has no hint; a hint is inside the budget, before the cursor line, and
  survives a cut;
* the dict answers (`search_symbols`, `search_code`) carry the same calls in a `next` field.
"""

from __future__ import annotations

import re

import pytest

from src.mcp_server.dev_contract import HIT_RE, MORE_RE
from src.mcp_server.dev_profile import emit, hints, tools_find, tools_read
from tests.mcp_server.dev.conftest import BILLING, SHOP

ORDERS = "app/services/orders.py"


def _hint_lines(out: str) -> list[str]:
    return [ln for ln in out.split("\n") if ln.startswith(hints.PREFIX)]


def test_find_names_the_body_and_the_callers_of_its_top_hit(as_caller, world):
    out = tools_find.run("create_order", repo=SHOP)
    top = next(ln for ln in out.split("\n")[1:] if re.match(HIT_RE, ln))
    assert top.startswith(f"{SHOP} {ORDERS}:19-20 function")
    assert _hint_lines(out) == [
        f"next: read_symbol repo={SHOP} name=create_order path={ORDERS} (body)"
        f" · refs repo={SHOP} symbol=create_order (callers)"]
    assert out.split("\n")[-1].startswith("next: ")


def test_the_hint_of_find_is_one_line_and_not_a_hit_line(as_caller, world):
    out = tools_find.run("order")
    hint = _hint_lines(out)
    assert len(hint) == 1 and not re.match(HIT_RE, hint[0])
    assert "\n" not in hint[0]


def test_an_answer_without_hits_has_no_hint(as_caller, world):
    assert _hint_lines(tools_find.run("zzzqqqxxx")) == []
    assert _hint_lines(tools_read.read_symbol(SHOP, "zzzqqqxxx")) == []
    assert _hint_lines(tools_find.run("   ")) == []


def test_the_hint_comes_before_the_cursor_line_which_stays_last(as_caller, world):
    out = tools_find.run("order", limit=2)
    lines = out.split("\n")
    assert re.match(MORE_RE, lines[-1]), lines[-1]
    assert lines[-2].startswith("next: read_symbol ")


def test_a_hint_for_a_caller_who_reads_no_code_names_refs_alone(as_caller, world):
    as_caller({SHOP: "metadata", BILLING: "metadata"})
    out = tools_find.run("create_order", repo=SHOP)
    assert _hint_lines(out) == [f"next: refs repo={SHOP} symbol=create_order (callers)"]
    assert "read_symbol" not in "\n".join(_hint_lines(out))


def test_a_hint_stays_inside_the_budget_and_survives_a_cut(as_caller, world, monkeypatch):
    """The items give way to the hint, never the other way round."""
    monkeypatch.setitem(emit.BUDGETS, "find", (60, 4000))     # about 210 characters
    out = tools_find.run("order", limit=10)
    assert len(_hint_lines(out)) == 1
    assert re.match(MORE_RE, out.split("\n")[-1])
    assert len(out) <= int(60 * emit.CHARS_PER_TOKEN) + 400


def test_the_arguments_are_real_ones_of_the_tools_they_name():
    """`refs` takes `symbol=`, `read_symbol` takes `name=`: a hint with another name would be an
    error call."""
    import inspect

    from src.mcp_server.dev_profile import tools_refs

    assert "symbol" in inspect.signature(tools_refs.run).parameters
    assert {"repo", "name", "path"} <= set(inspect.signature(tools_read.read_symbol).parameters)
    assert hints.refs_call("r", "f").startswith("refs repo=r symbol=f ")
    assert hints.read_symbol_call("r", "f", "a/b.py") == "read_symbol repo=r name=f path=a/b.py (body)"


def test_a_value_with_a_space_is_quoted_so_it_stays_one_argument():
    assert hints.read_symbol_call("r", "f", "dir with space/x.py") == (
        'read_symbol repo=r name=f path="dir with space/x.py" (body)')


def test_a_symbol_without_a_name_or_repository_gets_no_hint():
    assert hints.calls("", "x") == "" and hints.calls("r", "") == ""
    assert hints.line("") == ""


# ─── outline ─────────────────────────────────────────────────────────


def test_a_file_outline_names_the_first_top_level_symbol(as_caller, world):
    out = tools_read.outline(SHOP, ORDERS)
    assert _hint_lines(out) == [
        f"next: read_symbol repo={SHOP} name=OrderService path={ORDERS} (body)"
        f" · refs repo={SHOP} symbol=OrderService (callers)"]
    assert out.split("\n")[-1].startswith("next: ")


def test_a_file_outline_of_code_the_caller_may_not_read_names_refs_alone(as_caller, world):
    as_caller({SHOP: "metadata", BILLING: "metadata"})
    out = tools_read.outline(SHOP, ORDERS)
    assert _hint_lines(out) == [f"next: refs repo={SHOP} symbol=OrderService (callers)"]


def test_a_directory_outline_names_the_outline_of_its_first_file(as_caller, world):
    out = tools_read.outline(SHOP, "app/api")
    assert _hint_lines(out) == [f"next: outline repo={SHOP} path=app/api/orders.py (symbols)"]
    top = tools_read.outline(SHOP, "")
    assert len(_hint_lines(top)) == 1 and f"repo={SHOP} path=" in _hint_lines(top)[0]


# ─── read_symbol ─────────────────────────────────────────────────────


def test_read_symbol_names_the_callers(as_caller, world):
    out = tools_read.read_symbol(SHOP, "create_order", path=ORDERS)
    assert _hint_lines(out) == [f"next: refs repo={SHOP} symbol=create_order (callers)"]
    assert out.split("\n")[-1].startswith("next: refs ")


def test_every_page_of_a_long_body_ends_with_the_hint_and_keeps_its_cursor(as_caller, world):
    first = tools_read.read_symbol(SHOP, "long_report", max_lines=20)
    assert "cursor=" in first and first.split("\n")[-1].startswith("next: refs ")
    cursor = re.search(r"cursor=(\S+)", first)[1]
    second = tools_read.read_symbol(SHOP, "long_report", max_lines=20, cursor_=cursor)
    assert second.split("\n")[-1].startswith("next: refs ")
    assert "truncated to the token budget" not in first + second


# ─── the dict answers of the full endpoint ───────────────────────────


@pytest.fixture
def full_search(monkeypatch, as_caller, world):
    """`_search_symbols_impl` of the full endpoint over the fixture repositories."""
    from src.mcp_server import http_app, identity

    class Dec:
        code_visible = True

        def __init__(self, visible: bool = True) -> None:
            self.code_visible = visible

        researchable = True

        def path_visible(self, _p: str) -> bool:
            return True

    state = {"visible": True}
    monkeypatch.setattr(identity, "caller_access", lambda slugs: (
        None, {s: Dec(state["visible"]) for s in slugs}))
    monkeypatch.setattr("src.mcp_server.dev_profile.access.indexed_slugs", lambda: [SHOP, BILLING])
    return http_app._search_symbols_impl, state


def test_search_symbols_carries_the_same_calls_in_a_next_field(full_search):
    search, _state = full_search
    out = search(None, "create_order", None, 10)
    top = out["matches"][0]
    assert out["next"] == hints.calls(top["repo_slug"], top["name"], top["file"])
    assert out["next"].startswith("read_symbol repo=") and " · refs repo=" in out["next"]
    assert not out["next"].startswith(hints.PREFIX)


def test_search_symbols_without_a_match_has_no_next_field(full_search):
    search, _state = full_search
    out = search(None, "zzzqqqxxx", None, 10)
    assert out["matches"] == [] and "next" not in out


def test_search_symbols_sends_a_caller_without_code_to_refs_alone(full_search):
    search, state = full_search
    state["visible"] = False
    out = search(None, "create_order", None, 10)
    assert out["next"].startswith("refs repo=") and "read_symbol" not in out["next"]


def test_search_code_of_the_full_endpoint_adds_next_to_symbols_and_to_usages():
    from src.mcp_server.http_app import _with_next

    found = _with_next({"ok": True, "kind": "search", "repo": None, "symbols": [
        {"repo_slug": "acme-shop", "name": "create_order", "file": "app/o.py", "line": 3}]})
    assert found["next"] == hints.calls("acme-shop", "create_order", "app/o.py")
    used = _with_next({"ok": True, "kind": "usages", "repo": "acme-shop", "usages": [
        {"name": "post_order", "file": "app/api.py", "line": 4}]})
    assert used["next"] == hints.calls("acme-shop", "post_order", "app/api.py")


def test_search_code_without_hits_or_of_another_kind_has_no_next():
    from src.mcp_server.http_app import _with_next

    assert "next" not in _with_next({"ok": True, "kind": "search", "symbols": []})
    assert "next" not in _with_next({"ok": True, "kind": "owner", "repo": "r", "path": "p"})
    shared = {"ok": True, "kind": "search", "shared": True, "result": "idx: …\nnext: …"}
    assert "next" not in _with_next(shared)


def test_the_descriptions_of_the_three_searches_say_the_body_comes_from_read_symbol():
    import asyncio

    from src.mcp_server.http_app import _build_mcp

    tools = {t.name: t.description for t in asyncio.run(_build_mcp().list_tools())}
    for name in ("find", "search_code", "search_symbols"):
        assert "read_symbol" in tools[name], name
    assert len(tools["find"]) <= 200
