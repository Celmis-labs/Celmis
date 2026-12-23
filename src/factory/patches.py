"""A server runner's patch series becomes bot commits, and is pushed (design §17.8, §17.9).

A server runner never holds a git token. It reports a `git format-patch`
series of what the agent committed (``PatchFile`` in src/factory/protocol.py),
and the API turns that series into commits of its own and pushes them. The
series is untrusted data the whole way through: an agent under prompt injection
wrote it, author, message and all.

READ BEFORE APPLY. :func:`inspect` asks git what the series touches
(``git apply --numstat --summary -z`` against a bare clone, never a working
tree). :func:`protected` says which of those files a person has to look at
first: symlinks (mode 120000), submodules (160000), ``.gitmodules``,
``.gitattributes``, ``.gitignore``, ``.lfsconfig``, ``.mailmap`` (it rewrites
author identities), each of those under any name git itself treats as the
same file (NTFS short names such as ``GITMOD~1``, trailing dots and spaces,
characters HFS+ ignores), anything under a ``.git*`` name, and the workspace
policy's own globs (§9.4). Such a series goes no further unless a person
approved exactly what was shown: :func:`approval_token` binds the approval to
the series' sha256, the base commit and the protected list itself.

NO WORKING TREE. :func:`build_commits` applies each patch to a temporary index
(``read-tree``, ``apply --cached``, ``write-tree``, ``commit-tree``) in a bare
clone the API owns. Nothing is checked out, so no filter, smudge or LFS hook
in the repository has a file to run on, and the modes and symlink targets the
protected check sees are read back from the objects git wrote: what will be
pushed, not what a parser of the patch text thought it said.

CELMIS WRITES THE COMMIT. Author and committer are the bot
(``src.agent.workspace.AGENT_GIT_NAME``/``AGENT_GIT_EMAIL``), the subject is
fixed, the agent's own words are quoted in the body with the keywords that act
on other systems taken out (``Fixes #N``, ``Closes ENG-12`` and their relatives
on GitHub, GitLab, Linear and GitLab's Jira integration, ``[skip ci]`` and its
relatives, ``Signed-off-by``, ``Co-authored-by``, Jira smart-commit
``#commands``), and the last line is the trailer ``Agent-Run: <id>``.

PUSH TO A REF NOTHING BUILDS. :func:`push_commits` pushes to
``refs/celmis/<key>-a<N>`` by default, a namespace outside the branches CI
reacts to, so that a person reviews the diff in Celmis before any CI with
secrets sees it (§17.9 item 1). A ``celmis/<key>-a<N>`` branch is pushed only
when the caller asks for one. The token reaches git through a credential
helper reading the environment, never argv and never the URL; push and
``ls-remote`` follow no HTTP redirect (``http.followRedirects=false``), and the
push is believed only after ``ls-remote`` shows the ref at the expected commit.

Every git call goes through :mod:`src.factory.gitops`.
"""

from __future__ import annotations

import email.policy
import hashlib
import json
import re
import tempfile
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from email.parser import BytesParser
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from src.agent.workspace import AGENT_GIT_EMAIL, AGENT_GIT_NAME
from src.factory.gitops import (
    CREDENTIAL_ARGS,
    NETWORK_ARGS,
    GitFailed,
    SafeGit,
    credential_env,
    get_safe_git,
    redact,
    run_checked,
    stderr_tail,
)
from src.factory.protocol import (
    BRANCH_PREFIX,
    PatchFile,
    _remote_without_credentials,
)

#: The namespace a series is pushed to before a person has reviewed it.
REF_NAMESPACE = "refs/celmis/"
#: Transports a push may use. Tests add ``file`` for a local bare remote.
PUSH_SCHEMES: frozenset[str] = frozenset({"https", "ssh"})
#: The largest series the API takes; a person reviews this diff.
MAX_SERIES_BYTES = 20 * 1024 * 1024
#: How much of the agent's text a commit quotes.
MAX_QUOTED = 4000
#: Seconds. Local object work is quick; a push crosses the network.
LOCAL_TIMEOUT = 120.0
NETWORK_TIMEOUT = 300.0

SYMLINK = "120000"
GITLINK = "160000"
#: Files git (or git-lfs) reads from the tree, without the leading dot: the
#: prefix of the NTFS fall-back short name git's own path.c refuses as a
#: symlink (``is_ntfs_dotgitmodules`` and its relatives; ``.lfsconfig`` has
#: none there), and why a person must see the file.
_DOTFILES: Mapping[str, tuple[str | None, str]] = {
    "gitmodules": ("gi7eba", "git reads it as configuration"),
    "gitattributes": ("gi7d29", "git reads it as configuration"),
    "gitignore": ("gi250a", "git reads it as configuration"),
    "lfsconfig": (None, "git reads it as configuration"),
    "mailmap": ("maba30", "git reads it as configuration and rewrites author identities "
                          "with it"),
}
#: Files git itself reads as configuration from the tree.
GIT_CONFIG_FILES: frozenset[str] = frozenset(f".{name}" for name in _DOTFILES)

# Whole-string matches only: `$` alone would let a trailing newline through.
_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_TASK_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
#: The line `git format-patch` starts every message with.
_MESSAGE_START = re.compile(rb"^From [0-9a-f]{40}(?:[0-9a-f]{24})? Mon Sep 17 00:00:00 2001\n", re.M)


# ─── errors ──────────────────────────────────────────────────────────


class PatchRefused(ValueError):
    """The series is not turned into commits."""


class PatchUnreadable(PatchRefused):
    """Git's account of the series could not be read unambiguously."""


class PatchDoesNotApply(PatchRefused):
    def __init__(self, index: int, total: int, detail: str) -> None:
        super().__init__(f"patch {index} of {total} does not apply to the base commit: {detail}")
        self.index = index
        self.total = total


