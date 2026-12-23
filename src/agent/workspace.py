"""Per-session agent workspace — an isolated clone the agent may freely edit.

Deliberately NOT the shared clone in `repos_dir`: that one is chmod'd
read-only after every sync and `git reset --hard`-ed on every pull, so any
agent work there would be destroyed (and the agent would fight the indexer).

Every function here is synchronous git/subprocess work — callers run them via
`asyncio.to_thread` so the single uvicorn event loop never stalls.

Credential hygiene: the clone URL carries the workspace git token, so right
after cloning we reset `origin` to the clean URL. That keeps the token out of
`.git/config` — the agent's Read tool can see every file in its workspace.

For the one `git push` it is passed through a credential helper reading the
environment, and the URL git is handed carries no credential at all. It used
to be pushed as part of the URL argument, which put it in `ps auxww` for the
duration of the push; this paragraph claimed an askpass delivered it, and no
askpass in this repository delivers anything — `GIT_ASKPASS: "echo"` here and
in clone.py suppresses a prompt, it does not answer one. The wrong half of a
sentence like that is the dangerous half: it tells an auditor where not to
look.
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

# Runner-invoked git never runs a program the repository names. The agent can
# Write anywhere in its workspace, `.git` included: hooks, and the keys of
# `.git/config` that name a program (core.fsmonitor on every status, a gpg
# program on commit, an external diff), are switched off on the command line,
# which outranks the repository's config (src/repos/safe_git.py). The config
# itself is put back before every command that runs after the agent did
# (`_trusted_git`): a key that redirects the push (url.*.insteadOf, a proxy,
# a credential helper) cannot be switched off one by one.
def _git_base() -> list[str]:
    from src.repos.safe_git import PROGRAMS_OFF

    cmd = ["git"]
    for item in PROGRAMS_OFF:
        cmd += ["-c", item]
    return cmd


_GIT_BASE = _git_base()

#: `.git/config` for a workspace whose own was not recorded when it was made.
_DEFAULT_GIT_CONFIG = (b"[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n"
                       b"\tbare = false\n\tlogallrefupdates = true\n")

#: Files in a git directory that hand git ANOTHER repository's config, objects
#: or refs. The session never makes any of them.
_FOREIGN_GIT_POINTERS = ("commondir", "objects/info/alternates",
                         "objects/info/http-alternates")

#: Hand git the credential without putting it in argv.
#:
#: THE EMPTY VALUE FIRST IS LOAD-BEARING. `-c credential.helper=<x>` APPENDS to
#: the helper list; it does not replace it. A helper configured in the
#: environment — osxkeychain on a developer machine, a store helper baked into
#: an image — is asked first and can hand git a different account's
#: credential. The result reads as a permissions problem
#: (`remote: Permission to … denied to <someone>`) on an account with full
#: rights, which is a diagnosis that costs hours. An empty value resets the
#: list, so ours is the only one asked.
_PUSH_CREDENTIAL = [
    "-c", "credential.helper=",
    "-c", ('credential.helper=!f() { echo "username=$CELMIS_GIT_USER"; '
           'echo "password=$CELMIS_GIT_PW"; }; f'),
]

#: `https://user:secret@host/path` → its three parts, or None when there are
#: no credentials in it.
_CRED_IN_URL = re.compile(r"^(?P<scheme>https?://)(?P<user>[^:@/]+):(?P<secret>[^@]+)@(?P<rest>.+)$")


def _split_credential(url: str) -> tuple[str, str, str] | None:
    """(url without credentials, username, secret).

    The secret is percent-decoded: `push_url` builds with `quote(token,
    safe="")`, and a helper must emit the raw value.
    """
    from urllib.parse import unquote

    m = _CRED_IN_URL.match(url or "")
    if not m:
        return None
    return (f"{m['scheme']}{m['rest']}", unquote(m["user"]), unquote(m["secret"]))


#: The bot identity every agent commit carries. The Software Factory commits
#: under the same name (src/factory/patches.py), so both kinds of agent commit
#: read the same in a repository's history.
AGENT_GIT_NAME = "Celmis Agent"
AGENT_GIT_EMAIL = "agent@celmis.local"
_AGENT_GIT_USER = ["-c", f"user.name={AGENT_GIT_NAME}", "-c", f"user.email={AGENT_GIT_EMAIL}"]

#: A clone or a push never reads a local path as a remote. A session's address
#: is built from the parsed repository (an https URL on the provider), so a
#: local path here could only come from somewhere it should not, and git would
#: read it as a repository: another tenant's clone lives under repos_dir.
_NO_LOCAL_REMOTE = ["-c", "protocol.file.allow=never"]


def agent_workspaces_root() -> Path:
    from src.config import get_settings
    return get_settings().workspace_dir / "agent_workspaces"


@dataclass
class RepoCheckout:
    """One clone inside a session workspace."""

    slug: str
    path: Path
    clean_url: str       # origin URL without credentials
    push_url: str        # authenticated URL — used ONLY at push time
    default_branch: str
    #: Self-hosted GitLab root this repo lives on (None otherwise): its
    #: address is re-checked and pinned, and its CA bundle applied, at push.
    gitlab_base: str | None = None
    #: An archive upload: a local snapshot with no remote. Edits stay in the
    #: workspace — nothing is pushed and no PR/MR is opened for it.
    read_only: bool = False
    #: `.git/config` as the session made it, before the agent ran: what is
    #: put back before the runner's own git commands (`_trusted_git`).
    git_config: bytes | None = None


@dataclass
class AgentWorkspace:
    session_id: str
    repo_dir: Path       # the FIRST clone — every existing caller reads this
    home_dir: Path       # per-session HOME/CLAUDE_CONFIG_DIR (state isolation)
    clean_url: str       # first repo's origin URL without credentials
    push_url: str        # first repo's authenticated URL
    default_branch: str  # first repo's default branch
    #: The registered slug of the first repo.
    #:
    #: Needed because `repo_dir.name` is not it. A single-repo session clones
    #: into `<session>/repo`, so deriving the slug from the directory name
    #: reported EVERY single-repo push as `repo_slug: "repo"` — in the session
    #: result, in the `pushes` list the UI renders, and in the push
    #: notification. Observed on production on all three of a day's sessions.
    #: The multi-repo path never had the bug: it clones into `repos/<slug>/`
    #: and passes the slug explicitly, which is why one shape worked and the
    #: other, the common one, did not.
    repo_slug: str = ""
    #: The first repo is an archive upload (see `RepoCheckout.read_only`).
    read_only: bool = False
    #: Every clone, in pick order. A single-repo session derives it from the
    #: fields above so the push loop has exactly one shape to handle.
    repos: list[RepoCheckout] = field(default_factory=list)
    #: The agent's cwd AND the sandbox boundary: `repo_dir` for one repo, the
    #: shared parent for several. Never the session root — `home_dir` lives
    #: there, and widening the boundary to reach it would hand the agent the
    #: CLI's own state directory.
    root_dir: Path | None = None
    #: See RepoCheckout.gitlab_base — first repo's.
    gitlab_base: str | None = None
    #: See RepoCheckout.git_config — first repo's.
    git_config: bytes | None = None

    def __post_init__(self) -> None:
        if not self.repos:
            self.repos = [RepoCheckout(
                slug=self.repo_slug or self.repo_dir.name, path=self.repo_dir,
                clean_url=self.clean_url, push_url=self.push_url,
                default_branch=self.default_branch, gitlab_base=self.gitlab_base,
                read_only=self.read_only, git_config=self.git_config,
            )]
        if self.root_dir is None:
            self.root_dir = self.repo_dir


def _instance_args(gitlab_base: str | None) -> list[str]:
    """`-c` args pinning a self-hosted GitLab's validated address and adding
    the operator CA bundle. Empty for anything else. Not secrets."""
    if not gitlab_base:
        return []
    from src.sync.gitlab_instance import instance_of

    args: list[str] = []
    for key, value in instance_of(gitlab_base).git_config():
        args += ["-c", f"{key}={value}"]
    return args


def _gitlab_target(repo_url: str, workspace_id: str):
    """(ParsedRepo, instance) for a GitLab repo of this workspace, else None.

    `gitlab:group/proj` and a URL on the workspace's self-hosted instance both
    resolve against the instance its OWN GitLab connection names — never
    another workspace's.
    """
    from src.sync.git_providers import GitProvider, detect_provider, parse_repo_url
    from src.sync.gitlab_instance import instance_for_workspace

    if detect_provider(repo_url) in (GitProvider.GITHUB, GitProvider.BITBUCKET):
        return None
    inst = instance_for_workspace(workspace_id)
    parsed = parse_repo_url(repo_url,
                            gitlab_base_url=None if inst.is_default else inst.base_url)
    if parsed.provider != GitProvider.GITLAB:
        return None
    return parsed, inst


def _run(cmd: list[str], cwd: Path, timeout: int = 300,
         env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """Run git with a minimal environment.

    `env_extra` exists for the push credential and nothing else: it is read by
    the helper in `_PUSH_CREDENTIAL` and never appears in `cmd`, so it stays
    out of `ps` and out of the redacted error below.
    """
    from src.sync.git_providers import strip_credentials
    env = {"GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "echo",
           "PATH": "/usr/bin:/bin:/usr/local/bin",
           # No system or user config either: only the command line and the
           # repository's own, which `_trusted_git` puts back.
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
           "HOME": "/nonexistent"}
    env.update(env_extra or {})
    proc = subprocess.run(
        cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout,
        env=env,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"git failed ({strip_credentials(' '.join(cmd))}): "
            f"{strip_credentials(proc.stderr.strip()[:500])}"
        )
    return proc


def _git_config_of(repo_dir: Path) -> bytes:
    """The workspace's `.git/config` as the session made it."""
    return (repo_dir / ".git" / "config").read_bytes()


