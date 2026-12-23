"""The worktree as a tar across the engine container's wall (src/factory/worktree_tar.py).

What comes back out of a container was written by the agent, so it is read
as hostile: every member that would land outside the new directory is
refused, symlinks included, and nothing is ever written THROUGH a symlink.
Each case below is a tar crafted by hand, so it fails on an extractor that
trusts names (``tarfile.extractall`` without a filter writes all of them).
"""

from __future__ import annotations

import io
import os
import tarfile
from pathlib import Path

import pytest

from src.factory.worktree_tar import (
    UnsafeArchive,
    extract_worktree,
    links_leaving,
    pack_worktree,
    repack,
    resolve_in_tree,
    symlink_stays_inside,
)


def _tar(*members: tuple[str, str, bytes | str], prefix: str = "work") -> io.BytesIO:
    """(name, kind, data-or-linkname); kinds: file, dir, sym, hard, fifo, dev."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        if prefix:
            root = tarfile.TarInfo(prefix)
            root.type = tarfile.DIRTYPE
            tar.addfile(root)
        for name, kind, data in members:
            info = tarfile.TarInfo(f"{prefix}/{name}" if prefix and not name.startswith("/")
                                   else name)
            if kind == "file":
                assert isinstance(data, bytes)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
                continue
            info.type = {"dir": tarfile.DIRTYPE, "sym": tarfile.SYMTYPE,
                         "hard": tarfile.LNKTYPE, "fifo": tarfile.FIFOTYPE,
                         "dev": tarfile.CHRTYPE}[kind]
            if kind in ("sym", "hard"):
                info.linkname = str(data)
            tar.addfile(info)
    buf.seek(0)
    return buf


@pytest.fixture
def dest(tmp_path: Path) -> Path:
    return tmp_path / "out" / "tree"


@pytest.fixture(autouse=True)
def _outside(tmp_path: Path) -> Path:
    out = tmp_path / "out" / "victim"
    out.mkdir(parents=True)
    (out / "keep.txt").write_text("keep")
    return out


def test_a_plain_tree_comes_back_whole(dest: Path):
    report = extract_worktree(_tar(("a.txt", "file", b"A"), ("d", "dir", ""),
                                   ("d/b.txt", "file", b"B"), ("d/l", "sym", "../a.txt")),
                              dest, strip="work")
    assert (dest / "a.txt").read_text() == "A"
    assert (dest / "d" / "b.txt").read_text() == "B"
    assert os.readlink(dest / "d" / "l") == "../a.txt"
    assert (report.files, report.dirs, report.symlinks) == (2, 1, 1)


@pytest.mark.parametrize("name", ["/etc/passwd", "work/../victim/x", "../victim/x",
                                  "work/a/../../victim/x", "other/x"])
def test_a_member_whose_name_leaves_the_tree_is_refused(dest: Path, name: str, tmp_path):
    with pytest.raises(UnsafeArchive):
        extract_worktree(_tar((name, "file", b"pwned"), prefix=""), dest, strip="work")
    assert sorted(p.name for p in (tmp_path / "out" / "victim").iterdir()) == ["keep.txt"]


@pytest.mark.parametrize("target", ["/etc/passwd", "..", "../victim/keep.txt",
                                    "a/../../victim", "../../x"])
def test_a_symlink_pointing_out_of_the_tree_is_refused(dest: Path, target: str):
    with pytest.raises(UnsafeArchive, match="symlink"):
        extract_worktree(_tar(("l", "sym", target)), dest, strip="work")
    assert not (dest / "l").is_symlink()


def test_nothing_is_written_through_a_symlink_even_one_pointing_inside(dest: Path, _outside):
    # The link is allowed (it stays inside), but a member under it would be
    # written wherever it points; it is refused instead of followed.
    with pytest.raises(UnsafeArchive):
        extract_worktree(_tar(("d", "dir", ""), ("l", "sym", "d"), ("l/x.txt", "file", b"x")),
                         dest, strip="work")
    assert not (dest / "d" / "x.txt").exists()


def test_a_file_over_a_symlink_is_refused_not_followed(dest: Path, tmp_path: Path):
    with pytest.raises(UnsafeArchive, match="twice"):
        extract_worktree(_tar(("a.txt", "file", b"A"), ("l", "sym", "a.txt"),
                              ("l", "file", b"overwrite")), dest, strip="work")
    assert (dest / "a.txt").read_text() == "A"


@pytest.mark.parametrize("kind", ["fifo", "dev"])
def test_a_fifo_or_a_device_is_skipped_and_named_not_the_whole_tree_lost(dest: Path, kind):
    # A build tool's FIFO in /work must not cost the run its output.
    report = extract_worktree(_tar(("a.txt", "file", b"A"), ("x", kind, ""),
                                   ("b.txt", "file", b"B")), dest, strip="work")
    assert sorted(p.name for p in dest.iterdir()) == ["a.txt", "b.txt"]
    assert report.skipped == [("work/x", {"fifo": "a FIFO", "dev": "a device"}[kind])]


def test_a_hard_link_to_a_file_of_the_tree_comes_back_as_a_copy(dest: Path):
    report = extract_worktree(_tar(("a.txt", "file", b"A"), ("d", "dir", ""),
                                   ("d/same.txt", "hard", "work/a.txt")), dest, strip="work")
    assert (dest / "d" / "same.txt").read_text() == "A"
    assert not (dest / "d" / "same.txt").is_symlink()
    assert os.stat(dest / "a.txt").st_ino != os.stat(dest / "d" / "same.txt").st_ino
    assert (report.files, report.bytes, report.skipped) == (2, 2, [])


def test_a_hard_link_to_nothing_unpacked_is_skipped_and_one_out_is_refused(dest: Path,
                                                                           _outside):
    report = extract_worktree(_tar(("x", "hard", "work/not-there"), ("ok", "file", b"ok")),
                              dest, strip="work")
    assert not (dest / "x").exists() and (dest / "ok").exists()
    assert report.skipped == [("work/x", "a hard link to no file of the tree")]
    with pytest.raises(UnsafeArchive):
        extract_worktree(_tar(("x", "hard", "work/../victim/keep.txt")),
                         dest.with_name("tree2"), strip="work")


#: Each link looks inside on its own; followed through each other they leave.
CHAINS = [
    # d/up -> .. is the root; esc -> d/up/.. is the root's parent.
    [("d", "dir", ""), ("d/up", "sym", ".."), ("esc", "sym", "d/up/..")],
    [("d", "dir", ""), ("d/up", "sym", ".."), ("esc2", "sym", "d/up/../victim/keep.txt")],
    # The chain's members in the other order: the link used comes last.
    [("esc", "sym", "d/up/../victim"), ("d", "dir", ""), ("d/up", "sym", "..")],
    # Two hops through a link to a link.
    [("a", "dir", ""), ("a/b", "dir", ""), ("a/b/up", "sym", "../.."), ("hop", "sym", "a/b/up"),
     ("esc", "sym", "hop/../victim")],
]


@pytest.mark.parametrize("members", CHAINS)
def test_a_chain_of_symlinks_that_leaves_the_tree_is_refused_on_the_way_out(
        dest: Path, members, _outside):
    with pytest.raises(UnsafeArchive, match="symlink"):
        extract_worktree(_tar(*members), dest, strip="work")
    # And what was unpacked holds no link that resolves out of it.
    root = os.path.realpath(dest)
    for path in dest.rglob("*"):
        if path.is_symlink():
            real = os.path.realpath(path)
            assert real == root or real.startswith(root + os.sep), (path, real)


@pytest.mark.parametrize("members", CHAINS)
def test_a_chain_of_symlinks_that_leaves_the_tree_is_refused_on_the_way_in(members):
    with pytest.raises(UnsafeArchive, match="symlink"):
        repack(_tar(*members, prefix=""), io.BytesIO(), uid=30000, gid=30000)


def test_the_kernel_s_view_is_checked_on_its_own(dest: Path, monkeypatch, _outside):
    # Were the tree's own resolution to miss a chain (a case-insensitive disk
    # resolves `D/up` as `d/up`), the pass over the unpacked directory, with
    # realpath, still refuses it and removes the link.
    import src.factory.worktree_tar as wt
    monkeypatch.setattr(wt, "_refuse_leaving", lambda links: None)
    with pytest.raises(UnsafeArchive, match="esc"):
        extract_worktree(_tar(*CHAINS[1]), dest, strip="work")
    assert not (dest / "esc2").is_symlink()
    assert (dest / "d" / "up").is_symlink()      # it stays inside: kept


def test_a_refusal_half_way_leaves_no_link_that_leaves(dest: Path, _outside):
    with pytest.raises(UnsafeArchive):
        extract_worktree(_tar(*CHAINS[0], ("../x", "file", b"refused")), dest, strip="work")
    assert not (dest / "esc").is_symlink()


def test_links_that_stay_inside_through_each_other_are_kept(dest: Path):
    report = extract_worktree(_tar(("d", "dir", ""), ("d/up", "sym", ".."),
                                   ("d/f.txt", "file", b"f"), ("via", "sym", "d/up/d/f.txt")),
                              dest, strip="work")
    assert report.symlinks == 2
    assert (dest / "via").read_text() == "f"


def test_tree_resolution_follows_links_like_realpath():
    from pathlib import PurePosixPath as P
    links = {P("d/up"): "..", P("hop"): "d/up", P("abs"): "/etc"}
    assert resolve_in_tree(P("d/up/x"), links) == P("x")
    assert resolve_in_tree(P("hop/.."), links) is None
    assert resolve_in_tree(P("abs"), links) is None
    assert resolve_in_tree(P("d/x/../y"), links) == P("d/y")
    assert resolve_in_tree(P("me"), {P("me"): "me"}) is None      # a loop: refused
    assert links_leaving(links) == [P("abs")]
    assert links_leaving({P("d/up"): "..", P("e"): "d/up/.."}) == [P("e")]


def test_git_is_skipped_and_named(dest: Path):
    report = extract_worktree(_tar((".git", "dir", ""), (".git/config", "file", b"[x]"),
                                   ("src/.git", "file", b"gitdir: /x"),
                                   ("ok.txt", "file", b"ok")), dest, strip="work")
    assert not (dest / ".git").exists() and not (dest / "src" / ".git").exists()
    assert {name for name, _ in report.skipped} == {"work/.git", "work/.git/config",
                                                    "work/src/.git"}
    assert (dest / "ok.txt").read_text() == "ok"


def test_a_tree_is_unpacked_only_into_a_new_directory(dest: Path):
    dest.mkdir(parents=True)
    (dest / "stale").write_text("from before")
    with pytest.raises(UnsafeArchive, match="not empty"):
        extract_worktree(_tar(("a.txt", "file", b"A")), dest, strip="work")


def test_not_a_tar_is_refused(dest: Path):
    with pytest.raises(UnsafeArchive):
        extract_worktree(io.BytesIO(b"this is not a tar" * 100), dest, strip="work")


def test_the_lexical_symlink_rule():
    from pathlib import PurePosixPath as P
    assert symlink_stays_inside(P("a/l"), "../b")
    assert symlink_stays_inside(P("l"), "b/../c")
    assert not symlink_stays_inside(P("l"), "../b")
    assert not symlink_stays_inside(P("a/l"), "../../b")
    assert not symlink_stays_inside(P("l"), "/abs")
    assert not symlink_stays_inside(P("l"), "")


def test_packing_keeps_symlinks_as_links_and_leaves_git_behind(tmp_path: Path):
    tree = tmp_path / "tree"
    (tree / "d").mkdir(parents=True)
    (tree / "d" / "f.sh").write_text("#!/bin/sh\n")
    (tree / "d" / "f.sh").chmod(0o4755)
    (tree / "l").symlink_to("/etc/hosts")
    (tree / ".git").mkdir()
    (tree / ".git" / "config").write_text("secret")
    buf = io.BytesIO()
    pack_worktree(tree, buf)
    buf.seek(0)
    with tarfile.open(fileobj=buf) as tar:
        members = {m.name: m for m in tar.getmembers()}
    assert set(members) == {"d", "d/f.sh", "l"}
    assert members["l"].issym() and members["l"].linkname == "/etc/hosts"
    assert members["d/f.sh"].mode == 0o755

    # And engine-host's repack refuses that symlink before Docker sees it.
    buf.seek(0)
    with pytest.raises(UnsafeArchive, match="symlink"):
        repack(buf, io.BytesIO(), uid=30000, gid=30000)


def test_repack_owns_every_member_to_the_engine(tmp_path: Path):
    src = _tar(("a.txt", "file", b"A"), ("d", "dir", ""), ("d/l", "sym", "../a.txt"),
               prefix="")
    out = io.BytesIO()
    assert repack(src, out, uid=30000, gid=30001) == 3
    out.seek(0)
    with tarfile.open(fileobj=out) as tar:
        members = tar.getmembers()
    assert {(m.uid, m.gid, m.uname, m.gname) for m in members} == {(30000, 30001, "", "")}