class ProtectedChange(PatchRefused):
    """The series touches protected paths and nobody approved what is listed.

    ``approval_token`` is what a person's approval of exactly ``items``, for
    this series on this base, is passed back as (:func:`approval_token`).
    """

    def __init__(self, items: Sequence[ProtectedItem], approval_token: str) -> None:
        listed = "; ".join(f"{i.path}: {', '.join(i.reasons)}{_shown_targets(i)}" for i in items)
        super().__init__(f"the series changes protected paths and needs a person's approval: {listed}")
        self.items = list(items)
        self.approval_token = approval_token


class InvalidRef(ValueError):
    pass


class RemoteRefused(ValueError):
    pass


class PushFailed(RuntimeError):
    pass


class PushNotVerified(PushFailed):
    """The push returned, but the remote does not show the expected commit."""


# ─── what a series touches ───────────────────────────────────────────


@dataclass(frozen=True)
class FileChange:
    """One file in a patch, as git reports it."""

    path: str
    #: The source of a rename or copy.
    old_path: str | None = None
    #: None for a binary file.
    added: int | None = None
    deleted: int | None = None
    binary: bool = False
    #: Six octal digits, or None when git did not report one: `--summary`
    #: names a mode only for a created or deleted file and a mode change.
    #: :func:`build_commits` reads every mode from the objects.
    old_mode: str | None = None
    new_mode: str | None = None
    #: create | delete | modify | rename | copy
    change: str = "modify"

    @property
    def modes(self) -> frozenset[str]:
        return frozenset(m for m in (self.old_mode, self.new_mode) if m)

    @property
    def symlink(self) -> bool:
        return SYMLINK in self.modes

    @property
    def submodule(self) -> bool:
        return GITLINK in self.modes


@dataclass(frozen=True)
class ProtectedItem:
    path: str
    reasons: tuple[str, ...]
    #: For a symlink: every place it points, as ``(commit number, target)``
    #: in series order, read from each blob git wrote. A series that points a
    #: link at /etc/passwd in commit 1 and back at README.md in commit 2 shows
    #: both: commit 1 is pushed too.
    symlink_targets: tuple[tuple[int, str], ...] = ()


def _shown_targets(item: ProtectedItem) -> str:
    return "".join(f" (commit {n} points it at {t!r})" for n, t in item.symlink_targets)


_SUMMARY_CREATE = re.compile(r"^ (create|delete) mode (\d{6}) (.+)$")
_SUMMARY_MODE = re.compile(r"^ mode change (\d{6}) => (\d{6})(?: (.+))?$")
_SUMMARY_RENAME = re.compile(r"^ (rename|copy) (.+) \((\d+)%\)$")
_SUMMARY_REWRITE = re.compile(r"^ rewrite (.+) \((\d+)%\)$")
_CONTROL_IN_PATH = re.compile(r"[\x00-\x1f\x7f]")


def _decode(raw: bytes) -> str:
    return raw.decode("utf-8", "surrogateescape")


def _rename_source(inner: str, new_path: str) -> str | None:
    """The old name in git's rename line `inner`, given the new name.

    Git prints ``old => new`` or, with a common directory prefix,
    ``prefix/{old-rest => new-rest}``. Knowing the new name exactly (from the
    NUL-separated numstat) makes the split unambiguous whatever the names hold.
    """
    plain = f" => {new_path}"
    if inner.endswith(plain) and inner[: -len(plain)]:
        return inner[: -len(plain)]
    for cut in range(1, len(new_path)):
        if new_path[cut - 1] != "/":
            continue
        prefix, rest = new_path[:cut], new_path[cut:]
        head, tail = f"{prefix}{{", f" => {rest}}}"
        if inner.startswith(head) and inner.endswith(tail) and len(inner) > len(head) + len(tail):
            return prefix + inner[len(head): -len(tail)]
    return None


def parse_apply_report(out: bytes) -> list[FileChange]:
    """Read ``git apply --numstat --summary -z`` output.

    The numstat records end in NUL and carry exact names; the summary lines
    after them end in newline. A summary line that does not name a file the
    numstat named, or that git does not print, makes the report unreadable,
    and an unreadable report refuses the series.
    """
    cut = out.rfind(b"\0")
    numstat, summary = (out[: cut + 1], out[cut + 1:]) if cut >= 0 else (b"", out)
    records: list[dict] = []
    for raw in numstat.split(b"\0")[:-1]:
        parts = raw.split(b"\t", 2)
        if len(parts) != 3:
            raise PatchUnreadable("git's numstat has a record without three fields")
        added, deleted, name = parts
        path = _decode(name)
        if not path or _CONTROL_IN_PATH.search(path):
            raise PatchUnreadable(f"a path with a control character: {path!r}")
        binary = added == b"-" and deleted == b"-"
        if not binary and not (added.isdigit() and deleted.isdigit()):
            raise PatchUnreadable("git's numstat has a count that is not a number")
        records.append({"path": path, "old_path": None, "binary": binary,
                        "added": None if binary else int(added),
                        "deleted": None if binary else int(deleted),
                        "old_mode": None, "new_mode": None, "change": "modify"})

    def first(path: str, *, unchanged: bool = False, no_mode: bool = False) -> dict:
        for rec in records:
            if rec["path"] != path:
                continue
            if unchanged and rec["change"] != "modify":
                continue
            if no_mode and (rec["old_mode"] or rec["new_mode"]):
                continue
            return rec
        raise PatchUnreadable(f"git's summary names a file its numstat did not: {path!r}")

    last_moved: dict | None = None
    for line in _decode(summary).split("\n"):
        if not line:
            continue
        if m := _SUMMARY_CREATE.match(line):
            rec = first(m[3], unchanged=True)
            rec["change"] = "create" if m[1] == "create" else "delete"
            rec["new_mode" if m[1] == "create" else "old_mode"] = m[2]
            last_moved = None
        elif m := _SUMMARY_RENAME.match(line):
            for rec in records:
                if rec["change"] == "modify" and (old := _rename_source(m[2], rec["path"])):
                    rec["change"], rec["old_path"] = m[1], old
                    last_moved = rec
                    break
            else:
                raise PatchUnreadable(f"git's summary has a {m[1]} it does not explain: {line!r}")
        elif m := _SUMMARY_MODE.match(line):
            if m[3] is not None:
                rec = first(m[3], no_mode=True)
            elif last_moved is not None:
                rec = last_moved
            else:
                raise PatchUnreadable("a mode change that names no file")
            rec["old_mode"], rec["new_mode"] = m[1], m[2]
            last_moved = None
        elif m := _SUMMARY_REWRITE.match(line):
            first(m[1])
        else:
            raise PatchUnreadable(f"a summary line git does not print: {line!r}")
    return [FileChange(**rec) for rec in records]


