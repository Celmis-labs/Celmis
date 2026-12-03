"""`status: verified` in a card's file is a request; a person's verification of
the card's TEXT is what Celmis reports.

An agent that writes or updates a card can put any status in its front matter.
If that were enough, the one signal readers rely on ("only verified is
checked") would mean nothing. So a card reads as verified only while a
verification recorded in Celmis names its current text; when the text changes,
it reads as needs-review until someone looks again.
"""

from __future__ import annotations

import frontmatter
import pytest

from src.kb import changes, store
from tests.kb.conftest import WS, card, kb_world, verify  # noqa: F401

SLUG = "kb-repo"


def _import(*files):
    return store.import_cards(SLUG, list(files), workspace_id=WS)


def _kb(kb_world, name="a.md"):  # noqa: F811
    return frontmatter.load(kb_world.vault(SLUG) / "kb" / name)["kb"]


def test_a_card_that_asks_for_verified_reads_as_draft_until_a_person_verifies_it(kb_world):  # noqa: F811
    rep = _import(("a.md", card(id="a", status="verified")))
    kb = _kb(kb_world)
    assert (kb["status"], kb["effective_status"], kb["claimed_status"], kb["review"]) == \
        ("draft", "draft", "verified", "none")
    assert [w["path"] for w in rep.warnings] == ["kb/a.md"]

    verify(SLUG, "kb/a.md", by="lead@example.com")
    kb = _kb(kb_world)
    assert (kb["status"], kb["effective_status"], kb["review"]) == ("verified", "verified", "verified")
    assert kb["verified_by"] == "lead@example.com" and "claimed_status" not in kb
    log = [(e["path"], e["change"], e.get("by")) for e in changes.read(store.vault_dir(SLUG))]
    assert ("kb/a.md", "verified", "lead@example.com") in log


def test_a_draft_card_can_be_verified_too(kb_world):  # noqa: F811
    _import(("a.md", card(id="a")))
    verify(SLUG, "kb/a.md")
    assert _kb(kb_world)["status"] == "verified"


def test_a_changed_text_asks_for_a_review_again_and_reimporting_the_same_text_keeps_it(kb_world):  # noqa: F811
    text = card(id="a", status="verified", body="# A\n\nFirst text.\n")
    _import(("a.md", text))
    verify(SLUG, "kb/a.md")

    again = _import(("a.md", text))
    assert again.unchanged == 1 and _kb(kb_world)["status"] == "verified"

    _import(("a.md", card(id="a", status="verified", body="# A\n\nAn agent changed this.\n")))
    kb = _kb(kb_world)
    assert (kb["status"], kb["effective_status"], kb["review"]) == ("needs-review", "needs-review", "changed")

    verify(SLUG, "kb/a.md")
    assert _kb(kb_world)["status"] == "verified"


def test_a_verification_names_the_text_the_reviewer_read(kb_world):  # noqa: F811
    _import(("a.md", card(id="a")))
    with pytest.raises(store.ReviewConflict):
        store.set_review(SLUG, "kb/a.md", sha="0" * 20, verified=True, by="x", workspace_id=WS)
    with pytest.raises(store.ReviewConflict):
        store.set_review(SLUG, "kb/a.md", sha="", verified=True, by="x", workspace_id=WS)
    with pytest.raises(store.ReviewConflict):
        store.set_review(SLUG, "kb/nope.md", sha="", verified=False, by="x", workspace_id=WS)
    assert _kb(kb_world)["status"] == "draft"


def test_taking_the_verification_back_returns_the_card_to_draft(kb_world):  # noqa: F811
    _import(("a.md", card(id="a", status="verified")))
    verify(SLUG, "kb/a.md")
    store.set_review(SLUG, "kb/a.md", sha="", verified=False, by="lead@example.com", workspace_id=WS)
    kb = _kb(kb_world)
    assert (kb["status"], kb["claimed_status"], kb["review"]) == ("draft", "verified", "none")
    assert ("kb/a.md", "unverified") in [(e["path"], e["change"])
                                         for e in changes.read(store.vault_dir(SLUG))]


def test_cards_verified_before_reviews_existed_keep_their_status_until_their_text_changes(kb_world):  # noqa: F811
    """An upgrade must not turn a team's checked cards into drafts overnight:
    a note written before this rule (no ``review`` in its block, no review
    file) keeps verified for its current text."""
    from src.vault.writer import NoteMetadata, VaultWriter

    _import(("a.md", card(id="a")))
    path = kb_world.vault(SLUG) / "kb" / "a.md"
    post = frontmatter.load(path)
    legacy = {k: v for k, v in post["kb"].items()
              if k not in ("review", "claimed_status", "verified_by", "verified_at")}
    legacy["status"] = legacy["effective_status"] = "verified"
    VaultWriter(workspace_id=WS).write(
        repo=SLUG, relative_path="kb/a.md", content=post.content,
        metadata=NoteMetadata(type=post["type"], repo=SLUG,
                              extra={"title": post["title"], "fm": post["fm"], "kb": legacy}))
    (store.vault_dir(SLUG) / store.REVIEWS).unlink()

    store.recheck(SLUG, workspace_id=WS)
    kb = _kb(kb_world)
    assert kb["status"] == "verified" and kb["verified_by"] == store.LEGACY_REVIEWER

    _import(("a.md", card(id="a", body="# A\n\nChanged after the upgrade.\n")))
    assert _kb(kb_world)["status"] == "needs-review"


def test_removing_the_knowledge_base_forgets_its_verifications(kb_world):  # noqa: F811
    _import(("a.md", card(id="a")))
    verify(SLUG, "kb/a.md")
    store.remove_all(SLUG, workspace_id=WS)
    assert not (store.vault_dir(SLUG) / store.REVIEWS).exists()
    _import(("a.md", card(id="a")))
    assert _kb(kb_world)["status"] == "draft"
