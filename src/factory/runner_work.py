"""A server runner works one claim (design §5.3, §15.2, §17.2, §17.4).

The runner holds no database, no credential key and no git token. What it gets
is the Claim, and through the claim's lease the run's data plane on the API
(src/factory/runner_client.py). For one claim it:

1. makes the run's own directory under the work directory::

       <work>/<run_id>/bundles/<slug>.bundle   what the API sent
       <work>/<run_id>/git/<slug>/             the trusted git directory
       <work>/<run_id>/tree/<slug>/            the working tree the agent is given a copy of
       <work>/<run_id>/out/[<slug>/]           the tree the agent left, copied out
       <work>/<run_id>/spool/                  a tree's tar on its way in or out
       <work>/<run_id>/home/                   an empty HOME for the engine's environment

   The git directory is OUTSIDE the tree (§17.2 item 1): there is no ``.git``
   and no gitfile in what the agent works on, and every git call names both
   directories explicitly;
2. fetches each repository's bundle from the one route that serves it
   (:func:`src.factory.run_files.bundle_route`, nothing else is followed),
   checks it (``git bundle verify``), unpacks it (``git bundle unbundle``: no
   transport, so nothing in git's protocol allowlist has to be widened), checks
   the base commit is in it and puts that commit's tree in the working tree
   (``read-tree --reset -u``) — all through SafeGit;
3. opens the run's launcher (:attr:`WorkConfig.launcher`; in the process,
   :class:`src.factory.engine_container.ContainerLauncher`): engine-host makes
   the run's own engine container and the tree is copied into its volume. The
   claim's engine (src/factory/engine_registry.py) is started THERE, with an
   environment built from an allowlist and the run's model endpoint from the
   claim (:func:`endpoint_from_claim`: the forwarder and the run's own key,
   mapped per engine into that environment and nowhere else), and its events
   are streamed through the run's :class:`EventUploader`, which owns the
   sequence. Nothing of the agent's runs in this process or under its uid;
4. answers with the result: the agent's text for the read-only stages (the
   plan for PLAN), and for IMPLEMENT one `git format-patch` series per
   repository the agent changed, base..commit. The tree the agent left is
   copied out of its container into a new directory first
   (``RunLauncher.copy_out``, which refuses whatever would leave it), and the
   series is built from that copy through SafeGit in the trusted git
   directory (``add -A``, ``write-tree``, ``commit-tree`` as the bot,
   ``format-patch``), uploaded, and named in ``ServerResult.patches``. The API
   treats the series as untrusted data and checks it itself
   (src/factory/patches.py);
5. closes the launcher (container, network and volume are removed) and
   removes the run's directory, whatever happened.

A VERIFY claim starts no agent. Its bundle holds the commit the API applied
(§17.8 item 5), not anything a runner's tree had; the launcher makes a checks
container for it (offline, its own uid), and src/factory/checks.py runs the
install step and the claim's verify commands there, never in this process,
which holds the runner's token. The result reports each command
(``ServerResult.checks``).

The deadline (``deadline_seconds``) bounds the whole of it; the budget
(``budget_usd``, when the pipeline set one) stops the engine once the cost it
reports passes it, or once a step as dear as its last would.

NOBODY ANSWERS THE AGENT HERE. On the server no person stands behind a
permission request and no answer path reaches the engine yet, so every request
is decided by :func:`server_permissions`, which never asks: reading, searching
and thinking are allowed, a write inside the tree is allowed outside the
read-only stages, and everything else (a fetch, a write outside the tree) is
refused. A person's message that arrives as ``steer`` is not taken as an
answer either (:meth:`_Run.steer`). An IMPLEMENT run's commands run in its
sandbox (src/factory/sandbox.py: a container of their own, without the model
key, offline but for install commands); a read-only stage's are refused. A failure of the runner's own (an answer it did not expect, a dropped
connection after the retries) ends the run as an error the API is told about,
never as a run left held by nobody.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import re
import shutil
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import httpx

from src.agent.workspace import AGENT_GIT_EMAIL, AGENT_GIT_NAME
from src.factory import run_files
from src.factory.acp import AcpError
from src.factory.acp_engine import (
    RUN_COMMAND_TOOL_NAME,
    Decision,
    PermissionAsk,
    PermissionPolicy,
    standard_permissions,
)
from src.factory.checks import CHECK_SECONDS, run_checks
from src.factory.engine_image import claude_code_session_meta
from src.factory.engine_launch import EngineLauncher, RunLauncher
from src.factory.engine_registry import (
    ModelEndpoint,
    engine_env,
    engine_for,
    model_setup,
)
from src.factory.engines import Engine, EngineNotAllowed, EngineSession, EngineStart
from src.factory.gitops import GitFailed, SafeGit, get_safe_git, run_checked
from src.factory.model_key import budget_reason
from src.factory.patches import MAX_SERIES_BYTES
from src.factory.protocol import (
    MAX_LONG_TEXT,
    MAX_TEXT,
    CheckResult,
    Claim,
    EventType,
    PatchFile,
    ServerResult,
    Stage,
    Usage,
)
from src.factory.runner_client import (
    RUN_IS_OVER,
    RUNNER_REFUSED,
    ApiError,
    EventUploader,
    HttpSessionStore,
    RunnerClient,
    RunnerRefused,
    RunOver,
    heartbeat_loop,
)
from src.factory.sandbox import SandboxedLauncher, SandboxLauncher, sandbox_commands
from src.factory.worktree_tar import UnsafeArchive

logger = logging.getLogger(__name__)

#: Seconds for one local git call.
GIT_TIMEOUT = 300.0
#: The largest bundle a runner takes (what the API keeps at most).
MAX_BUNDLE_BYTES = run_files.MAX_BYTES
#: How many times a result is sent before the runner gives up on it.
RESULT_TRIES = 5
#: The most seconds the last word of a run takes (events, transcript, result).
REPORT_SECONDS = 180.0
#: ... when the process was told to stop: well inside compose's 30 s
#: ``stop_grace_period``, after the engine's own stop (a few seconds).
STOP_REPORT_SECONDS = 15.0
RUNNER_STOPPED = "the runner was stopped"
#: Stops the runner decides itself. Any other is the instance's ``stop``,
#: after which an implementation hands back what it did so far.
OWN_STOPS = frozenset({RUN_IS_OVER, RUNNER_REFUSED, RUNNER_STOPPED, "deadline", "budget",
                       "the runner failed"})
_RUN_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


class CheckoutFailed(RuntimeError):
    """A bundle could not be turned into the run's working tree."""


