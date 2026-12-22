"""A working tree as a tar, both ways across the engine container's wall (§17.3).

In server mode the runner keeps the run's git directory and its own copy of
the worktree; the engine container gets a COPY of the files in its run volume
and nothing else. So the tree crosses twice, as a tar:

* in, :func:`pack_worktree` on the runner, :func:`repack` on engine-host
  (which owns every member to the engine's uid before Docker unpacks it);
* out, Docker's archive of the run volume, which :func:`extract_worktree`
  unpacks on the runner into a NEW directory.

The tar that comes out is written by whatever ran in the container, so it is
read as hostile. A member is refused when its name is absolute, has ``..``,
would land under a symlink (every directory is opened without following one),
or is a symlink that leaves the tree: on its own, or through other symlinks of
the tree (``d/up -> ..`` and ``esc -> d/up/..`` each look inside, together
they point out). That last rule is checked once every member is known, on the
tree as it would resolve (:func:`resolve_in_tree`), and on the way out also on
the directory as unpacked (``os.path.realpath``). Refusals raise
:class:`UnsafeArchive`; the caller throws the directory away and builds no
patch from it. Members under ``.git``, FIFOs and devices are skipped and named
in the report: the engine never sees the git directory, nothing it writes
there becomes one, and a FIFO a build tool left is not part of a tree. A hard
link to a file already unpacked is written as a copy of it.

Starts no program.
"""

from __future__ import annotations

import contextlib
import os
import stat
import tarfile
from collections import deque
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import IO

#: The most members a tree may have, either way.
MAX_MEMBERS = 200_000
#: The most bytes of file content a tree may have, either way.
MAX_TREE_BYTES = 2 * 1024 * 1024 * 1024
#: Symlinks followed while resolving one path, as the kernel's ELOOP limit.
MAX_LINK_HOPS = 40
#: Tar framing a member may add on top of its content: its header, a PAX
#: header for a long name (header and data), and padding to 512 bytes.
MEMBER_OVERHEAD = 4 * 512


def max_archive_bytes(max_tree_bytes: int = MAX_TREE_BYTES) -> int:
    """The most bytes a tar of a tree within the limits can take, framing
    included: what may be read off the wire before the tree is refused."""
    return max_tree_bytes + MAX_MEMBERS * MEMBER_OVERHEAD + 2 * 10240


class UnsafeArchive(ValueError):
    """A member that would leave the tree, or a tar that is not a tree."""


@dataclass
class ExtractReport:
    files: int = 0
    dirs: int = 0
    symlinks: int = 0
    bytes: int = 0
    #: Members not written, with the reason (``.git``), by their name in the tar.
    skipped: list[tuple[str, str]] = field(default_factory=list)


def member_path(name: str, *, strip: str | None = None) -> PurePosixPath | None:
    """The member's path inside the tree, or None for the tree's root itself.

    ``strip`` is a leading directory the archive puts everything under (Docker
    names a directory's archive after it: ``work/…``)."""
    if not name or "\x00" in name or "\\" in name:
        raise UnsafeArchive(f"not a plain member name: {name[:200]!r}")
    if name.startswith("/"):
        raise UnsafeArchive(f"an absolute member name: {name[:200]!r}")
    parts = [p for p in PurePosixPath(name).parts if p not in ("", ".")]
    if ".." in parts:
        raise UnsafeArchive(f"a member name with '..': {name[:200]!r}")
    if strip is not None:
        if not parts or parts[0] != strip:
            raise UnsafeArchive(f"a member outside {strip}/: {name[:200]!r}")
        parts = parts[1:]
    return PurePosixPath(*parts) if parts else None


def symlink_stays_inside(rel: PurePosixPath, target: str) -> bool:
    """Whether a symlink at ``rel`` pointing at ``target`` resolves inside the
    tree, read lexically (the tree's own symlinks are refused as parents)."""
    if not target or "\x00" in target or target.startswith("/"):
        return False
    depth = len(rel.parts) - 1          # the directories the link sits in
    for part in PurePosixPath(target).parts:
        if part in ("", "."):
            continue
        if part == "..":
            depth -= 1
            if depth < 0:
                return False
        else:
            depth += 1
    return True