def inspect(patch: bytes, *, bare_repo: Path, git: SafeGit | None = None) -> list[FileChange]:
    """Every file the series touches, in order, as git reads the patch.

    Run against the API's bare clone; nothing is applied and no tree is
    written. A change to a file that keeps its mode (a symlink pointed
    elsewhere, a submodule moved to another commit) shows no mode here:
    :func:`build_commits` reads those from the objects.
    """
    git = git or get_safe_git()
    try:
        out = run_checked(git, ["apply", "--numstat", "--summary", "-z", "-"],
                          git_dir=bare_repo, input=patch, timeout=LOCAL_TIMEOUT,
                          what="reading the patch")
    except GitFailed as exc:
        raise PatchUnreadable(str(exc)) from None
    return parse_apply_report(out)


def _is_git_name(component: str) -> bool:
    # Characters a case-insensitive or Unicode-normalising file system
    # ignores must not hide a `.git` (".GIT", ".g\u200cit"), and NTFS knows
    # `.git` by its short name too.
    folded = _without_ignorable(component).lower()
    return folded.startswith(".git") or folded.startswith("git~")


def _ignorable(ch: str) -> bool:
    # Every code point git's HFS+ check skips (U+200C-200F, U+202A-202E,
    # U+206A-206F, U+FEFF) is in category Cf; the rest of Cf is skipped too.
    return unicodedata.category(ch) == "Cf"


def _without_ignorable(component: str) -> str:
    return "".join(ch for ch in component if not _ignorable(ch))


def _ntfs_names(component: str, name: str, short: str | None) -> bool:
    """Whether NTFS opens ``component`` as ``.<name>``: git's
    ``is_ntfs_dot_generic`` (path.c), ported.

    ``.<name>`` in any case, the regular short name (the first six letters,
    ``~1`` to ``~4``) and the fall-back short name (``short`` and ``~<digits>``,
    eight characters in all), each followed by nothing but spaces and dots up
    to the end or a ``:`` (an alternate data stream).
    """
    def padding_from(at: int) -> bool:
        for ch in component[at:]:
            if ch == ":":
                return True
            if ch not in " .":
                return False
        return True

    if component[:1] == "." and component[1:1 + len(name)].lower() == name:
        return padding_from(1 + len(name))
    if (component[:6].lower() == name[:6] and component[6:7] == "~"
            and component[7:8] in ("1", "2", "3", "4")):
        return padding_from(8)
    if short is None:
        return False
    at, saw_tilde = 0, False
    while at < 8:
        if at >= len(component):
            return False
        ch = component[at]
        if saw_tilde:
            if ch not in "0123456789":
                return False
        elif ch == "~":
            at += 1
            if at >= len(component) or component[at] not in "123456789":
                return False
            saw_tilde = True
        elif at >= 6 or ord(ch) >= 0x80 or ch.lower() != short[at]:
            return False
        at += 1
    return padding_from(8)


def git_dotfile(component: str) -> str | None:
    """The file of :data:`GIT_CONFIG_FILES` git treats ``component`` as, or None.

    Git's own rule for which names are the same file on HFS+ (ignored code
    points, case) and NTFS (short names, trailing dots and spaces), applied to
    every one of those files and not only to the symlinks git refuses.
    """
    stripped = _without_ignorable(component)
    for name, (short, _why) in _DOTFILES.items():
        if stripped.lower() == f".{name}":
            return f".{name}"
        if any(_ntfs_names(form, name, short) for form in dict.fromkeys((component, stripped))):
            return f".{name}"
    return None


def _reasons(path: str, policy_extra: Sequence[str]) -> list[str]:
    reasons: list[str] = []
    parts = PurePosixPath(path).parts
    dotfile = git_dotfile(parts[-1] if parts else path)
    if dotfile is not None:
        why = _DOTFILES[dotfile[1:]][1]
        # Named only when the path spells it another way (".GITATT~1", case).
        reasons.append(why if parts and parts[-1] == dotfile else f"{dotfile}: {why}")
    elif any(_is_git_name(part) for part in parts):
        reasons.append("under a .git* name: git metadata or CI configuration")
    for glob in policy_extra:
        if PurePosixPath(path).full_match(glob):
            reasons.append(f"matches the policy's protected path {glob!r}")
    return reasons