def server_permissions() -> PermissionPolicy:
    """The permission policy of a server run: :func:`standard_permissions`,
    with "deny" wherever it would ask a person, since nobody answers here."""
    standard = standard_permissions()

    def policy(ask: PermissionAsk) -> Decision:
        return standard(ask) or "deny"

    return policy


def _default_engine(claim: Claim, launcher: EngineLauncher) -> Engine:
    # Nothing is left for a person to answer. Everything the engine starts,
    # reads or writes goes through ``launcher``: the run's container, and for
    # an IMPLEMENT run's commands its sandbox; without one no command runs.
    sandboxed = isinstance(launcher, SandboxedLauncher)
    meta = None
    if claim.engine == "claude-code":
        meta = claude_code_session_meta(allowed=(RUN_COMMAND_TOOL_NAME,) if sandboxed else ())
    return engine_for(claim.engine, claim.placement, claim.model_source,
                      permissions=server_permissions(),
                      commands=sandbox_commands() if sandboxed else None,
                      command_tool=sandboxed, command_timeout=float(CHECK_SECONDS),
                      launcher=launcher, session_meta=meta)


def endpoint_from_claim(claim: Claim) -> ModelEndpoint | None:
    """The run's model endpoint as the API handed it out with the claim:
    the forwarder's root, the run's own LiteLLM key and the model the key
    allows. None when the claim carries no key (the run then starts no
    server engine: :func:`~src.factory.engine_registry.model_setup` refuses)."""
    if not claim.model_key or not claim.model_base_url:
        return None
    return ModelEndpoint(claim.model_base_url, claim.model_key, claim.model or "")


#: How a run's launcher is made: the claim and the tree it is given a copy
#: of, and the directory to spool through (on the work volume).
LauncherFactory = Callable[[Claim, Path, Path], Awaitable[RunLauncher]]
#: How an IMPLEMENT run's sandbox is made: the claim, the agent's tree as
#: copied out of its container, and the spool directory.
SandboxOpener = Callable[[Claim, Path, Path], Awaitable[SandboxLauncher]]


