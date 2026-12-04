"""A repository whose markdown appears after it was connected gets its
knowledge base without anyone running the import: the next index imports and
follows the first configured folder. A person removing it is final."""

from __future__ import annotations

import pytest

from src.config import get_settings
from src.kb import store
from tests.kb.conftest import card

SLUG = "svc"


@pytest.fixture
def auto(kb_world, monkeypatch):
    monkeypatch.setenv("KB_AUTO_IMPORT_PREFIX", "docs/kb, docs")
    get_settings.cache_clear()
    monkeypatch.setattr(store, "graph_lookup", lambda repo: (lambda name: None, lambda: None))
    return kb_world


def _write(world, rel, text):
    path = world.repo(SLUG) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_nothing_is_imported_while_the_setting_is_off(kb_world, monkeypatch):
    monkeypatch.delenv("KB_AUTO_IMPORT_PREFIX", raising=False)
    get_settings.cache_clear()
    _write(kb_world, "docs/a.md", card(id="a"))
    store.after_index(SLUG)
    assert store.load_binding(SLUG) is None
    assert store.auto_import_prefixes() == []


def test_a_new_docs_folder_is_imported_and_then_followed(auto):
    store.after_index(SLUG)  # nothing there yet
    assert store.load_binding(SLUG) is None

    _write(auto, "docs/a.md", card(id="a"))
    _write(auto, "src/main.py", "print(1)\n")
    store.after_index(SLUG)
    binding = store.load_binding(SLUG)
    assert binding["source"] == "repo" and binding["follow"] is True
    assert binding["prefix"] == "docs" and binding["by"] == "auto"
    assert (auto.vault(SLUG) / "kb" / "a.md").exists()

    _write(auto, "docs/b.md", card(id="b"))
    store.after_index(SLUG)
    assert (auto.vault(SLUG) / "kb" / "b.md").exists()
    assert store.load_binding(SLUG)["by"] == "sync"


def test_the_first_folder_with_markdown_wins(auto):
    _write(auto, "docs/kb/x.md", card(id="x"))
    _write(auto, "docs/y.md", card(id="y"))
    store.after_index(SLUG)
    assert store.load_binding(SLUG)["prefix"] == "docs/kb"
    assert (auto.vault(SLUG) / "kb" / "x.md").exists()
    assert not (auto.vault(SLUG) / "kb" / "y.md").exists()


@pytest.mark.parametrize("rel", ["docs/pic.png", "docs/.hidden/a.md", "docs/secrets/db.md"])
def test_a_folder_without_importable_markdown_is_left_alone(auto, rel):
    _write(auto, rel, "x")
    store.after_index(SLUG)
    assert store.load_binding(SLUG) is None


def test_a_removed_knowledge_base_stays_removed_until_imported_by_hand(auto):
    _write(auto, "docs/a.md", card(id="a"))
    store.after_index(SLUG)
    assert store.load_binding(SLUG) is not None

    store.remove_all(SLUG, workspace_id="ws-kb", by="person@example.com")
    store.after_index(SLUG)
    assert store.load_binding(SLUG) is None
    assert not (auto.vault(SLUG) / "kb" / "a.md").exists()

    rep = store.import_from_checkout(SLUG, workspace_id="ws-kb", prefix="docs")
    assert rep.created == ["kb/a.md"]


def test_a_repository_without_one_workspace_is_not_imported(auto, monkeypatch):
    monkeypatch.setattr("src.api.auto_review.workspace_for_repo_slug", lambda slug: None)
    _write(auto, "docs/a.md", card(id="a"))
    store.after_index(SLUG)
    assert store.load_binding(SLUG) is None


def test_a_knowledge_base_uploaded_by_hand_is_not_replaced(auto):
    store.import_cards(SLUG, [("manual.md", card(id="manual"))], workspace_id="ws-kb")
    _write(auto, "docs/a.md", card(id="a"))
    store.after_index(SLUG)
    assert store.load_binding(SLUG)["source"] == "upload"
    assert not (auto.vault(SLUG) / "kb" / "a.md").exists()