def _trusted_git(repo: RepoCheckout) -> list[str]:
    """`git` for a runner command in ``repo`` AFTER the agent ran there.

    The git directory must still be the session's own directory (not a link,
    not a `.git` file naming another repository's), with nothing in it that
    borrows another repository's config, objects or refs; its config is put
    back as the session made it. Then git is given that directory and the
    tree explicitly, so nothing is discovered. Raises RuntimeError otherwise:
    nothing is committed or pushed from a tree whose git was swapped.
    """
    gitdir = repo.path / ".git"
    if gitdir.is_symlink() or not gitdir.is_dir():
        raise RuntimeError(f"{repo.slug}: the workspace's git directory was replaced")
    for name in _FOREIGN_GIT_POINTERS:
        pointer = gitdir / name
        if pointer.is_symlink() or pointer.exists():
            raise RuntimeError(f"{repo.slug}: the workspace's git directory points elsewhere")
    config = gitdir / "config"
    if config.is_symlink() or (config.exists() and not config.is_file()):
        raise RuntimeError(f"{repo.slug}: the workspace's git config was replaced")
    recorded = getattr(repo, "git_config", None)
    config.write_bytes(recorded if recorded is not None else _DEFAULT_GIT_CONFIG)
    return _GIT_BASE + [f"--git-dir={gitdir}", f"--work-tree={repo.path}"]