@dataclass(frozen=True)
class WorkConfig:
    work_dir: Path
    #: The run's launcher: where its engine runs. The process gives
    #: ContainerLauncher (src/factory/runner.py); there is no default, so no
    #: run ever falls back to running the agent in this process.
    launcher: LauncherFactory
    #: The engine for a claim, on the run's launcher; refuses what the terms
    #: table refuses.
    engine: Callable[[Claim, EngineLauncher], Engine] = _default_engine
    #: Where the engine's model requests go for this run (the forwarder in
    #: front of LiteLLM and the run's virtual key, design §17.4 item 5).
    #: None: the instance gives none, and a server engine is not started.
    model_endpoint: Callable[[Claim], ModelEndpoint | None] = endpoint_from_claim
    #: Where an IMPLEMENT run's agent runs its commands (src/factory/runner.py
    #: gives ``container_sandbox``). None: no command runs.
    sandbox: SandboxOpener | None = None
    #: The variables an engine's environment is built from (an allowlist of
    #: them is kept, src/agent/cli_env.BASE_KEEP); None: this process's.
    env_source: Mapping[str, str] | None = None
    git: SafeGit | None = None
    heartbeat_seconds: float = 30.0
    max_bundle_bytes: int = MAX_BUNDLE_BYTES
    #: Set by the process when it is told to stop: the run in hand is stopped
    #: and reported as cancelled.
    stopping: asyncio.Event = field(default_factory=asyncio.Event)


# ─── git, through SafeGit ────────────────────────────────────────────


def unpack(git: SafeGit, bundle: Path, git_dir: Path, tree: Path, base_sha: str) -> None:
    """The base commit of ``bundle`` as the working tree ``tree``, with its
    git directory at ``git_dir``, outside the tree."""
    git_dir.mkdir(parents=True, mode=0o700)
    tree.mkdir(parents=True, mode=0o755)
    try:
        run_checked(git, ["init", "--quiet"], git_dir=git_dir, timeout=GIT_TIMEOUT,
                    what="git init")
        run_checked(git, ["bundle", "verify", str(bundle)], git_dir=git_dir,
                    timeout=GIT_TIMEOUT, what="checking the bundle")
        run_checked(git, ["bundle", "unbundle", str(bundle)], git_dir=git_dir,
                    timeout=GIT_TIMEOUT, what="unpacking the bundle")
        try:
            found = run_checked(git, ["rev-parse", "--verify", "--quiet", "--end-of-options",
                                      f"{base_sha}^{{commit}}"],
                                git_dir=git_dir, timeout=GIT_TIMEOUT, what="finding the base")
        except GitFailed:
            found = b""
        if found.decode("ascii", "replace").strip() != base_sha:
            raise CheckoutFailed("the bundle does not hold the run's base commit")
        run_checked(git, ["read-tree", "--reset", "-u", "--end-of-options", base_sha],
                    git_dir=git_dir, work_tree=tree, timeout=GIT_TIMEOUT,
                    what="checking out the base")
    except GitFailed as exc:
        raise CheckoutFailed(str(exc)) from None


def _bot_env() -> dict[str, str]:
    return {"GIT_AUTHOR_NAME": AGENT_GIT_NAME, "GIT_AUTHOR_EMAIL": AGENT_GIT_EMAIL,
            "GIT_COMMITTER_NAME": AGENT_GIT_NAME, "GIT_COMMITTER_EMAIL": AGENT_GIT_EMAIL}


#: A file the series creates empty: ``new file mode`` and the empty blob.
_NEW_EMPTY = re.compile(rb"^diff --git a/(?P<a>[^\s\"]+) b/(?P=a)\nnew file mode 100644\n"
                        rb"index 0+\.\.e69de29\b[^\n]*\n(?=diff --git |--\s|$)", re.M)


def empty_left_overs(data: bytes, allowed: Sequence[str]) -> list[str]:
    """The files ``data`` creates empty outside ``allowed`` (the plan's
    boundary): what an agent made to run a check and left behind."""
    if not allowed:
        return []
    found = [m.group("a").decode("utf-8", "replace") for m in _NEW_EMPTY.finditer(data)]
    return [path for path in found
            if not any(path == g or PurePosixPath(path).full_match(g) for g in allowed)]