def protected(changes: Iterable[FileChange], policy_extra: Sequence[str] = (),
              symlink_targets: Mapping[str, Sequence[tuple[int, str]]] | None = None,
              ) -> list[ProtectedItem]:
    """Which changed files a person must approve first, and why.

    Both names of a rename count: moving `.gitattributes` away changes what
    git does as much as editing it.
    """
    found: dict[str, list[str]] = {}
    for change in changes:
        for path in dict.fromkeys(p for p in (change.path, change.old_path) if p):
            reasons = found.setdefault(path, [])
            extra = _reasons(path, policy_extra)
            if change.symlink:
                extra.insert(0, "symlink (mode 120000)")
            if change.submodule:
                extra.insert(0, "submodule (mode 160000)")
            reasons.extend(r for r in extra if r not in reasons)
    targets = symlink_targets or {}
    return [ProtectedItem(path, tuple(reasons), tuple(targets.get(path, ())))
            for path, reasons in found.items() if reasons]


def approval_token(series_sha256: str, base_sha: str, items: Sequence[ProtectedItem]) -> str:
    """What a person's approval of ``items`` is recorded and passed back as.

    A sha256 over the series, the base commit it is applied to and the exact
    protected list shown (paths, reasons, every symlink target of every
    commit, in order): an approval counts for that list on that base and for
    nothing else. A different base, a policy that protects one more path or a
    symlink that points elsewhere in any commit is a list nobody has seen.
    """
    shown = {"v": 2, "series": series_sha256, "base": base_sha,
             "protected": [[i.path, list(i.reasons), [[n, t] for n, t in i.symlink_targets]]
                           for i in items]}
    canonical = json.dumps(shown, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


# ─── the series → commits ────────────────────────────────────────────


def split_series(data: bytes) -> list[bytes]:
    """The messages of a `git format-patch` series, in order."""
    if not data:
        return []
    starts = [m.start() for m in _MESSAGE_START.finditer(data)]
    if not starts or starts[0] != 0:
        raise PatchRefused("not `git format-patch` output")
    return [data[a:b] for a, b in zip(starts, [*starts[1:], len(data)], strict=True)]


_CONTROL_IN_TEXT = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
#: A whole line: these are trailers to git and to the forges, wherever they sit.
_TRAILER_LINE = re.compile(r"^.*\b(?:signed-off-by|co-authored-by|agent-run)\b.*(?:\n|$)",
                           re.I | re.M)
#: Words that act on an issue when a reference follows them, from each
#: system's documentation (checked 2026-12):
#:
#:   GitHub     close, closes, closed, fix, fixes, fixed, resolve, resolves,
#:              resolved
#:   GitLab     its default closing pattern: clos(e|es|ed|ing), fix(es|ed|ing),
#:              resolv(e|es|ed|ing), implement(s|ed|ing), with an optional
#:              ``issue``/``issues`` and a list of references joined by
#:              commas or ``and``; the same pattern takes a Jira key
#:              (``[A-Z][A-Z0-9_]+-\d+``), and GitLab's Jira integration
#:              closes that Jira issue on ``Resolves``/``Closes``/``Fixes``
#:   Linear     closing: close, closes, closed, closing, fix, fixes, fixed,
#:              fixing, resolve, resolves, resolved, resolving, complete,
#:              completes, completed, completing, implement, implements,
#:              implemented, implementing, ``linear issue``; non-closing (they
#:              link the issue and move it along): ref, refs, references,
#:              part of, contributes to, toward, towards
#:
#: The keywords match in any case and take an optional ``:``; a reference is
#: ``#N``, ``group/project#N``, ``!N``, ``GH-N``, a tracker key or a URL. A
#: tracker key is matched case-sensitively, as GitLab's Jira pattern
#: ``[A-Z][A-Z0-9_]+-[0-9]+`` is, so "fix utf-8" is prose; ``GH-N`` matches
#: in any case, as GitHub links it. A key that names
#: a standard (``UTF-8``, ``SHA-256``, ``ISO-8601``, :data:`_STANDARDS`) is
#: kept when it is all a keyword names: "Fix UTF-8 decoding" says what was
#: done. A list that names any other key goes whole.
_KEYWORD = (r"(?:clos(?:e|es|ed|ing)|fix(?:es|ed|ing)?|resolv(?:e|es|ed|ing)"
            r"|implement(?:s|ed|ing)?|complet(?:e|es|ed|ing)|linear\s+issue"
            r"|refs?|references|part\s+of|contributes\s+to|towards?)")
_REFERENCE = r"(?:(?:[\w.-]+/)*[\w.-]*[#!]\d+|GH-\d+|(?-i:[A-Z][A-Z0-9_]+-\d+)|https?://\S+)"
_CLOSING = re.compile(
    rf"\b{_KEYWORD}\b(?P<refs>\s*:?\s*(?:issues?\s+)?{_REFERENCE}"
    rf"(?:\s*,?\s*(?:and\s+)?{_REFERENCE})*)",
    re.I,
)
_ONE_REFERENCE = re.compile(_REFERENCE, re.I)
#: Names of standards that read like a tracker key.
_STANDARDS = re.compile(r"(?:UTF|UCS|SHA|ISO|IEC|RFC|CVE|CWE|PEP|ECMA|IEEE|ANSI|AES|TLS|SSL"
                        r"|HTTP)-\d+")


def _closing(m: re.Match[str]) -> str:
    named = _ONE_REFERENCE.findall(m["refs"])
    return m[0] if named and all(_STANDARDS.fullmatch(r) for r in named) else ""
#: [skip ci], [ci skip], [no ci], [skip actions], ***NO_CI***, skip-checks: true …
_SKIP_CI = re.compile(
    r"\[[^\[\]\n]{0,40}\bskip\b[^\[\]\n]{0,40}\]|\[\s*no[\s_-]*ci\s*\]"
    r"|\*{3}\s*no[\s_-]*ci\s*\*{3}|\bskip-checks\s*:\s*\S+",
    re.I,
)
#: Jira smart-commit commands (`#close`, `#time 2h`, `#comment`) act on an
#: issue named anywhere in the message.
_SMART_COMMIT = re.compile(r"(?<![\w&/])#[A-Za-z][\w-]*")


def clean_agent_text(text: str, *, limit: int = MAX_QUOTED) -> str:
    """The agent's words with nothing in them that acts on another system."""
    text = _CONTROL_IN_TEXT.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    # Until nothing changes: taking one keyword out must not join two halves
    # into another ("[sk[skip ci]ip ci]").
    for _ in range(20):
        before = text
        text = _TRAILER_LINE.sub("", text)
        text = _CLOSING.sub(_closing, text)
        text = _SKIP_CI.sub("", text)
        text = _SMART_COMMIT.sub("", text)
        if text == before:
            break
    else:
        return ""
    lines = [line.rstrip() for line in text.split("\n")]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def _quote(text: str) -> str:
    return "\n".join(f"> {line}" if line else ">" for line in text.split("\n"))


def compose_message(*, task_key: str, run_id: str, index: int, total: int,
                    agent_text: str, run_summary: str | None = None) -> str:
    """The commit message Celmis writes. The agent's text is only ever quoted."""
    _check_key(task_key)
    _check_run_id(run_id)
    lines = [f"{task_key}: agent change {index} of {total}", "",
             f"Written by a Celmis agent for {task_key}. The quoted text is the agent's",
             "own description of the change; Celmis has not checked it.", ""]
    described = clean_agent_text(agent_text)
    lines += [_quote(described) if described else "> (no description)", ""]
    if run_summary is not None:
        summary = clean_agent_text(run_summary)
        lines += ["The agent's summary of the run:", "",
                  _quote(summary) if summary else "> (no summary)", ""]
    lines.append(f"Agent-Run: {run_id}")
    return "\n".join(lines) + "\n"


def _agent_text(message: bytes) -> str:
    """Subject and body of one format-patch message, as the agent wrote them."""
    try:
        parsed = BytesParser(policy=email.policy.default).parsebytes(message)
        subject = " ".join(str(parsed.get("subject", "")).split())
        subject = re.sub(r"^\[PATCH[^\]]*\]\s*", "", subject)
        body = ""
        if not parsed.is_multipart():
            payload = parsed.get_payload(decode=True)
            if isinstance(payload, bytes):
                body = payload.decode("utf-8", "replace")
        for marker in ("\n---\n", "\ndiff --git "):
            if (at := ("\n" + body).find(marker)) >= 0:
                body = ("\n" + body)[:at]
        return f"{subject}\n\n{body.strip()}".strip()
    except Exception:  # noqa: BLE001 — a message we cannot read is described as nothing
        return ""


def _check_sha(sha: str, what: str) -> None:
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise PatchRefused(f"{what} is not a full commit id")


def _check_key(task_key: str) -> None:
    if not isinstance(task_key, str) or not _TASK_KEY.fullmatch(task_key):
        raise PatchRefused("a task key is letters, digits, '.', '_' and '-'")


def _check_run_id(run_id: str) -> None:
    if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
        raise PatchRefused("a run id is letters, digits, '.', '_', ':' and '-'")


def _bot_env(index_file: Path) -> dict[str, str]:
    return {
        "GIT_INDEX_FILE": str(index_file),
        "GIT_AUTHOR_NAME": AGENT_GIT_NAME, "GIT_AUTHOR_EMAIL": AGENT_GIT_EMAIL,
        "GIT_COMMITTER_NAME": AGENT_GIT_NAME, "GIT_COMMITTER_EMAIL": AGENT_GIT_EMAIL,
    }


_RAW = re.compile(r"^:(\d{6}) (\d{6}) ([0-9a-f]+) ([0-9a-f]+) ([A-Z])\d*$")


def _tree_changes(git: SafeGit, bare_repo: Path, old_tree: str,
                  new_tree: str) -> list[tuple[FileChange, str]]:
    """What changed between two trees, with each new blob's id, from the objects."""
    out = run_checked(git, ["diff-tree", "-r", "-z", "--no-renames", "--raw",
                            "--end-of-options", old_tree, new_tree],
                      git_dir=bare_repo, timeout=LOCAL_TIMEOUT, what="diff-tree")
    fields = out.split(b"\0")
    if fields and fields[-1] == b"":
        fields.pop()
    if len(fields) % 2:
        raise PatchUnreadable("diff-tree output does not pair up")
    changes: list[tuple[FileChange, str]] = []
    for meta, name in zip(fields[::2], fields[1::2], strict=True):
        m = _RAW.match(meta.decode("ascii", "replace"))
        if not m:
            raise PatchUnreadable("diff-tree printed a line it does not print")
        old_mode, new_mode, _old_sha, new_sha, status = m.groups()
        change = {"A": "create", "D": "delete"}.get(status, "modify")
        changes.append((FileChange(path=_decode(name), change=change,
                                   old_mode=None if old_mode == "000000" else old_mode,
                                   new_mode=None if new_mode == "000000" else new_mode),
                        new_sha))
    return changes


def build_commits(bare_repo: Path, base_sha: str, patch: PatchFile, data: bytes, *,
                  run_id: str, task_key: str, agent_summary: str,
                  policy_extra: Sequence[str] = (), approval: str | None = None,
                  git: SafeGit | None = None) -> list[str]:
    """One bot commit per message of the series, on ``base_sha``; their ids, in order.

    ``patch`` is the runner's report and ``data`` the uploaded series it
    names; the two must agree (hash and number of commits). The commits exist
    only as objects in ``bare_repo``: no ref is created or moved, so a refusal
    halfway leaves nothing anyone can see.

    ``approval`` is the :attr:`ProtectedChange.approval_token` of the list a
    person approved. It counts only if this series on this base yields that
    same list (:func:`approval_token`).
    """
    git = git or get_safe_git()
    _check_sha(base_sha, "the base")
    _check_key(task_key)
    _check_run_id(run_id)
    if len(data) > MAX_SERIES_BYTES:
        raise PatchRefused(f"the series is larger than {MAX_SERIES_BYTES} bytes")
    if hashlib.sha256(data).hexdigest() != patch.sha256:
        raise PatchRefused("the uploaded series is not the one the runner reported")
    messages = split_series(data)
    if len(messages) != patch.commits:
        raise PatchRefused(f"the runner reported {patch.commits} commits and the series "
                           f"holds {len(messages)}")
    if not messages:
        return []

    try:
        resolved = run_checked(git, ["rev-parse", "--verify", "--quiet", "--end-of-options",
                                     f"{base_sha}^{{commit}}"],
                               git_dir=bare_repo, timeout=LOCAL_TIMEOUT, what="finding the base")
    except GitFailed:
        resolved = b""
    if resolved.decode().strip() != base_sha:
        raise PatchRefused("the base commit is not in the API's clone")

    def refuse_unless_approved(items: list[ProtectedItem]) -> None:
        token = approval_token(patch.sha256, base_sha, items)
        if approval != token:
            raise ProtectedChange(items, token)

    read = inspect(data, bare_repo=bare_repo, git=git)
    try:
        built, written, targets = _apply_series(
            git, bare_repo, base_sha, messages,
            run_id=run_id, task_key=task_key, agent_summary=agent_summary)
    except PatchDoesNotApply:
        # A series git will not apply may still be one that touches protected
        # paths (git refuses a `.git/…` path outright); that is the refusal a
        # person needs to see.
        if early := protected(read, policy_extra):
            refuse_unless_approved(early)
        raise
    # Git's reading of the patch and the objects it wrote, together: a symlink
    # re-pointed or a submodule moved shows its mode only in the objects, and
    # the symlink target shown is the blob that would be pushed.
    if found := protected([*read, *written], policy_extra, targets):
        refuse_unless_approved(found)
    return built


def _apply_series(git: SafeGit, bare_repo: Path, base_sha: str, messages: list[bytes], *,
                  run_id: str, task_key: str, agent_summary: str,
                  ) -> tuple[list[str], list[FileChange], dict[str, list[tuple[int, str]]]]:
    """Apply each message to a temporary index and commit it. Objects only.

    The third value is every symlink target each commit writes, per path.
    """
    total = len(messages)
    built: list[str] = []
    written: list[FileChange] = []
    targets: dict[str, list[tuple[int, str]]] = {}
    parent = base_sha
    parent_tree = run_checked(git, ["rev-parse", "--verify", "--end-of-options",
                                    f"{base_sha}^{{tree}}"],
                              git_dir=bare_repo, timeout=LOCAL_TIMEOUT,
                              what="reading the base tree").decode().strip()
    with tempfile.TemporaryDirectory(prefix="celmis-index-") as scratch:
        env = _bot_env(Path(scratch) / "index")
        for index, message in enumerate(messages, start=1):
            run_checked(git, ["read-tree", "--end-of-options", parent], git_dir=bare_repo,
                        env_extra=env, timeout=LOCAL_TIMEOUT, what="read-tree")
            applied = git.run(["apply", "--cached", "--whitespace=nowarn", "-"],
                              git_dir=bare_repo, env_extra=env, input=message,
                              timeout=LOCAL_TIMEOUT)
            if applied.returncode != 0:
                raise PatchDoesNotApply(index, total, stderr_tail(applied.stderr))
            tree = run_checked(git, ["write-tree"], git_dir=bare_repo, env_extra=env,
                               timeout=LOCAL_TIMEOUT, what="write-tree").decode().strip()
            for change, blob in _tree_changes(git, bare_repo, parent_tree, tree):
                written.append(change)
                if change.new_mode == SYMLINK:
                    target = run_checked(git, ["cat-file", "blob", blob], git_dir=bare_repo,
                                         timeout=LOCAL_TIMEOUT, what="reading a symlink")
                    targets.setdefault(change.path, []).append(
                        (index, target[:500].decode("utf-8", "replace")))
            text = compose_message(task_key=task_key, run_id=run_id, index=index, total=total,
                                   agent_text=_agent_text(message),
                                   run_summary=agent_summary if index == total else None)
            commit = run_checked(git, ["commit-tree", "--no-gpg-sign", "-p", parent, "-F", "-",
                                       "--end-of-options", tree],
                                 git_dir=bare_repo, env_extra=env, input=text.encode(),
                                 timeout=LOCAL_TIMEOUT, what="commit-tree").decode().strip()
            _check_sha(commit, "commit-tree's answer")
            built.append(commit)
            parent, parent_tree = commit, tree
    return built, written, targets


# ─── a branch a developer pushed ─────────────────────────────────────


def pushed_changes(bare_repo: Path, base_sha: str, head_sha: str, *,
                   policy_extra: Sequence[str] = (), git: SafeGit | None = None,
                   ) -> tuple[list[FileChange], list[ProtectedItem]]:
    """What the commit a local run pushed changes, and which of those files a
    person must approve, read from the objects in ``bare_repo`` (the API's
    own clone, which fetched the branch).

    The contract of a local run (src/factory/protocol.py ``LocalResult``) is
    one commit per repository, whose only parent is the base: anything else
    is a :class:`PatchRefused`. So the tree diff of base..head is everything
    the branch carries, and no commit in between can hide a change from it.
    """
    git = git or get_safe_git()
    _check_sha(base_sha, "the base")
    _check_sha(head_sha, "the pushed head")

    def rev(spec: str) -> str | None:
        proc = git.run(["rev-parse", "--verify", "--quiet", "--end-of-options", spec],
                       git_dir=bare_repo, timeout=LOCAL_TIMEOUT)
        out = (proc.stdout or b"").decode("ascii", "replace").strip()
        return out if proc.returncode == 0 and out else None

    if rev(f"{head_sha}^{{commit}}") != head_sha:
        raise PatchRefused("the pushed head is not a commit in the API's clone")
    if rev(f"{head_sha}^1") != base_sha or rev(f"{head_sha}^2") is not None:
        raise PatchRefused("the pushed branch is not one commit on the base: a local run "
                           "pushes exactly one commit whose only parent is the base")
    old_tree, new_tree = rev(f"{base_sha}^{{tree}}"), rev(f"{head_sha}^{{tree}}")
    if not old_tree or not new_tree:
        raise PatchUnreadable("the trees of the pushed commit cannot be read")
    changes: list[FileChange] = []
    targets: dict[str, list[tuple[int, str]]] = {}
    for change, blob in _tree_changes(git, bare_repo, old_tree, new_tree):
        changes.append(change)
        if change.new_mode == SYMLINK:
            target = run_checked(git, ["cat-file", "blob", blob], git_dir=bare_repo,
                                 timeout=LOCAL_TIMEOUT, what="reading a symlink")
            targets.setdefault(change.path, []).append(
                (1, target[:500].decode("utf-8", "replace")))
    return changes, protected(changes, policy_extra, targets)


# ─── push ────────────────────────────────────────────────────────────


_REF_NAME = re.compile(r"[A-Za-z0-9._/-]{1,200}")


def _check_ref_name(name: str) -> None:
    """``git check-ref-format``'s rules, and a narrower alphabet.

    Only letters, digits, ``.``, ``_``, ``-`` and ``/`` (so no control
    character, space, ``~ ^ : ? * [ \\ @``), the whole string; no ``..``; no
    empty component (no leading, trailing or doubled ``/``); no component
    that starts with ``.`` or ends with ``.lock``; no trailing ``.``.
    """
    if not _REF_NAME.fullmatch(name):
        raise InvalidRef("a factory ref name is [A-Za-z0-9._/-], 1 to 200 of them")
    if ".." in name or "@{" in name or name.endswith("."):
        raise InvalidRef("not a valid git ref name")
    for part in name.split("/"):
        if not part or part.startswith(".") or part.endswith(".lock"):
            raise InvalidRef("not a valid git ref name")


def check_ref(ref: str, *, as_branch: bool = False) -> str:
    """The full ref name a factory push may write, or :class:`InvalidRef`.

    ``refs/celmis/<name>`` by default; ``celmis/<name>`` (a branch) only with
    ``as_branch``. ``<name>`` follows :func:`_check_ref_name`.
    """
    if not isinstance(ref, str):
        raise InvalidRef("a ref is a string")
    if as_branch:
        if not ref.startswith(BRANCH_PREFIX):
            raise InvalidRef(f"a factory branch is {BRANCH_PREFIX}…")
        _check_ref_name(ref[len(BRANCH_PREFIX):])
        return "refs/heads/" + ref
    if not ref.startswith(REF_NAMESPACE):
        raise InvalidRef(f"a factory push goes to {REF_NAMESPACE}… unless a branch is asked for")
    _check_ref_name(ref[len(REF_NAMESPACE):])
    return ref


def attempt_ref(task_key: str, attempt: int, *, as_branch: bool = False) -> str:
    """``refs/celmis/<key>-a<N>``, or the branch ``celmis/<key>-a<N>``."""
    _check_key(task_key)
    if not isinstance(attempt, int) or isinstance(attempt, bool) or not 1 <= attempt <= 9999:
        raise InvalidRef("an attempt is a number from 1")
    name = f"{task_key}-a{attempt}"
    ref = f"{BRANCH_PREFIX}{name}" if as_branch else f"{REF_NAMESPACE}{name}"
    check_ref(ref, as_branch=as_branch)
    return ref


def check_remote(url: str, *, schemes: frozenset[str] = PUSH_SCHEMES) -> str:
    """The transport of a push URL that carries no credential; else :class:`RemoteRefused`."""
    if (not isinstance(url, str) or not url or len(url) > 2000 or url.startswith("-")
            or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in url)):
        raise RemoteRefused("not a remote URL")
    try:
        return _check_remote(url, schemes)
    except RemoteRefused:
        raise
    except ValueError:
        # urlsplit's own refusals (a bracketed host that is not an IP
        # address, "ssh://[-oProxyCommand=x]/r") are a refusal here too.
        raise RemoteRefused("not a remote URL") from None