#: Largest unpacked archive a session will copy into its workspace. Every
#: session gets its own copy (the agent edits files), so this is per session.
#: `CELMIS_AGENT_UPLOAD_COPY_MAX_BYTES` overrides it.
DEFAULT_UPLOAD_COPY_MAX_BYTES = 512 * 1024 * 1024


def _upload_copy_limit() -> int:
    try:
        return max(1, int(os.environ.get("CELMIS_AGENT_UPLOAD_COPY_MAX_BYTES",
                                         DEFAULT_UPLOAD_COPY_MAX_BYTES)))
    except ValueError:
        return DEFAULT_UPLOAD_COPY_MAX_BYTES


def _tree_bytes(path: Path, limit: int) -> int:
    """Total file size under `path`, stopping as soon as it passes `limit`."""
    total = 0
    for dirpath, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(dirpath, name)).st_size
            except OSError:
                continue
            if total > limit:
                return total
    return total


def _is_upload_url(repo_url: str) -> bool:
    return repo_url.startswith("upload:")


def _prepare_upload_workspace(session_id: str, repo_url: str) -> AgentWorkspace:
    """Copy an unpacked archive upload into the session as a local git repo.

    There is no remote, so there is nothing to clone. The unpacked tree under
    `repos_dir/<slug>` is copied (a real copy, not links: the agent edits
    files and must never write through to the shared tree) and given a fresh
    `git init` with one commit, "uploaded archive <sha[:12]>". That keeps
    everything that asks git about the tree — status, diff of the agent's
    changes, the commit message's file list — working unchanged, and the
    commit is the baseline the diff is taken against. The result is read-only
    as far as any remote goes: see `RepoCheckout.read_only`.
    """
    from src.config import get_settings
    from src.repos.upload import is_checked_out, upload_revision

    slug = repo_url.split(":", 1)[1]
    source = get_settings().repo_path(slug)
    revision = upload_revision(slug)
    if revision is None or not is_checked_out(source):
        raise RuntimeError(
            f"The uploaded repository {slug!r} has no unpacked files on this "
            "server — upload the archive again.")
    limit = _upload_copy_limit()
    if _tree_bytes(source, limit) > limit:
        raise RuntimeError(
            f"The uploaded repository {slug!r} is larger than "
            f"{limit // 1024 // 1024} MB, the most an agent session copies. "
            "Upload a smaller archive.")

    root = agent_workspaces_root() / session_id
    repo_dir = root / "repo"
    home_dir = root / "home"
    home_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    repo_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, repo_dir, symlinks=True,
                    ignore=shutil.ignore_patterns(".git"))

    _run(_GIT_BASE + ["init", "-q", "-b", "main"], cwd=repo_dir)
    _run(_GIT_BASE + ["add", "-A"], cwd=repo_dir)
    _run(_GIT_BASE + _AGENT_GIT_USER
         + ["commit", "-q", "--allow-empty", "-m", f"uploaded archive {revision[:12]}"],
         cwd=repo_dir)
    _run(_GIT_BASE + ["checkout", "-q", "-b", f"celmis-agent/{session_id[:8]}"],
         cwd=repo_dir)
    logger.info("agent_workspace_ready session=%s repo=%s upload=%s",
                session_id, slug, revision[:12])
    return AgentWorkspace(
        session_id=session_id, repo_dir=repo_dir, home_dir=home_dir,
        clean_url=repo_url, push_url=repo_url, default_branch="main",
        repo_slug=slug, read_only=True, git_config=_git_config_of(repo_dir),
    )


def _clone_address(parsed) -> str:
    """The provider's https URL for a GitHub or Bitbucket repository: the only
    address a session clones it from (tests that clone a local bare repository
    replace this, and lift `_NO_LOCAL_REMOTE`, for themselves)."""
    from src.sync.git_providers import build_clone_url

    return build_clone_url(parsed)