def series(git: SafeGit, git_dir: Path, tree: Path, base_sha: str, message: str,
           allowed: Sequence[str] = (), left_out: list[str] | None = None) -> tuple[bytes, int]:
    """What the agent changed in ``tree`` as a `git format-patch` series of
    one commit on ``base_sha``, and its number of commits (0 and no bytes when
    nothing changed). The commit is the bot's; the API writes its own anyway.
    A file the agent made empty outside ``allowed`` is left out (named in
    ``left_out``): scratch, not part of the change."""
    data, commits = _series(git, git_dir, tree, base_sha, message)
    dropped = [rel for rel in empty_left_overs(data, allowed)
               if (tree / rel).is_file() and not (tree / rel).is_symlink()
               and (tree / rel).stat().st_size == 0]
    if not dropped:
        return data, commits
    for rel in dropped:
        (tree / rel).unlink()
    if left_out is not None:
        left_out.extend(dropped)
    return _series(git, git_dir, tree, base_sha, message)


def _series(git: SafeGit, git_dir: Path, tree: Path, base_sha: str,
            message: str) -> tuple[bytes, int]:
    run_checked(git, ["add", "-A"], git_dir=git_dir, work_tree=tree, timeout=GIT_TIMEOUT,
                what="taking the agent's changes")
    new_tree = run_checked(git, ["write-tree"], git_dir=git_dir, timeout=GIT_TIMEOUT,
                           what="write-tree").decode().strip()
    base_tree = run_checked(git, ["rev-parse", "--verify", "--end-of-options",
                                  f"{base_sha}^{{tree}}"],
                            git_dir=git_dir, timeout=GIT_TIMEOUT,
                            what="reading the base tree").decode().strip()
    if new_tree == base_tree:
        return b"", 0
    commit = run_checked(git, ["commit-tree", "--no-gpg-sign", "-p", base_sha, "-F", "-",
                               "--end-of-options", new_tree],
                         git_dir=git_dir, env_extra=_bot_env(), input=message.encode("utf-8"),
                         timeout=GIT_TIMEOUT, what="commit-tree").decode().strip()
    data = run_checked(git, ["format-patch", "--stdout", "--binary", "--no-signature",
                             "--end-of-options", f"{base_sha}..{commit}"],
                       git_dir=git_dir, timeout=GIT_TIMEOUT, what="format-patch")
    return data, 1


# ─── the run's directory ─────────────────────────────────────────────


def run_dir(work_dir: Path, run_id: str) -> Path:
    if not _RUN_ID.fullmatch(run_id):
        raise ValueError("not a run id")
    return work_dir / run_id


def remove_run_dir(work_dir: Path, path: Path) -> None:
    """Remove a run's directory, which the agent wrote into: no symlink in it
    is followed, and a directory the agent made unwritable is made writable
    first. Only a direct child of ``work_dir``."""
    if path.parent != work_dir or path.is_symlink() or not path.is_dir():
        return
    # Top-down, so each directory is made listable before it is entered; a
    # symlink is neither changed nor entered.
    path.chmod(0o700)
    for top, dirs, _files in path.walk():
        for name in dirs:
            child = top / name
            if not child.is_symlink():
                with contextlib.suppress(OSError):
                    child.chmod(0o700)
    shutil.rmtree(path)


# ─── one claim ───────────────────────────────────────────────────────


#: Between two runs of the agent's text, where it worked with a tool.
_SEGMENT = "\x00"
_WORK = frozenset({EventType.TOOL_USE, EventType.TOOL_RESULT, EventType.COMMAND,
                   EventType.FILE_CHANGE, EventType.QUESTION, EventType.PERMISSION})



def over_budget(budget_usd: float, spent: float, step: float) -> str:
    """Why the runner stopped an engine at its budget: what it spent, and the
    step that, as dear as its last one, would have passed the budget."""
    if spent > budget_usd:
        return f"{budget_reason(budget_usd)}: it spent {spent:.2f} USD"
    return (f"{budget_reason(budget_usd)}: it spent {spent:.2f} USD, and a step like its "
            f"last ({step:.2f} USD) would pass it")


