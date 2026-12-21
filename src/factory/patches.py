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
``.gitattributes``, ``.lfsconfig``, anything under a ``.git*`` name, and the
workspace policy's own globs (§9.4). Such a series goes no further unless a
person approved that exact series (its sha256).

NO WORKING TREE. :func:`build_commits` applies each patch to a temporary index
(``read-tree``, ``apply --cached``, ``write-tree``, ``commit-tree``) in a bare
clone the API owns. Nothing is checked out, so no filter, smudge or LFS hook
in the repository has a file to run on, and the modes and symlink targets the
protected check sees are read back from the objects git wrote: what will be
pushed, not what a parser of the patch text thought it said.

CELMIS WRITES THE COMMIT. Author and committer are the bot
(``src.agent.workspace.AGENT_GIT_NAME``/``AGENT_GIT_EMAIL``), the subject is
fixed, the agent's own words are quoted in the body with the keywords that act
on other systems taken out (``Fixes #N`` and its relatives, ``[skip ci]`` and
its relatives, ``Signed-off-by``, ``Co-authored-by``, Jira smart-commit
``#commands``), and the last line is the trailer ``Agent-Run: <id>``.

PUSH TO A REF NOTHING BUILDS. :func:`push_commits` pushes to
``refs/celmis/<key>-a<N>`` by default, a namespace outside the branches CI
reacts to, so that a person reviews the diff in Celmis before any CI with
secrets sees it (§17.9 item 1). A ``celmis/<key>-a<N>`` branch is pushed only
when the caller asks for one. The token reaches git through a credential
helper reading the environment, never argv and never the URL, and the push is
believed only after ``ls-remote`` shows the ref at the expected commit.

Every git call goes through :mod:`src.factory.gitops`.
"""

from __future__ import annotations

import email.policy
import hashlib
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
    GitFailed,
    SafeGit,
    credential_env,
    get_safe_git,
    redact,
    run_checked,
)
from src.factory.protocol import (
    BRANCH_PREFIX,
    PatchFile,
    _remote_without_credentials,
    _valid_branch,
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
#: Files git itself reads as configuration from the tree.
GIT_CONFIG_FILES: frozenset[str] = frozenset({".gitmodules", ".gitattributes", ".lfsconfig"})

_SHA = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_TASK_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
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
    """The series touches protected paths and nobody approved this series."""

    def __init__(self, items: Sequence[ProtectedItem]) -> None:
        listed = "; ".join(f"{i.path}: {', '.join(i.reasons)}" for i in items)
        super().__init__(f"the series changes protected paths and needs a person's approval: {listed}")
        self.items = list(items)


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
    #: For a symlink: where it points, read from the blob git wrote.
    symlink_target: str | None = None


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
    folded = "".join(ch for ch in component if not _ignorable(ch)).lower()
    return folded.startswith(".git") or folded.startswith("git~")


def _ignorable(ch: str) -> bool:
    return unicodedata.category(ch) == "Cf"


def _reasons(path: str, policy_extra: Sequence[str]) -> list[str]:
    reasons: list[str] = []
    parts = PurePosixPath(path).parts
    name = "".join(ch for ch in (parts[-1] if parts else path) if not _ignorable(ch)).lower()
    if name in GIT_CONFIG_FILES:
        reasons.append(f"{name}: git reads it as configuration")
    elif any(_is_git_name(part) for part in parts):
        reasons.append("under a .git* name: git metadata or CI configuration")
    for glob in policy_extra:
        if PurePosixPath(path).full_match(glob):
            reasons.append(f"matches the policy's protected path {glob!r}")
    return reasons


def protected(changes: Iterable[FileChange], policy_extra: Sequence[str] = (),
              symlink_targets: Mapping[str, str] | None = None) -> list[ProtectedItem]:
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
    return [ProtectedItem(path, tuple(reasons), targets.get(path))
            for path, reasons in found.items() if reasons]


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
#: GitHub's and GitLab's closing keywords, with any of the references they take.
_CLOSING = re.compile(
    r"\b(?:clos(?:e|es|ed|ing)|fix(?:es|ed|ing)?|resolv(?:e|es|ed|ing)|implement(?:s|ed|ing)?)\b"
    r"\s*:?\s*(?:(?:[\w.-]+/)*[\w.-]*[#!]\d+|GH-\d+|https?://\S+)",
    re.I,
)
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
        text = _CLOSING.sub("", text)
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
    if not isinstance(sha, str) or not _SHA.match(sha):
        raise PatchRefused(f"{what} is not a full commit id")


def _check_key(task_key: str) -> None:
    if not isinstance(task_key, str) or not _TASK_KEY.match(task_key):
        raise PatchRefused("a task key is letters, digits, '.', '_' and '-'")


def _check_run_id(run_id: str) -> None:
    if not isinstance(run_id, str) or not _RUN_ID.match(run_id):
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
                  policy_extra: Sequence[str] = (), approved_sha256: str | None = None,
                  git: SafeGit | None = None) -> list[str]:
    """One bot commit per message of the series, on ``base_sha``; their ids, in order.

    ``patch`` is the runner's report and ``data`` the uploaded series it
    names; the two must agree (hash and number of commits). The commits exist
    only as objects in ``bare_repo``: no ref is created or moved, so a refusal
    halfway leaves nothing anyone can see.

    ``approved_sha256`` is the series a person approved after seeing its
    protected changes. It counts only if it is this series.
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

    approved = approved_sha256 is not None and approved_sha256 == patch.sha256
    read = inspect(data, bare_repo=bare_repo, git=git)
    try:
        built, written, targets = _apply_series(
            git, bare_repo, base_sha, messages,
            run_id=run_id, task_key=task_key, agent_summary=agent_summary)
    except PatchDoesNotApply:
        # A series git will not apply may still be one that touches protected
        # paths (git refuses a `.git/…` path outright); that is the refusal a
        # person needs to see.
        if not approved and (early := protected(read, policy_extra)):
            raise ProtectedChange(early) from None
        raise
    # Git's reading of the patch and the objects it wrote, together: a symlink
    # re-pointed or a submodule moved shows its mode only in the objects, and
    # the symlink target shown is the blob that would be pushed.
    found = protected([*read, *written], policy_extra, targets)
    if found and not approved:
        raise ProtectedChange(found)
    return built


def _apply_series(git: SafeGit, bare_repo: Path, base_sha: str, messages: list[bytes], *,
                  run_id: str, task_key: str, agent_summary: str,
                  ) -> tuple[list[str], list[FileChange], dict[str, str]]:
    """Apply each message to a temporary index and commit it. Objects only."""
    total = len(messages)
    built: list[str] = []
    written: list[FileChange] = []
    targets: dict[str, str] = {}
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
                detail = (applied.stderr or b"").decode("utf-8", "replace").strip()
                raise PatchDoesNotApply(index, total, redact(detail[-600:]))
            tree = run_checked(git, ["write-tree"], git_dir=bare_repo, env_extra=env,
                               timeout=LOCAL_TIMEOUT, what="write-tree").decode().strip()
            for change, blob in _tree_changes(git, bare_repo, parent_tree, tree):
                written.append(change)
                if change.new_mode == SYMLINK:
                    target = run_checked(git, ["cat-file", "blob", blob], git_dir=bare_repo,
                                         timeout=LOCAL_TIMEOUT, what="reading a symlink")
                    targets[change.path] = target[:500].decode("utf-8", "replace")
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


# ─── push ────────────────────────────────────────────────────────────


def check_ref(ref: str, *, as_branch: bool = False) -> str:
    """The full ref name a factory push may write, or :class:`InvalidRef`.

    ``refs/celmis/<name>`` by default; ``celmis/<name>`` (a branch) only with
    ``as_branch``. ``<name>`` follows the branch rules of the runner protocol.
    """
    if not isinstance(ref, str):
        raise InvalidRef("a ref is a string")
    try:
        if as_branch:
            if not ref.startswith(BRANCH_PREFIX):
                raise InvalidRef(f"a factory branch is {BRANCH_PREFIX}…")
            return "refs/heads/" + _valid_branch(ref)
        if not ref.startswith(REF_NAMESPACE):
            raise InvalidRef(f"a factory push goes to {REF_NAMESPACE}… unless a branch is asked for")
        _valid_branch(BRANCH_PREFIX + ref[len(REF_NAMESPACE):])
        return ref
    except InvalidRef:
        raise
    except ValueError as exc:
        raise InvalidRef(str(exc)) from None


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
    return scheme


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

    cred = list(CREDENTIAL_ARGS) if token else []
    env = credential_env(username, token) if token else None
    force = "+" if full_ref.startswith(REF_NAMESPACE) else ""
    try:
        run_checked(git, [*cred, "push", "--porcelain", "--no-verify", "--recurse-submodules=no",
                          "--", remote_url, f"{force}{expected_sha}:{full_ref}"],
                    git_dir=bare_repo, env_extra=env, timeout=NETWORK_TIMEOUT,
                    what="push", secrets=secrets)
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
    "PushNotVerified",
    "RemoteRefused",
    "attempt_ref",
    "build_commits",
    "check_ref",
    "check_remote",
    "clean_agent_text",
    "compose_message",
    "inspect",
    "parse_apply_report",
    "protected",
    "push_commits",
    "split_series",
]