def prepare_workspace(
    session_id: str, repo_url: str, workspace_id: str,
    branch: str | None = None,
) -> AgentWorkspace:
    """Fresh clone under agent_workspaces/{session_id}/repo + a private HOME.

    `branch` — the repo's configured branch (None → provider default). A
    branch that no longer exists must not kill the session, so a failed
    targeted clone falls back to the default branch.

    Blocking (5-60s) — call via asyncio.to_thread.
    """
    if _is_upload_url(repo_url):
        return _prepare_upload_workspace(session_id, repo_url)

    from src.credentials import resolve_git_credential
    from src.sync.git_providers import (
        NotARemoteRepository,
        build_authenticated_url,
        build_clone_url,
        check_remote_identifier,
        parse_repo_url,
    )

    try:
        check_remote_identifier(repo_url)
    except NotARemoteRepository as exc:
        raise RuntimeError(f"This repository has no usable address: {exc}") from None
    gitlab_base: str | None = None
    clone_cred: dict[str, str] | None = None
    gl = _gitlab_target(repo_url, workspace_id)
    if gl is not None:
        from src.http import allowed_hosts
        from src.security.egress import assert_url_allowed

        parsed, inst = gl
        gitlab_base = None if inst.is_default else inst.base_url
        # The clone/origin URL of a GitLab repo is the instance's https URL —
        # a `gitlab:` registration is not something git can fetch.
        repo_url = build_clone_url(parsed, gitlab_base_url=inst.base_url)
        assert_url_allowed(repo_url, allowed_hosts(() if inst.is_default else (inst.host,)))
    else:
        parsed = parse_repo_url(repo_url)
        # Never the stored string itself: what git clones is the provider's
        # https URL for this owner/name, whatever the registration said.
        repo_url = _clone_address(parsed)
    creds = resolve_git_credential(
        parsed.provider.value, workspace_id=workspace_id,
    )
    if creds is None:
        push_url = repo_url
    else:
        # Auth shape depends on the token type — see credentials/git_auth.py.
        from src.credentials.git_auth import describe_auth, git_auth_kwargs
        kw = git_auth_kwargs(parsed.provider.value, creds.secret, creds.metadata)
        # Log the CHOSEN shape (never the secret): when a clone 403s, this is
        # the difference between "wrong auth style" and "token lacks access".
        logger.info("agent_clone_auth session=%s repo=%s auth=%s meta_keys=%s",
                    session_id, parsed.slug,
                    describe_auth(parsed.provider.value, creds.secret, creds.metadata),
                    sorted((creds.metadata or {}).keys()))
        push_url = (
            build_authenticated_url(parsed, username=kw["username"],
                                    password=kw["password"])
            if "username" in kw
            else build_authenticated_url(parsed, token=kw["api_token"],
                                         gitlab_base_url=gitlab_base)
        )
        if gl is not None:
            split = _split_credential(push_url)
            if split is not None:
                clone_cred = {"CELMIS_GIT_USER": split[1], "CELMIS_GIT_PW": split[2]}
    clean_url = repo_url

    root = agent_workspaces_root() / session_id
    repo_dir = root / "repo"
    home_dir = root / "home"
    home_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    repo_dir.parent.mkdir(parents=True, exist_ok=True)

    # depth 50 keeps clones fast; full blobs (no blob:none) so the agent's
    # file reads never trigger lazy network fetches mid-session.
    # GitLab: the plain URL plus the env credential helper, so the token is
    # never in argv (ps) — and the instance's address pin / CA bundle.
    if clone_cred is not None:
        base_clone = (_GIT_BASE + _NO_LOCAL_REMOTE + _PUSH_CREDENTIAL
                      + _instance_args(gitlab_base) + ["clone", "--depth", "50"])
        clone_from = clean_url
    else:
        base_clone = (_GIT_BASE + _NO_LOCAL_REMOTE + _instance_args(gitlab_base)
                      + ["clone", "--depth", "50"])
        clone_from = push_url
    wanted = (branch or "").strip()
    try:
        _run(
            base_clone + (["--branch", wanted] if wanted else [])
            + ["--", clone_from, str(repo_dir)],
            cwd=root, timeout=600, env_extra=clone_cred,
        )
    except RuntimeError:
        if not wanted:
            raise
        # Configured branch is gone (renamed/deleted) — don't fail the whole
        # session over it; clone the default branch and say so in the log.
        logger.warning(
            "agent_clone_branch_missing session=%s repo=%s branch=%s "
            "— falling back to the default branch",
            session_id, parsed.slug, wanted,
        )
        shutil.rmtree(repo_dir, ignore_errors=True)
        _run(base_clone + ["--", clone_from, str(repo_dir)], cwd=root, timeout=600,
             env_extra=clone_cred)
    # Immediately scrub the credentialed URL out of .git/config.
    _run(_GIT_BASE + ["remote", "set-url", "origin", clean_url], cwd=repo_dir)

    head = _run(_GIT_BASE + ["rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_dir)
    default_branch = head.stdout.strip() or "main"

    branch = f"celmis-agent/{session_id[:8]}"
    _run(_GIT_BASE + ["checkout", "-b", branch], cwd=repo_dir)

    logger.info("agent_workspace_ready session=%s repo=%s branch=%s",
                session_id, parsed.slug, branch)
    return AgentWorkspace(
        session_id=session_id, repo_dir=repo_dir, home_dir=home_dir,
        clean_url=clean_url, push_url=push_url, default_branch=default_branch,
        repo_slug=parsed.slug, gitlab_base=gitlab_base,
        git_config=_git_config_of(repo_dir),
    )


#: How much of the agent's own summary goes in the commit body. Long enough
#: for a real explanation, short enough that `git log --oneline` and a PR page
#: stay readable.
MAX_SUMMARY_CHARS = 3000


#: A git subject line is scanned in a list, not read. 72 is the width every
#: tool assumes.
SUBJECT_MAX_CHARS = 72


def _clip_subject(text: str) -> str:
    """72 characters, cut at a word boundary.

    `text[:72]` cut mid-word, so `git log --oneline` showed subjects ending
    "…distribute the remaind". A subject that stops in the middle of a word
    reads as a truncated file, not as a summary.
    """
    text = " ".join(text.split())
    if len(text) <= SUBJECT_MAX_CHARS:
        return text
    cut = text[:SUBJECT_MAX_CHARS - 1]
    space = cut.rfind(" ")
    if space >= SUBJECT_MAX_CHARS // 2:
        cut = cut[:space]
    return cut.rstrip(" ,.;:—-") + "…"


def _subject_line(title: str, summary: str, session_id: str) -> str:
    """What `git log --oneline` shows for this commit.

    THE TITLE FIRST, and that ordering is the fix. The subject was taken from
    the agent's own first sentence, and an agent's first sentence is written
    to a person in a chat window, not to a git log. Two real ones, from two
    sessions on the same day:

        All 3 tests pass (`3 passed in 0.01s`).
        That failure is pre-existing and unrelated to my change — it's in
        `src/settlement.py`'s `split_settlement`, a file I did not touch.

    Neither says what the commit does. Both are perfectly good things to say
    at the end of a conversation. The session's TITLE — "Fix split_settlement
    remainder loss", "Fix outdated dependencies (gateway)" — is what someone
    wrote to describe the task, which is exactly what a subject is for.

    The agent's sentence stays as the fallback for a session with no title,
    and it is still better than what came before it, which was
    `Celmis agent session 8ca7b349` — a line saying an agent was here and
    nothing else.
    """
    if (title or "").strip():
        return _clip_subject(title.strip().lstrip("#").strip())

    # No title. Walk the summary for the first line that says something —
    # skipping a bare heading, because agents open with `## Summary` and
    # "Summary" is not a subject. A heading WITH content ("## Fix the retry
    # backoff") is one, so the test is the number of words, not the hashes.
    for line in (summary or "").splitlines():
        text = line.strip().lstrip("#").strip()
        if text and len(text.split()) > 1:
            return _clip_subject(text)
    return f"Celmis agent session {session_id[:8]}"


def _commit_message(ws: AgentWorkspace, repo, *, summary: str,
                    prompt: str, verifications: list[dict],
                    requested_by: str = "", title: str = "") -> str:
    """The record of what was changed and what proves it.

    This used to be `Celmis agent session 8ca7b349` — a line that says an
    agent was here and nothing else. Whoever finds the commit six weeks later,
    reviewing a branch that touched production, gets no answer to either
    question that matters: what was this for, and was it checked.

    So the message carries four things, in the order a reader needs them:

      1. a subject taken from the agent's own first sentence, so `git log
         --oneline` is readable;
      2. WHAT WAS ASKED — the prompt that started the session, because the
         change only makes sense against the request;
      3. WHAT WAS DONE — the agent's summary, plus `git diff --stat`, which
         is the fact-checked half: prose can drift from the diff, the stat
         cannot;
      4. WHAT WAS RUN — every sandbox command with its exit code, failures
         included. Listing only the green ones would read as proof while
         hiding the attempt that did not work.
    """
    git = _trusted_git(repo)
    stat = _run(git + ["diff", "--cached", "--stat"], cwd=repo.path).stdout.strip()
    if not stat:
        stat = _run(git + ["diff", "--stat", "HEAD"], cwd=repo.path).stdout.strip()

    summary = (summary or "").strip()
    subject = _subject_line(title, summary, ws.session_id)

    parts = [subject, ""]

    if prompt:
        parts += ["What was asked", "", _indent(prompt.strip()[:1000]), ""]

    if summary:
        parts += ["What the agent reports", "", summary[:MAX_SUMMARY_CHARS].strip(), ""]

    if stat:
        parts += ["What actually changed", "", _indent(stat), ""]

    if verifications:
        parts += ["What was run to check it", ""]
        # A one-line verdict BEFORE the log, because the log misleads a
        # skimmer and the log is the most valuable artefact this feature
        # produces.
        #
        # Measured on a real session. The agent ran three commands: the exec
        # sandbox unpacks the repo at a different root than the file tools
        # use, so `cd /workspace/…/repo` failed; `python -m pytest` then failed
        # because the image has no pytest; `pip install pytest -q && python -m
        # pytest tests/ -q` passed with "3 passed in 0.01s". Two probes and a
        # green run. Rendered as a bare list that reads
        #
        #     [FAIL] … pytest
        #     [FAIL] … pytest
        #     [ok  ] … pytest
        #
        # a reviewer opening the pull request concludes the tests are flaky
        # and stops trusting the change. Nothing is hidden — hiding a failed
        # command would be the opposite mistake, and this product's whole
        # argument is that it reports what it did not check. The failures stay
        # on the page; they just stop being the first thing read.
        passed = [v for v in verifications if v.get("ok")]
        if passed and len(passed) < len(verifications):
            last_ok = verifications[-1].get("ok")
            parts.append(
                f"  RESULT: {len(passed)} of {len(verifications)} commands "
                "succeeded"
                + (" — the final one passed; the earlier failures are attempts "
                   "on the way to it (a missing tool, a wrong path), not "
                   "failing checks."
                   if last_ok else
                   " — the final command did NOT pass. Read the branch before "
                   "trusting it.")
            )
            parts.append("")
        for v in verifications:
            code = v.get("exit_code")
            mark = "ok  " if v.get("ok") else "FAIL"
            secs = v.get("elapsed")
            parts.append(
                f"  [{mark}] exit={code} {secs}s  {v.get('command', '')[:160]}")
        if not passed:
            parts.append("")
            parts.append("  NOTHING PASSED. Read the branch before trusting it.")
        parts.append("")
    else:
        # Stated rather than left blank: "no tests were run" and "the tests
        # section is missing" look identical otherwise.
        parts += ["What was run to check it", "",
                  "  Nothing — no command was executed in this session.", ""]

    if requested_by:
        # Two trailers, doing two different jobs.
        #
        # `Requested-by` is the audit answer: from `git log` alone, without
        # any Celmis access, a reader can see which person authorised this.
        # `Co-authored-by` is the GitHub one — it renders an avatar on the
        # commit and makes it searchable by that account, which is what makes
        # the change attributable in the place people actually look.
        #
        # The AUTHOR stays "Celmis Agent". The agent wrote the code and
        # claiming otherwise would put a human's name on lines they never
        # read.
        parts += [f"Requested-by: {requested_by}"]
    parts += [f"Celmis session: {ws.session_id}"]
    if requested_by:
        parts += ["", f"Co-authored-by: {requested_by}"]
    return "\n".join(parts).rstrip() + "\n"


def _indent(text: str, prefix: str = "  ") -> str:
    return "\n".join(prefix + line for line in text.splitlines())


def staging_root(session_id: str) -> Path:
    """Where attachments live before the clone exists.

    The paperclip used to appear only inside a running session, which is the
    wrong moment: the thing people want to attach is the production log that
    made them open the session in the first place. But there is no workspace to
    write into until the runner has cloned, and the runner does not clone until
    the session starts.

    So files land here first, under the session id, and `adopt_staged` moves
    them in as soon as the clone exists. Deliberately a sibling of
    `agent_workspaces/` rather than inside it: `sweep_stale_workspaces()`
    deletes everything under that directory at startup, which would throw away
    a queued session's attachments before it ever ran.
    """
    from src.config import get_settings
    return get_settings().workspace_dir / "agent_staging" / session_id


def _described(target: Path, rel: str, ws: AgentWorkspace) -> str:
    """``rel``, or for a 1C file the same with where its unpacked report is."""
    from src.onec.unpack import SUFFIXES, describe_attachment, unpack

    if target.suffix.lower() not in SUFFIXES:
        return rel
    try:
        report = unpack(target, [r.path for r in ws.repos])
    except Exception as exc:  # noqa: BLE001 - the file itself is still attached
        logger.warning("staged_onec_unpack_failed session=%s file=%s err=%s",
                       ws.session_id, target.name, exc)
        return rel
    return describe_attachment(rel, f"_attachments/{Path(report).parent.name}/"
                                    f"{Path(report).name}" if report else None)


ATTACHMENTS = "_attachments"


def _attachments_dir_fd(root: Path) -> int:
    """An open descriptor of ``root/_attachments``, a real directory.

    The directory sits inside a clone of somebody's repository, which may have
    committed ``_attachments`` as a symlink, or files under it as symlinks. The
    API writes here as the user that owns its own code, so a write that
    followed one would create or replace any file the API can reach. A
    committed link or file in its place is removed (it is the session's own
    clone); the directory is then opened with O_NOFOLLOW, so a link put back in
    between is refused rather than followed."""
    path = root / ATTACHMENTS
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        path.unlink()
    with contextlib.suppress(FileExistsError):
        os.mkdir(path, 0o700)
    return os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)


def store_attachment(root: Path, name: str, data: bytes) -> Path:
    """Write ``data`` as ``_attachments/<name>`` under ``root`` without following
    any link the repository put there (see :func:`_attachments_dir_fd`).
    ``name`` is a bare file name. Returns the path written."""
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
        raise ValueError("an attachment name is a bare file name")
    dir_fd = _attachments_dir_fd(root)
    try:
        with contextlib.suppress(FileNotFoundError):
            if os.stat(name, dir_fd=dir_fd, follow_symlinks=False).st_mode & 0o170000 == 0o120000:
                os.unlink(name, dir_fd=dir_fd)
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600,
                     dir_fd=dir_fd)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
    finally:
        os.close(dir_fd)
    return root / ATTACHMENTS / name