@dataclass
class _Outcome:
    text: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    stop_reason: str | None = None
    cost: float = 0.0
    #: What the engine's last step cost (between its last two cost reports):
    #: the guess at its next, so the run stops before that would pass the budget.
    step: float = 0.0
    #: Why the engine was stopped before it ended its turn, if it was.
    stopped: str | None = None
    #: The instance says the run is over: nothing more is reported.
    over: bool = False

    @property
    def message(self) -> str:
        """The agent's last words: the text after its last tool call, as a
        local CLI's ``result`` is. What it said before a tool call ("I'll start
        by reading …") is in the events, never glued onto the plan or summary."""
        segments = "".join(self.text).split(_SEGMENT)
        return next((t.strip() for t in reversed(segments) if t.strip()), "")


def _cut(text: str, limit: int = MAX_TEXT) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"


class _Run:
    def __init__(self, client: RunnerClient, claim: Claim, cfg: WorkConfig) -> None:
        self.client, self.claim, self.cfg = client, claim, cfg
        self.git = cfg.git or get_safe_git()
        self.dir = run_dir(cfg.work_dir, claim.run_id)
        self.events = EventUploader(client, claim.run_id, claim.lease)
        self.outcome = _Outcome()
        #: Empty files the agent made outside the plan, left out of its series.
        self.left_out: list[str] = []
        self.session: EngineSession | None = None
        self.launcher: RunLauncher | None = None

    def tree(self, slug: str) -> Path:
        return self.dir / "tree" / slug

    def git_dir(self, slug: str) -> Path:
        return self.dir / "git" / slug

    @property
    def single(self) -> bool:
        return len(self.claim.repos) == 1

    @property
    def workdir(self) -> Path:
        return self.tree(self.claim.repos[0].slug) if self.single else self.dir / "tree"

    def out_tree(self, slug: str) -> Path:
        """Where ``slug``'s tree is in what was copied out of the engine."""
        out = self.dir / "out"
        return out if self.single else out / slug

    async def stop(self, why: str) -> None:
        if why in (RUN_IS_OVER, RUNNER_REFUSED):
            self.outcome.over = True
        if self.outcome.stopped is None:
            self.outcome.stopped = why
        if self.session is not None:
            await self.session.stop()

    async def steer(self, message: str) -> None:
        # ACP takes a person's word only as the answer to a permission
        # request, and a server run leaves none waiting (server_permissions).
        # Passing it on would let a "yes" decide what only the run's
        # CommandPolicy decides, so it goes nowhere.
        logger.info("factory_runner_steer_ignored run=%s", self.claim.run_id)

    async def checkout(self) -> None:
        (self.dir / "bundles").mkdir(parents=True, mode=0o700)
        for repo in self.claim.repos:
            route = run_files.bundle_route(self.claim.run_id, repo.slug)
            if repo.bundle_url != route:
                raise CheckoutFailed(f"{repo.slug}: the bundle is served from {route}, "
                                     "and from nowhere else")
            bundle = self.dir / "bundles" / f"{repo.slug}.bundle"
            try:
                await self.client.download_bundle(route, self.claim.lease, bundle,
                                                  max_bytes=self.cfg.max_bundle_bytes)
            except (ApiError, ValueError, httpx.HTTPError) as exc:
                raise CheckoutFailed(f"{repo.slug}: no bundle: {type(exc).__name__}: "
                                     f"{exc}") from None
            await asyncio.to_thread(unpack, self.git, bundle, self.git_dir(repo.slug),
                                    self.tree(repo.slug), repo.base_sha)
            bundle.unlink()

    async def run_engine(self) -> None:
        claim = self.claim
        home = self.dir / "home"
        home.mkdir(mode=0o700)
        endpoint = self.cfg.model_endpoint(claim)
        setup = model_setup(claim.engine, claim.placement, claim.model_source, endpoint, home)
        if setup.files:
            # The engine's HOME is its container's own tmpfs: a file written
            # here would never reach it (and would put the key on this disk).
            raise EngineNotAllowed(
                f"{claim.engine} on the server needs files in its HOME, which its "
                "container does not get; a server runner starts engines set up by "
                "their environment alone")
        env = engine_env(home, setup, source=self.cfg.env_source)
        if self.outcome.stopped is not None:
            return
        spool = self.dir / "spool"
        self.launcher = await self.cfg.launcher(claim, self.workdir, spool)
        opener = self.cfg.sandbox
        if claim.stage is Stage.IMPLEMENT and opener is not None:
            self.launcher = SandboxedLauncher(
                self.launcher, lambda tree: opener(claim, tree, spool), spool)
        engine = self.cfg.engine(claim, self.launcher)
        if self.outcome.stopped is not None:
            return
        self.session = await engine.start(EngineStart(
            claim=claim, workdir=self.workdir, env=env, model=endpoint.model if endpoint else ""))
        if self.outcome.stopped is not None:
            await self.session.stop()
        out = self.outcome
        async for event in self.session.events():
            self.events.add(event)
            if event.type is EventType.MESSAGE:
                out.text.append(event.text.replace(_SEGMENT, ""))
            elif event.type in _WORK and out.text and out.text[-1] != _SEGMENT:
                out.text.append(_SEGMENT)
            elif event.type is EventType.ERROR:
                out.errors.append(event.text)
            elif event.type is EventType.STATUS and event.data.get("kind") == "stopped":
                out.stop_reason = str(event.data.get("stop_reason"))
            elif event.type is EventType.USAGE:
                cost = event.data.get("cost")
                if isinstance(cost, int | float) and not isinstance(cost, bool) \
                        and float(cost) > out.cost:
                    # The first report holds the prompt's cache write and may
                    # hold several steps: no guess at a step is made from it.
                    out.step = float(cost) - out.cost if out.cost > 0 else 0.0
                    out.cost = float(cost)
                if claim.budget_usd > 0 and out.stopped is None \
                        and out.cost + out.step > claim.budget_usd:
                    out.errors.append(over_budget(claim.budget_usd, out.cost, out.step))
                    await self.stop("budget")

    async def copy_out(self) -> None:
        """The tree the agent left, out of its container into ``out/``."""
        if self.launcher is None:
            raise CheckoutFailed("the run's engine container was never made")
        await self.launcher.copy_out(self.dir / "out")

    async def patches(self) -> list[PatchFile]:
        made: list[PatchFile] = []
        message = "agent change\n\n" + (self.outcome.message[:4000] or "(no description)") + "\n"
        await self.copy_out()
        for repo in self.claim.repos:
            tree = self.out_tree(repo.slug)
            if tree.is_symlink() or not tree.is_dir():
                raise CheckoutFailed(f"{repo.slug}: the agent left no directory for this "
                                     "repository")
            data, commits = await asyncio.to_thread(
                series, self.git, self.git_dir(repo.slug), tree, repo.base_sha, message,
                self.claim.allowed_paths, self.left_out)
            if not commits:
                continue
            if len(data) > MAX_SERIES_BYTES:
                raise CheckoutFailed(f"{repo.slug}: the change is larger than the "
                                     f"{MAX_SERIES_BYTES} bytes a series may be")
            digest = await self.client.put_patch(self.claim.run_id, self.claim.lease,
                                                 repo.slug, data)
            if digest != hashlib.sha256(data).hexdigest():
                raise CheckoutFailed(f"{repo.slug}: the API holds another series than was sent")
            made.append(PatchFile(repo_slug=repo.slug, sha256=digest, commits=commits))
        return made

    async def work(self) -> ServerResult:
        claim, out = self.claim, self.outcome
        if claim.stage is Stage.VERIFY:
            return await self.verify()
        try:
            await self.checkout()
            await self.run_engine()
        except (CheckoutFailed, EngineNotAllowed, LookupError, AcpError, OSError,
                UnsafeArchive) as exc:
            # LookupError: an engine without an ACP path here; OSError:
            # engine-host refused (EngineHostError) or the program is missing;
            # UnsafeArchive: the tree is too large to cross into the container.
            return self.result("error", f"{type(exc).__name__}: {exc}")
        if out.errors:
            # An implementation stopped at its budget hands back what it wrote:
            # the next attempt starts from it, not from nothing.
            kept = (await self.work_so_far()
                    if claim.stage is Stage.IMPLEMENT and out.stopped == "budget" else None)
            return self.result("error", "\n".join(out.errors), kept)
        if out.stopped is not None:
            if claim.stage is Stage.IMPLEMENT and out.stopped not in OWN_STOPS:
                # The instance asked the run to stop (a person's access ended,
                # the workspace's factory was switched off, the licence ends):
                # what the agent wrote so far goes back with it, to be pushed.
                return self.result("cancelled", out.stopped, await self.work_so_far())
            return self.result("cancelled", out.stopped)
        if out.stop_reason != "end_turn":
            return self.result("error", f"the engine did not finish its turn: {out.stop_reason}")
        if claim.stage is Stage.IMPLEMENT:
            try:
                patches = await self.patches()
            except (CheckoutFailed, GitFailed, UnsafeArchive) as exc:
                return self.result("error", str(exc))
            except OSError as exc:
                # engine-host could not hand the tree back (EngineHostError).
                return self.result("error", f"the agent's tree could not be copied out: "
                                            f"{type(exc).__name__}: {exc}")
            except (ApiError, httpx.HTTPError) as exc:
                # The upload failed after its retries (a 413, the API gone):
                # the run ends as an error the API hears about.
                return self.result("error", f"the patch series did not reach the instance: "
                                            f"{type(exc).__name__}: {exc}")
            summary = out.message or ("the agent changed these repositories: "
                                      + ", ".join(p.repo_slug for p in patches)
                                      if patches else "the agent changed nothing")
            if self.left_out:
                summary += ("\n\n(Celmis left out empty files the agent made outside the "
                            "plan: " + ", ".join(self.left_out[:20]) + ")")
            return self.result("complete", summary, patches)
        if not out.message:
            return self.result("error", f"the engine wrote no {claim.stage.value}")
        return self.result("complete", out.message)

    async def verify(self) -> ServerResult:
        """The checks on the applied commit, in the run's checks container."""
        try:
            await self.checkout()
            if self.outcome.stopped is not None:
                return self.result("cancelled", self.outcome.stopped)
            self.launcher = await self.cfg.launcher(self.claim, self.workdir, self.dir / "spool")
            checks = await run_checks(self.launcher, self.workdir, self.claim.verify_commands,
                                      stopped=lambda: self.outcome.stopped is not None)
        except (CheckoutFailed, OSError, UnsafeArchive) as exc:
            # OSError: engine-host refused (EngineHostError), the proxy could not
            # join or leave the run's network.
            return self.result("error", f"the checks could not run: {type(exc).__name__}: {exc}")
        if self.outcome.stopped is not None:
            return self.result("cancelled", self.outcome.stopped)
        passed = sum(c.outcome == "passed" for c in checks)
        return self.result("complete", f"{passed} of {len(checks)} passed", checks=checks)

    async def work_so_far(self) -> list[PatchFile]:
        """The series of what the agent wrote before it was stopped; nothing
        when it cannot be made or sent (the run is cancelled either way)."""
        try:
            return await self.patches()
        except (CheckoutFailed, GitFailed, UnsafeArchive, OSError, ApiError,
                httpx.HTTPError) as exc:
            logger.warning("factory_runner_stopped_work_not_sent run=%s err=%s",
                           self.claim.run_id, type(exc).__name__)
            return []

    def result(self, outcome: str, summary: str, patches: list[PatchFile] | None = None, *,
               checks: list[CheckResult] | None = None) -> ServerResult:
        return ServerResult(lease=self.claim.lease, outcome=outcome, summary=_cut(summary, MAX_LONG_TEXT),
                            usage=Usage(cost_usd=min(self.outcome.cost, 1_000_000)),
                            patches=patches or [], checks=checks or [])


