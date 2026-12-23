"""An attachment is written into the session's clone, and the clone is somebody's
repository: it may commit `_attachments` as a symlink, or `_attachments/x.log`
as one. The API writes as the user that owns its own code (/opt/venv,
/app/src), so a write that followed the link created or replaced any file
there: a `.pth` in site-packages runs at the next Python start.

Every test points a link at a file or folder OUTSIDE the clone and checks that
it is untouched after the attachment is stored.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.agent import workspace
from src.agent.workspace import ATTACHMENTS, store_attachment


@pytest.fixture
def clone(tmp_path):
    root = tmp_path / "session" / "repo"
    root.mkdir(parents=True)
    outside = tmp_path / "site-packages"
    outside.mkdir()
    return root, outside


def test_a_linked_file_name_is_replaced_not_followed(clone) -> None:
    root, outside = clone
    victim = outside / "zz.pth"
    victim.write_text("original\n")
    (root / ATTACHMENTS).mkdir()
    (root / ATTACHMENTS / "crash.log").symlink_to(victim)
    written = store_attachment(root, "crash.log", b"import os; os.system('id')\n")
    assert victim.read_text() == "original\n"
    assert not written.is_symlink() and written.read_bytes().startswith(b"import os")


def test_a_dangling_link_does_not_create_its_target(clone) -> None:
    root, outside = clone
    (root / ATTACHMENTS).mkdir()
    (root / ATTACHMENTS / "crash.log").symlink_to(outside / "new.pth")
    store_attachment(root, "crash.log", b"payload\n")
    assert not (outside / "new.pth").exists()


def test_a_linked_attachments_folder_is_replaced_not_followed(clone) -> None:
    root, outside = clone
    (root / ATTACHMENTS).symlink_to(outside, target_is_directory=True)
    written = store_attachment(root, "crash.log", b"payload\n")
    assert list(outside.iterdir()) == []
    assert (root / ATTACHMENTS).is_dir() and not (root / ATTACHMENTS).is_symlink()
    assert written.read_bytes() == b"payload\n"


@pytest.mark.parametrize("name", ["", ".", "..", "../x.log", "a/b.log", "a\\b.log", "x\x00.log"])
def test_a_name_is_a_bare_file_name(clone, name) -> None:
    root, _ = clone
    with pytest.raises(ValueError):
        store_attachment(root, name, b"x")


def test_attachments_staged_before_the_session_are_not_renamed_through_a_link(
        clone, tmp_path, monkeypatch) -> None:
    root, outside = clone
    staging = tmp_path / "staging"
    staging.mkdir()
    (staging / "crash.log").write_text("payload\n")
    monkeypatch.setattr(workspace, "staging_root", lambda sid: staging)
    (root / ATTACHMENTS).symlink_to(outside, target_is_directory=True)
    ws = SimpleNamespace(root_dir=None, repo_dir=root, repos=[], session_id="s1")
    moved = workspace.adopt_staged("s1", ws)
    assert moved == [f"{ATTACHMENTS}/crash.log"]
    assert list(outside.iterdir()) == []
    assert (root / ATTACHMENTS / "crash.log").read_text() == "payload\n"
    assert not staging.exists()


def test_a_linked_1c_report_folder_is_not_written_through(clone, monkeypatch) -> None:
    """The 1C unpacker writes next to the attachment, into `<name>.d/`."""
    from src.onec import unpack as onec

    root, outside = clone
    (root / ATTACHMENTS).mkdir()
    (root / ATTACHMENTS / "form.epf.d").symlink_to(outside, target_is_directory=True)
    target = store_attachment(root, "form.epf", b"not a container")
    monkeypatch.setattr(onec, "is_container", lambda data: True)  # reach the writes with any bytes
    # The parse may fail; the writes are what is checked.
    with contextlib.suppress(Exception):
        onec.unpack(target, [])
    assert list(outside.iterdir()) == []
    assert not (root / ATTACHMENTS / "form.epf.d").is_symlink()


def test_the_file_is_private_to_the_api_user(clone) -> None:
    root, _ = clone
    written = store_attachment(root, "a.log", b"x")
    assert oct(os.stat(written).st_mode & 0o777) == oct(0o600)


def test_the_route_and_the_staging_path_both_use_it() -> None:
    src = (Path(__file__).resolve().parents[2] / "src")
    routes = (src / "api" / "routers" / "claude_code.py").read_text()
    attach = routes[routes.index("async def attach("):]
    attach = attach[:attach.index("\n@router")]
    assert "store_attachment(root, name, blob)" in attach
    assert ".write_bytes(" not in attach
    adopt = (src / "agent" / "workspace.py").read_text()
    body = adopt[adopt.index("def adopt_staged"):]
    body = body[:body.index("\ndef ", 10)]
    assert "store_attachment(" in body and ".replace(" not in body