def resolve_in_tree(rel: PurePosixPath, links: Mapping[PurePosixPath, str]
                    ) -> PurePosixPath | None:
    """Where ``rel`` ends up once every symlink of the tree on its way is
    followed (``links``: each symlink's path in the tree and its target), as
    ``realpath`` would resolve it; None when it leaves the tree, or follows
    more than :data:`MAX_LINK_HOPS` links."""
    todo = deque(rel.parts)
    done: list[str] = []
    hops = 0
    while todo:
        part = todo.popleft()
        if part in ("", "."):
            continue
        if part == "..":
            if not done:
                return None
            done.pop()
            continue
        target = links.get(PurePosixPath(*done, part))
        if target is None:
            done.append(part)
            continue
        hops += 1
        if hops > MAX_LINK_HOPS or not target or "\x00" in target or target.startswith("/"):
            return None
        todo.extendleft(reversed(PurePosixPath(target).parts))
    return PurePosixPath(*done)


def links_leaving(links: Mapping[PurePosixPath, str]) -> list[PurePosixPath]:
    """The symlinks among ``links`` that resolve outside the tree, through the
    others or on their own."""
    return [rel for rel in links if resolve_in_tree(rel, links) is None]


def _refuse_leaving(links: Mapping[PurePosixPath, str]) -> None:
    leaving = links_leaving(links)
    if leaving:
        rel = leaving[0]
        raise UnsafeArchive(f"a symlink that leaves the tree through others: "
                            f"{str(rel)[:200]!r} -> {links[rel][:200]!r}")


def special_kind(member: tarfile.TarInfo) -> str | None:
    """What a member that is skipped, not refused, is: a FIFO or a device."""
    if member.isfifo():
        return "a FIFO"
    if member.ischr() or member.isblk():
        return "a device"
    return None


def _under_git(rel: PurePosixPath) -> bool:
    return ".git" in rel.parts


def check_member(member: tarfile.TarInfo, *, strip: str | None = None
                 ) -> PurePosixPath | None:
    """The member's path if it may be written; None for the root; raises
    :class:`UnsafeArchive` otherwise."""
    rel = member_path(member.name, strip=strip)
    if member.islnk():
        raise UnsafeArchive(f"a hard link: {member.name[:200]!r}")
    if not (member.isreg() or member.isdir() or member.issym()):
        raise UnsafeArchive(f"not a file, a directory or a symlink: {member.name[:200]!r}")
    if rel is None:
        if not member.isdir():
            raise UnsafeArchive("the tree's root is not a directory")
        return None
    if member.issym() and not symlink_stays_inside(rel, member.linkname):
        raise UnsafeArchive(
            f"a symlink that leaves the tree: {member.name[:200]!r} -> {member.linkname[:200]!r}")
    return rel


# ─── in: runner → engine-host → Docker ───────────────────────────────


def _walk(root: Path, rel: PurePosixPath | None = None
          ) -> Iterator[tuple[PurePosixPath, os.DirEntry[str]]]:
    rel = rel if rel is not None else PurePosixPath()
    with os.scandir(root.joinpath(*rel.parts) if rel.parts else root) as it:
        entries = sorted(it, key=lambda e: e.name)
    for entry in entries:
        child = rel / entry.name
        if entry.name == ".git":
            continue
        yield child, entry
        if entry.is_dir(follow_symlinks=False):
            yield from _walk(root, child)