async def _report(client: RunnerClient, run: _Run, result: ServerResult, *,
                  budget: float = REPORT_SECONDS) -> str | None:
    """The last word, within ``budget`` seconds: events first (at most half of
    it), the transcript (half of what is left), then the result with the rest."""
    claim = run.claim
    loop = asyncio.get_running_loop()
    end = loop.time() + budget

    def left(share: float = 1.0) -> float:
        return max(0.0, (end - loop.time()) * share)

    await run.events.flush(timeout=left(0.5))
    with contextlib.suppress(RunOver, ApiError, httpx.HTTPError, TimeoutError):
        async with asyncio.timeout(left(0.5)):
            await HttpSessionStore(client, claim.run_id, claim.lease).save(run.events.events)
    try:
        async with asyncio.timeout(left()):
            for attempt in range(RESULT_TRIES):
                try:
                    return await client.result(claim.run_id, result)
                except RunOver:
                    return None
                except (ApiError, httpx.HTTPError) as exc:
                    logger.warning("factory_runner_result_retry run=%s err=%s", claim.run_id,
                                   type(exc).__name__)
                    await asyncio.sleep(min(2.0 ** attempt, 10.0))
    except TimeoutError:
        logger.warning("factory_runner_result_not_sent run=%s", claim.run_id)
    return None