def adopt_staged(session_id: str, ws: AgentWorkspace) -> list[str]:
    """Move anything staged before the session started into its workspace.

    Returns the relative paths, so the runner can tell the agent what it has.
    Best effort: an attachment that fails to move is worth a log line, not a
    dead session — the prompt usually still makes sense without it.
    """
    src = staging_root(session_id)
    if not src.exists():
        return []
    root = ws.root_dir or ws.repo_dir
    moved: list[str] = []
    for item in sorted(src.iterdir()):
        if item.is_symlink() or not item.is_file():
            continue
        try:
            # Copied through store_attachment, never renamed into place: a
            # rename into a directory the repository made a link would land
            # wherever the link points.
            target = store_attachment(root, item.name, item.read_bytes())
            item.unlink()
            moved.append(_described(target, f"{ATTACHMENTS}/{item.name}", ws))
        except Exception as exc:  # noqa: BLE001
            logger.warning("staged_attachment_move_failed session=%s file=%s err=%s",
                           session_id, item.name, exc)
    with contextlib.suppress(OSError):
        src.rmdir()
    if moved:
        logger.info("staged_attachments_adopted session=%s count=%d",
                    session_id, len(moved))
    return moved


#: The user's attachments live in `_attachments/`, which a single-repo session
#: keeps inside the clone: they (and a 1C file's unpacked code) are input to
#: the session, never part of the branch it pushes.
_NOT_ATTACHMENTS = (".", ":(exclude)_attachments")


