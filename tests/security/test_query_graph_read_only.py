"""``query_graph`` must not be able to write, however the Cypher is spelled.

The tool used to guard writes with a keyword filter that cut string literals
out with ``'[^']*'``. That regex does not know ``\\'`` is an escaped
apostrophe, so a query with one paired the quotes differently from the engine,
took a CREATE for the inside of a string, and ran it through the ordinary
(writable) entry point. A ``read:graph`` token could then create, change and
delete the code graph that reviews and agents read.

Two layers now: the query runs through the engine's own read-only mode
(``GRAPH.RO_QUERY``), and the keyword filter - which still has to keep out
``LOAD CSV`` and procedures, because the engine counts those as reads - scans
strings and comments properly.
"""

from __future__ import annotations

import pytest

from src.indexing.graph.extractor import SymbolInfo
from src.indexing.graph.graph_store import make_graph_store
from src.mcp_server import tools

# Engine: '\'' is a one-character string, so the CREATE is real code.
# Old filter: paired the quotes differently and saw the CREATE inside a string.
ESCAPED_APOSTROPHE_WRITE = (
    "MATCH (s:Symbol) WHERE s.name <> '\\'' "
    "CREATE (m:Planted {id: 'x'}) WITH s WHERE s.name <> '' RETURN s"
)
# Same trick with double quotes, a comment whose apostrophe is not a quote,
# and the three destructive verbs the audit names.
BYPASS_ATTEMPTS = [
    ESCAPED_APOSTROPHE_WRITE,
    'MATCH (s:Symbol) WHERE s.name <> "\\"" SET s.name = "pwned" WITH s WHERE s.name <> "" RETURN s',
    "MATCH (s:Symbol) WHERE s.name <> '\\'' DETACH DELETE s WITH 1 AS a WHERE '' = '' RETURN a",
    "MATCH (s:Symbol) // it's a comment\nCREATE (m:Planted) RETURN s",
    "MATCH (s:Symbol) /* it's a comment */ SET s.x = 1 RETURN s",
    "MATCH (s:Symbol) WHERE s.name = 'a' /* ' */ CREATE (m:Planted) /* ' */ RETURN s",
]


@pytest.fixture
def graph_slug(tmp_path, monkeypatch) -> str:
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path))
    import src.groups.manager as gm
    from src.config import get_settings
    get_settings.cache_clear()
    gm._default_manager = None
    slug = "ro-repo"
    db_path = get_settings().repo_graph_path(slug)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    store = make_graph_store(db_path)
    try:
        store.add_symbols_batch([
            SymbolInfo(id="a.py::f", name="f", kind="function", file="a.py",
                       start_line=1, language="python", is_exported=True),
        ])
        store.commit()
    finally:
        store.close()
    yield slug
    get_settings.cache_clear()
    gm._default_manager = None


def _count(slug: str, label: str | None = None) -> int:
    match = f"(n:{label})" if label else "(n)"
    out = tools.query_graph(f"MATCH {match} RETURN count(n) AS c", repo_slug=slug)
    assert out["ok"] is True, out
    return out["rows"][0]["c"]


@pytest.mark.parametrize("cypher", BYPASS_ATTEMPTS)
def test_filter_refuses_every_bypass_attempt(cypher: str) -> None:
    assert tools._is_read_only_cypher(cypher) is False


@pytest.mark.parametrize("cypher", BYPASS_ATTEMPTS)
def test_query_graph_refuses_and_graph_is_unchanged(graph_slug: str, cypher: str) -> None:
    before = _count(graph_slug)
    out = tools.query_graph(cypher, repo_slug=graph_slug)
    assert out["ok"] is False
    assert _count(graph_slug) == before
    assert _count(graph_slug, "Planted") == 0
    names = tools.query_graph("MATCH (s:Symbol) RETURN s.name AS n", repo_slug=graph_slug)
    assert [r["n"] for r in names["rows"]] == ["f"]


def test_engine_refuses_a_write_the_filter_misses(graph_slug: str, monkeypatch) -> None:
    """The primary layer on its own: with the filter switched off, the engine
    still refuses, and the caller gets the plain read-only refusal."""
    monkeypatch.setattr(tools, "_is_read_only_cypher", lambda _c: True)
    out = tools.query_graph("MATCH (s:Symbol) SET s.name = 'x' RETURN s", repo_slug=graph_slug)
    assert out["ok"] is False
    assert "read-only" in out["error"].lower()
    created = tools.query_graph("CREATE (n:Planted) RETURN n", repo_slug=graph_slug)
    assert created["ok"] is False
    assert _count(graph_slug, "Planted") == 0
    after = tools.query_graph("MATCH (s:Symbol) RETURN s.name AS n", repo_slug=graph_slug)
    assert [r["n"] for r in after["rows"]] == ["f"]


@pytest.mark.parametrize("cypher", [
    "LOAD CSV FROM 'file:///etc/hosts' AS row RETURN row",
    "load csv from 'http://example.com/x.csv' as row return row",
    # behind the escaped-apostrophe trick that fooled the old filter
    "MATCH (s:Symbol) WHERE s.name <> '\\'' "
    "LOAD CSV FROM 'file:///etc/hosts' AS row RETURN row // '",
    "CALL db.labels()",
])
def test_load_csv_and_procedures_are_refused(graph_slug: str, cypher: str) -> None:
    assert tools._is_read_only_cypher(cypher) is False
    out = tools.query_graph(cypher, repo_slug=graph_slug)
    assert out["ok"] is False
    assert out["rows"] == []


@pytest.mark.parametrize("cypher", [
    "MATCH (s:Symbol) WHERE s.name = 'it\\'s fine' RETURN s",
    "MATCH (s:Symbol) WHERE s.name = \"CREATE \\\"x\\\" SET\" RETURN s",
    "MATCH (s:Symbol) RETURN s.name AS `delete` // drop table",
    "MATCH (s:Symbol) /* CREATE */ RETURN s",
    "MATCH (s:Symbol) WHERE s.name = 'CREATE' RETURN s",
])
def test_legitimate_reads_still_pass(cypher: str) -> None:
    assert tools._is_read_only_cypher(cypher) is True


@pytest.mark.parametrize("cypher", [
    "MATCH (s:Symbol) WHERE s.name = 'oops RETURN s",
    "MATCH (s:Symbol) /* never closed RETURN s",
])
def test_unterminated_literal_or_comment_is_refused(cypher: str) -> None:
    assert tools._is_read_only_cypher(cypher) is False


def test_legitimate_query_returns_rows(graph_slug: str) -> None:
    out = tools.query_graph("MATCH (s:Symbol {name: $n}) RETURN s.name AS name",
                            repo_slug=graph_slug, params={"n": "f"})
    assert out == {"ok": True, "rows": [{"name": "f"}], "row_count": 1}