async def work_claim(client: RunnerClient, claim: Claim, cfg: WorkConfig) -> str | None:
    """Work one claim to its end and report it. Returns the status the API
    says the run finished in, or None when the run was over before the
    result went (stale, cancelled, no longer this runner's)."""
    run = _Run(client, claim, cfg)
    # What a process killed in the middle of this run left (the same run
    # handed out again after a restart) goes first.
    await asyncio.to_thread(remove_run_dir, cfg.work_dir, run.dir)
    run.dir.mkdir(mode=0o700)
    run.events.start()
    beat = asyncio.create_task(heartbeat_loop(
        client, claim.run_id, claim.lease, on_stop=run.stop, on_steer=run.steer,
        every=cfg.heartbeat_seconds), name=f"heartbeat-{claim.run_id}")

    async def watch() -> None:
        await cfg.stopping.wait()
        await run.stop(RUNNER_STOPPED)

    watcher = asyncio.create_task(watch(), name=f"stopping-{claim.run_id}")
    try:
        try:
            async with asyncio.timeout(claim.deadline_seconds):
                result = await run.work()
        except TimeoutError:
            await run.stop("deadline")
            result = run.result("error", "the run passed its deadline")
        except (RunOver, RunnerRefused):
            raise
        except Exception as exc:  # noqa: BLE001 — the run ends as an error the API hears about
            logger.exception("factory_runner_work_failed run=%s", claim.run_id)
            await run.stop("the runner failed")
            result = run.result("error", f"the runner failed: {type(exc).__name__}")
        if run.outcome.over or run.events.over:
            return None
        budget = STOP_REPORT_SECONDS if cfg.stopping.is_set() else REPORT_SECONDS
        return await _report(client, run, result, budget=budget)
    except RunOver:
        return None
    finally:
        await _clean_up(run, cfg, watcher, beat)