def _has_changes(repo: RepoCheckout) -> bool:
    try:
        status = _run(_trusted_git(repo) + ["status", "--porcelain", "--", *_NOT_ATTACHMENTS],
                      cwd=repo.path)
    except Exception:  # noqa: BLE001 - "unknown" must not break the wrap-up
        return False
    return bool(status.stdout.strip())


def read_only_changes(ws: AgentWorkspace) -> list[str]:
    """Slugs of archive-upload repos the agent changed. Those edits are never
    pushed, so the session tells the user they stay in the workspace."""
    return [r.slug for r in ws.repos if r.read_only and _has_changes(r)]


def commit_and_push(ws: AgentWorkspace, *, summary: str = "",
                    prompt: str = "", requested_by: str = "",
                    title: str = "",
                    verifications: list[dict] | None = None) -> dict | None:
    """Commit any agent edits and push the session branch.

    Returns the first repo's {repo_slug, branch, compare_url, commit} plus a
    `pushes` list covering every repo that changed, or None when none did.
    Blocking — call via asyncio.to_thread. Invoked after any CONTROLLED stop,
    including one that ended on an error result such as the turn limit: a
    half-finished branch the user can read beats edits silently deleted with
    the workspace. A crashed run never reaches here.
    """
    branch = f"celmis-agent/{ws.session_id[:8]}"
    pushed: list[dict] = []
    skipped: list[str] = []

    for repo in ws.repos:
        if repo.read_only:
            # An archive upload has no remote. Its edits are in the session
            # workspace only; say so rather than push anywhere.
            if _has_changes(repo):
                skipped.append(repo.slug)
            continue
        git = _trusted_git(repo)
        status = _run(git + ["status", "--porcelain", "--", *_NOT_ATTACHMENTS],
                      cwd=repo.path)
        if not status.stdout.strip():
            # Untouched repo. A session that reads three and edits one must
            # not leave two empty branches behind for a human to clean up.
            continue
        _run(git + ["add", "-A", "--", *_NOT_ATTACHMENTS], cwd=repo.path)
        message = _commit_message(
            ws, repo, summary=summary, prompt=prompt,
            requested_by=requested_by, title=title,
            verifications=verifications or [])
        git = _trusted_git(repo)
        _run(git + _AGENT_GIT_USER + ["commit", "-m", message],
             cwd=repo.path)
        # The credential goes through the environment for this one
        # invocation; the URL git is given carries none.
        cred = _split_credential(repo.push_url)
        gl_base = getattr(repo, "gitlab_base", None)
        if cred is None:
            # No credential to move out of the way — a public remote, or a
            # local path in a test (which lifts `_NO_LOCAL_REMOTE` for itself;
            # nothing else may). `push_url` is still WHERE to push, so it
            # is used unchanged; substituting `clean_url` here would send a
            # local bare repo's push to github.com.
            _run(git + _NO_LOCAL_REMOTE + _instance_args(gl_base)
                 + ["push", repo.push_url, f"HEAD:refs/heads/{branch}"],
                 cwd=repo.path, timeout=300)
        else:
            clean, user, secret = cred
            _run(git + _NO_LOCAL_REMOTE + _PUSH_CREDENTIAL + _instance_args(gl_base)
                 + ["push", clean, f"HEAD:refs/heads/{branch}"],
                 cwd=repo.path, timeout=300,
                 env_extra={"CELMIS_GIT_USER": user, "CELMIS_GIT_PW": secret})
        sha = _run(git + ["rev-parse", "HEAD"], cwd=repo.path).stdout.strip()
        pushed.append({
            "repo_slug": repo.slug,
            "branch": branch,
            "compare_url": _compare_url(repo.clean_url, repo.default_branch, branch,
                                        gitlab=gl_base is not None),
            "commit": sha,
        })
        logger.info("agent_branch_pushed session=%s repo=%s branch=%s",
                    ws.session_id, repo.slug, branch)

    if not pushed:
        return None
    # Flat keys for the first repo keep every existing reader working — the
    # session card, the PR opener and the push notification all read
    # result["branch"]. `pushes` carries the rest.
    first = pushed[0]
    out = {**first, "pushes": pushed}
    if skipped:
        out["read_only_skipped"] = skipped
    return out