def pack_worktree(root: Path, out: IO[bytes], *, max_bytes: int = MAX_TREE_BYTES) -> int:
    """Write the tree under ``root`` to ``out`` as a tar: files, directories and
    symlinks (as links, never followed), no ``.git``. Returns the member count."""
    count = total = 0
    with tarfile.open(fileobj=out, mode="w|", format=tarfile.PAX_FORMAT) as tar:
        for rel, entry in _walk(root):
            st = entry.stat(follow_symlinks=False)
            info = tarfile.TarInfo(str(rel))
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mtime = int(st.st_mtime)
            if stat.S_ISDIR(st.st_mode):
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                tar.addfile(info)
            elif stat.S_ISLNK(st.st_mode):
                info.type, info.mode = tarfile.SYMTYPE, 0o777
                info.linkname = os.readlink(entry.path)
                tar.addfile(info)
            elif stat.S_ISREG(st.st_mode):
                info.type = tarfile.REGTYPE
                info.mode = 0o755 if st.st_mode & 0o111 else 0o644
                info.size = st.st_size
                total += st.st_size
                if total > max_bytes:
                    raise UnsafeArchive(f"the tree is larger than {max_bytes} bytes")
                fd = os.open(entry.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
                with os.fdopen(fd, "rb") as fh:
                    tar.addfile(info, fh)
            else:
                continue                    # sockets, FIFOs, devices: not part of a tree
            count += 1
            if count > MAX_MEMBERS:
                raise UnsafeArchive(f"the tree has more than {MAX_MEMBERS} entries")
    return count


def repack(src: IO[bytes], dst: IO[bytes], *, uid: int, gid: int,
           max_bytes: int = MAX_TREE_BYTES) -> int:
    """Copy a tree's tar member by member, refusing what :func:`check_member`
    refuses and skipping ``.git``, FIFOs and devices, with every member owned
    by ``uid:gid`` and no set-id or sticky bit. What Docker unpacks into a run
    volume is this. A symlink that leaves the tree through others is refused
    once every member is read, before this returns: ``dst`` is then thrown
    away unsent."""
    count = total = 0
    links: dict[PurePosixPath, str] = {}
    with tarfile.open(fileobj=src, mode="r|*") as inp, \
            tarfile.open(fileobj=dst, mode="w|", format=tarfile.PAX_FORMAT) as out:
        for member in inp:
            if special_kind(member) is not None:
                member_path(member.name)
                continue
            rel = check_member(member)
            if rel is None or _under_git(rel):
                continue
            if member.issym():
                links[rel] = member.linkname
            info = tarfile.TarInfo(str(rel))
            info.uid, info.gid, info.uname, info.gname = uid, gid, "", ""
            info.mtime = member.mtime
            if member.isdir():
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                out.addfile(info)
            elif member.issym():
                info.type, info.mode, info.linkname = tarfile.SYMTYPE, 0o777, member.linkname
                out.addfile(info)
            else:
                info.type = tarfile.REGTYPE
                info.mode = 0o755 if member.mode & 0o111 else 0o644
                info.size = member.size
                total += member.size
                if total > max_bytes:
                    raise UnsafeArchive(f"the tree is larger than {max_bytes} bytes")
                out.addfile(info, inp.extractfile(member))
            count += 1
            if count > MAX_MEMBERS:
                raise UnsafeArchive(f"the tree has more than {MAX_MEMBERS} entries")
    _refuse_leaving(links)
    return count


# ─── out: Docker → engine-host → runner ──────────────────────────────


def _open_dir(dest_fd: int, parts: tuple[str, ...], *, create: bool) -> int:
    """A directory fd for ``parts`` under ``dest_fd``, following no symlink."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.dup(dest_fd)
    try:
        for name in parts:
            try:
                nfd = os.open(name, flags, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                os.mkdir(name, 0o755, dir_fd=fd)
                nfd = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = nfd
    except OSError as exc:
        os.close(fd)
        if isinstance(exc, FileNotFoundError):
            raise
        raise UnsafeArchive(f"a member under something that is not a directory: "
                            f"{'/'.join(parts)[:200]!r}") from exc
    return fd


def _copy_linked(dest_fd: int, target: PurePosixPath, parent: int, name: str,
                 mode: int, budget: int) -> int:
    """Write ``name`` (in ``parent``) as a copy of the file already unpacked at
    ``target``; the bytes copied. Neither side follows a symlink."""
    src_dir = _open_dir(dest_fd, target.parts[:-1], create=False)
    try:
        src = os.open(target.parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC,
                      dir_fd=src_dir)
    finally:
        os.close(src_dir)
    with os.fdopen(src, "rb") as inp:
        size = os.fstat(inp.fileno()).st_size
        if size > budget:
            raise UnsafeArchive("the tree is larger than its limit")
        try:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                         | os.O_CLOEXEC, mode, dir_fd=parent)
        except FileExistsError:
            raise UnsafeArchive(f"a member written twice: {name[:200]!r}") from None
        with os.fdopen(fd, "wb") as out:
            while chunk := inp.read(1024 * 1024):
                out.write(chunk)
    return size


def _remove_leaving_links(dest: Path, links: Mapping[PurePosixPath, str]
                          ) -> list[PurePosixPath]:
    """The unpacked directory, as the kernel resolves it: every symlink that
    does not end inside ``dest`` is removed and returned."""
    root = os.path.realpath(dest)
    leaving = []
    for rel in links:
        real = os.path.realpath(dest.joinpath(*rel.parts))
        if real != root and not real.startswith(root + os.sep):
            leaving.append(rel)
    for rel in leaving:
        with contextlib.suppress(OSError):
            os.unlink(dest.joinpath(*rel.parts))
    return leaving


def extract_worktree(src: IO[bytes], dest: Path, *, strip: str | None = None,
                     max_bytes: int = MAX_TREE_BYTES) -> ExtractReport:
    """Unpack a tree's tar into ``dest``, a directory that must be new or empty.

    Nothing is followed: every directory is opened from ``dest`` down with
    ``O_NOFOLLOW``, every file is created with ``O_NOFOLLOW | O_EXCL``, so a
    symlink in the archive is written as a symlink and never written through.
    Once every member is written, every symlink is resolved, through the
    others, and must end inside ``dest``. FIFOs and devices are skipped and
    named; a hard link to a file unpacked before it is written as a copy (one
    to anything else is skipped and named). Raises :class:`UnsafeArchive` on
    the first refused member."""
    dest.mkdir(parents=False, exist_ok=True, mode=0o700)
    if any(dest.iterdir()):
        raise UnsafeArchive(f"{dest} is not empty: a tree is unpacked into a new directory")
    report = ExtractReport()
    count = 0
    links: dict[PurePosixPath, str] = {}
    files: set[PurePosixPath] = set()
    dest_fd = os.open(dest, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        with tarfile.open(fileobj=src, mode="r|*") as tar:
            for member in tar:
                count += 1
                if count > MAX_MEMBERS:
                    raise UnsafeArchive(f"more than {MAX_MEMBERS} members")
                kind = special_kind(member)
                if kind is not None:
                    if member_path(member.name, strip=strip) is not None:
                        report.skipped.append((member.name[:500], kind))
                    continue
                linked: PurePosixPath | None = None
                if member.islnk():
                    rel = member_path(member.name, strip=strip)
                    linked = member_path(member.linkname, strip=strip)
                    if rel is None:
                        raise UnsafeArchive("the tree's root is not a directory")
                    if linked not in files and not _under_git(rel):
                        report.skipped.append((member.name[:500],
                                               "a hard link to no file of the tree"))
                        continue
                else:
                    rel = check_member(member, strip=strip)
                if rel is None:
                    continue
                if _under_git(rel):
                    report.skipped.append((member.name[:500], "under .git"))
                    continue
                parent = _open_dir(dest_fd, rel.parts[:-1], create=True)
                name = rel.parts[-1]
                try:
                    if linked is not None:
                        mode = 0o755 if member.mode & 0o111 else 0o644
                        report.bytes += _copy_linked(dest_fd, linked, parent, name, mode,
                                                     max_bytes - report.bytes)
                        files.add(rel)
                        report.files += 1
                    elif member.isdir():
                        try:
                            os.mkdir(name, 0o755, dir_fd=parent)
                        except FileExistsError:
                            st = os.stat(name, dir_fd=parent, follow_symlinks=False)
                            if not stat.S_ISDIR(st.st_mode):
                                raise UnsafeArchive(
                                    f"a directory over a file: {member.name[:200]!r}") from None
                        report.dirs += 1
                    elif member.issym():
                        try:
                            os.symlink(member.linkname, name, dir_fd=parent)
                        except FileExistsError:
                            raise UnsafeArchive(
                                f"a member written twice: {member.name[:200]!r}") from None
                        links[rel] = member.linkname
                        report.symlinks += 1
                    else:
                        report.bytes += member.size
                        if report.bytes > max_bytes:
                            raise UnsafeArchive(f"the tree is larger than {max_bytes} bytes")
                        mode = 0o755 if member.mode & 0o111 else 0o644
                        try:
                            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                                         | os.O_NOFOLLOW | os.O_CLOEXEC, mode, dir_fd=parent)
                        except FileExistsError:
                            raise UnsafeArchive(
                                f"a member written twice: {member.name[:200]!r}") from None
                        with os.fdopen(fd, "wb") as out:
                            data = tar.extractfile(member)
                            if data is not None:
                                while chunk := data.read(1024 * 1024):
                                    out.write(chunk)
                        files.add(rel)
                        report.files += 1
                finally:
                    os.close(parent)
        # Members arrive in any order, so a chain is seen only once all are
        # in: first as the tree resolves on paper, then as the kernel does.
        _refuse_leaving(links)
    except tarfile.TarError as exc:
        raise UnsafeArchive(f"not a tar: {type(exc).__name__}") from exc
    finally:
        os.close(dest_fd)
        # Also when a member was refused half-way: no link that leaves stays.
        leaving = _remove_leaving_links(dest, links)
    if leaving:
        rel = leaving[0]
        raise UnsafeArchive(f"a symlink that leaves the tree: {str(rel)[:200]!r} -> "
                            f"{links[rel][:200]!r}")
    return report


__all__ = [
    "MAX_MEMBERS",
    "MAX_TREE_BYTES",
    "ExtractReport",
    "UnsafeArchive",
    "MAX_LINK_HOPS",
    "check_member",
    "extract_worktree",
    "links_leaving",
    "max_archive_bytes",
    "member_path",
    "pack_worktree",
    "repack",
    "resolve_in_tree",
    "special_kind",
    "symlink_stays_inside",
]