async def _clean_up(run: _Run, cfg: WorkConfig, *tasks: asyncio.Task) -> None:
    """Stop what the run started and remove its directory, each step whatever
    the one before did; then raise :class:`RunnerRefused` if the instance
    refused this runner on the way (the process stops)."""
    for task in tasks:
        task.cancel()
    outcomes = await asyncio.gather(*tasks, return_exceptions=True)
    for outcome in outcomes:
        if isinstance(outcome, Exception) and not isinstance(outcome, RunnerRefused):
            logger.warning("factory_runner_task_failed run=%s err=%s", run.claim.run_id,
                           type(outcome).__name__)
    steps = [run.events.close()]
    if run.launcher is not None:
        # Always, also after a deadline or a cancel: the container, its
        # network and its volume go with the run.
        steps.insert(0, run.launcher.close())
    if run.session is not None:
        steps.insert(0, run.session.stop())
    for step in steps:
        try:
            await step
        except Exception:  # noqa: BLE001 — the next step runs anyway
            logger.exception("factory_runner_cleanup_failed run=%s", run.claim.run_id)
    try:
        await asyncio.to_thread(remove_run_dir, cfg.work_dir, run.dir)
    except OSError:
        logger.exception("factory_runner_run_dir_left run=%s", run.claim.run_id)
    refused = next((o for o in outcomes if isinstance(o, RunnerRefused)), None) \
        or run.events.refused
    if refused is not None:
        raise refused


__all__ = [
    "REPORT_SECONDS",
    "RUNNER_STOPPED",
    "STOP_REPORT_SECONDS",
    "CheckoutFailed",
    "LauncherFactory",
    "WorkConfig",
    "endpoint_from_claim",
    "remove_run_dir",
    "run_dir",
    "series",
    "server_permissions",
    "unpack",
    "work_claim",
]