def _compare_url(clean_url: str, base: str, branch: str, *,
                 gitlab: bool = False) -> str | None:
    """Best-effort web URL to open a PR/MR from the pushed branch.

    `gitlab` — the repo is on a self-hosted GitLab whose host need not say
    "gitlab" (git.example.com)."""
    u = clean_url.removesuffix(".git")
    if gitlab:
        return f"{u}/-/merge_requests/new?merge_request%5Bsource_branch%5D={branch}"
    if "github.com" in u:
        return f"{u}/compare/{base}...{branch}?expand=1"
    if "gitlab" in u:
        return f"{u}/-/merge_requests/new?merge_request%5Bsource_branch%5D={branch}"
    if "bitbucket.org" in u:
        return f"{u}/pull-requests/new?source={branch}"
    return None


def cleanup_workspace(session_id: str) -> None:
    """Remove the session's clone + HOME. Best-effort."""
    root = agent_workspaces_root() / session_id
    try:
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning("agent_workspace_cleanup_failed session=%s err=%s", session_id, exc)


def sweep_stale_workspaces() -> int:
    """Startup sweep — remove leftover workspaces (crashed runs). Returns count."""
    root = agent_workspaces_root()
    if not root.exists():
        return 0
    n = 0
    for child in root.iterdir():
        try:
            shutil.rmtree(child, ignore_errors=True)
            n += 1
        except Exception:  # noqa: BLE001
            pass
    return n