def _check_remote(url: str, schemes: frozenset[str]) -> str:
    scheme = "ssh" if "://" not in url else urlsplit(url).scheme.lower()
    if scheme not in schemes:
        raise RemoteRefused(f"a push over {scheme!r} is not accepted here")
    if scheme == "file":
        parts = urlsplit(url)
        if parts.netloc or not parts.path.startswith("/"):
            raise RemoteRefused("a file remote is file:///absolute/path")
    else:
        try:
            _remote_without_credentials(url)
        except ValueError as exc:
            raise RemoteRefused(str(exc)) from None
    if "://" in url:
        parts = urlsplit(url)
        if parts.query or parts.fragment or ("@" in parts.netloc and scheme != "ssh"):
            raise RemoteRefused("a remote URL carries no credentials, query or fragment")
    if scheme != "file":
        _check_no_option_in_remote(url)
    return scheme


def _check_no_option_in_remote(url: str) -> None:
    """No host or user name that a program on the way could read as an option.

    Git refuses these itself; this does not rely on it.
    """
    if "://" in url:
        parts = urlsplit(url)
        userhost = parts.netloc
        try:
            _ = parts.port  # urlsplit checks the port only when asked
        except ValueError:
            raise RemoteRefused("a remote URL's port is a number") from None
    else:
        userhost = url.partition(":")[0]
    # A program on the way may percent-decode a name ("%2DoProxyCommand"), so
    # none is taken; and a bracketed host is read without its brackets.
    if "%" in userhost:
        raise RemoteRefused("a remote's host and user are not percent-encoded")
    user, _, host = userhost.rpartition("@")
    host = host.lstrip("[")
    if not host or host.startswith("-") or user.startswith("-"):
        raise RemoteRefused("a remote's host and user never start with '-'")