def prepare_multi_workspace(
    session_id: str, specs: list[tuple[str, str, str | None]], workspace_id: str,
) -> AgentWorkspace:
    """Clone several repos as siblings under `<session>/repos/<slug>/`.

    `specs` is [(slug, url, branch)] in pick order. The agent's cwd — and the
    sandbox boundary — becomes the shared parent, so it can read across the
    set, which is the whole reason the feature exists.

    A single spec goes through `prepare_workspace` untouched: that layout is
    what every existing session, path and log line refers to, and "we also
    support N" is no reason to move everyone's floor.
    """
    if not specs:
        raise ValueError("prepare_multi_workspace needs at least one repo")
    if len(specs) == 1:
        slug, url, branch = specs[0]
        return prepare_workspace(session_id, url, workspace_id, branch)

    root = agent_workspaces_root() / session_id
    repos_dir = root / "repos"
    home_dir = root / "home"
    home_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    repos_dir.mkdir(parents=True, exist_ok=True)

    checkouts: list[RepoCheckout] = []
    for slug, url, branch in specs:
        # Reuse the single-repo clone for its credential resolution, branch
        # fallback and origin scrubbing, then move the result into place —
        # duplicating that logic is how one of the two copies drifts.
        staged = prepare_workspace(f"{session_id}/staging-{_slugify(slug)}",
                                   url, workspace_id, branch)
        target = repos_dir / _slugify(slug)
        shutil.move(str(staged.repo_dir), str(target))
        shutil.rmtree(staged.home_dir.parent, ignore_errors=True)
        checkouts.append(RepoCheckout(
            slug=slug, path=target, clean_url=staged.clean_url,
            push_url=staged.push_url, default_branch=staged.default_branch,
            gitlab_base=staged.gitlab_base, read_only=staged.read_only,
            git_config=staged.git_config,
        ))

    first = checkouts[0]
    return AgentWorkspace(
        session_id=session_id, repo_dir=first.path, home_dir=home_dir,
        clean_url=first.clean_url, push_url=first.push_url,
        default_branch=first.default_branch, repo_slug=first.slug,
        repos=checkouts, root_dir=repos_dir, gitlab_base=first.gitlab_base,
        read_only=first.read_only, git_config=first.git_config,
    )


def _slugify(slug: str) -> str:
    """Directory name for a repo slug — a slug can carry a slash."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", slug).strip("-") or "repo"


__all__ = [
    "AgentWorkspace",
    "RepoCheckout",
    "agent_workspaces_root",
    "prepare_multi_workspace",
    "prepare_workspace",
    "commit_and_push",
    "cleanup_workspace",
    "sweep_stale_workspaces",
]