#: What a host says when a token may not touch CI files, and what to do.
_WORKFLOW_SCOPE = re.compile(r"workflow.{0,80}without .?workflow.? scope|"
                             r"workflows? permission|`workflows` permission", re.I)
WORKFLOW_SCOPE_HINT = ("the git host refused to change a CI workflow file with this token: the "
                       "repository connection's token needs the Workflows permission (read and "
                       "write; a classic token's `workflow` scope). Add it, then try again")


def push_refusal(stdout: bytes | None, stderr: bytes | None,
                 secrets: Iterable[str | None] = ()) -> str:
    """Why a push failed, in the host's own words: the refused refs of
    ``--porcelain`` (``!\t<ref>\t[remote rejected] (reason)``) and the
    ``remote:`` lines, not git's closing "failed to push some refs"; with a
    hint when the host wants a token allowed to change CI workflows."""
    out = redact((stdout or b"").decode("utf-8", "replace"), secrets)
    err = redact((stderr or b"").decode("utf-8", "replace"), secrets)
    said = [line.split("\t")[-1].strip() for line in out.splitlines() if line.startswith("!")]
    said += [line.strip() for line in err.splitlines()
             if line.startswith("remote:") and line[7:].strip()]
    said += [line.strip() for line in err.splitlines()
             if line.startswith(("fatal:", "error:")) and "failed to push some refs" not in line]
    text = "; ".join(dict.fromkeys(said))[:600] or stderr_tail(stderr, secrets) or "no reason given"
    if _WORKFLOW_SCOPE.search(out + err):
        return f"{WORKFLOW_SCOPE_HINT} ({text})"[:900]
    return f"push failed: {text}"


def push_commits(bare_repo: Path, remote_url: str, ref: str, expected_sha: str,
                 token: str | None, *, username: str = "x-access-token",
                 as_branch: bool = False, schemes: frozenset[str] = PUSH_SCHEMES,
                 git: SafeGit | None = None) -> str:
    """Push ``expected_sha`` to ``ref`` on ``remote_url`` and prove it landed.

    Returns the full ref name. Force is used only under ``refs/celmis/``,
    where a retry replaces its own earlier push; a branch is never forced.
    ``username`` is the account name the provider expects with the token
    (the caller takes it from the same place the token comes from).
    """
    git = git or get_safe_git()
    full_ref = check_ref(ref, as_branch=as_branch)
    _check_sha(expected_sha, "the commit to push")
    scheme = check_remote(remote_url, schemes=schemes)
    if token and scheme == "ssh":
        raise RemoteRefused("a token is sent over https only")
    secrets = (token, username) if token else ()
    try:
        found = run_checked(git, ["rev-parse", "--verify", "--quiet", "--end-of-options",
                                  f"{expected_sha}^{{commit}}"],
                            git_dir=bare_repo, timeout=LOCAL_TIMEOUT, what="finding the commit")
    except GitFailed:
        raise PushFailed("the commit to push is not in the API's clone") from None
    if found.decode().strip() != expected_sha:
        raise PushFailed("the commit to push is not in the API's clone")

    cred = [*NETWORK_ARGS, *(CREDENTIAL_ARGS if token else ())]
    env = credential_env(username, token) if token else None
    force = "+" if full_ref.startswith(REF_NAMESPACE) else ""
    pushed = git.run([*cred, "push", "--porcelain", "--no-verify", "--recurse-submodules=no",
                      "--", remote_url, f"{force}{expected_sha}:{full_ref}"],
                     git_dir=bare_repo, env_extra=env, timeout=NETWORK_TIMEOUT)
    if pushed.returncode != 0:
        raise PushFailed(push_refusal(pushed.stdout, pushed.stderr, secrets))
    try:
        listed = run_checked(git, [*cred, "ls-remote", "--", remote_url, full_ref],
                             git_dir=bare_repo, env_extra=env, timeout=NETWORK_TIMEOUT,
                             what="ls-remote", secrets=secrets)
    except GitFailed as exc:
        raise PushFailed(redact(str(exc), secrets)) from None

    remote_sha = None
    for line in listed.decode("utf-8", "replace").splitlines():
        sha, _, name = line.partition("\t")
        if name.strip() == full_ref:
            remote_sha = sha.strip()
    if remote_sha != expected_sha:
        raise PushNotVerified(f"{full_ref} on the remote is {remote_sha or 'missing'}, "
                              f"not {expected_sha}")
    return full_ref


__all__ = [
    "GITLINK",
    "GIT_CONFIG_FILES",
    "MAX_SERIES_BYTES",
    "PUSH_SCHEMES",
    "REF_NAMESPACE",
    "SYMLINK",
    "FileChange",
    "InvalidRef",
    "PatchDoesNotApply",
    "PatchRefused",
    "PatchUnreadable",
    "ProtectedChange",
    "ProtectedItem",
    "PushFailed",
    "push_refusal",
    "PushNotVerified",
    "RemoteRefused",
    "approval_token",
    "attempt_ref",
    "build_commits",
    "check_ref",
    "check_remote",
    "clean_agent_text",
    "compose_message",
    "git_dotfile",
    "inspect",
    "parse_apply_report",
    "protected",
    "push_commits",
    "pushed_changes",
    "split_series",
]
