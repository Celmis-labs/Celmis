"""What a runner and the API say to each other (design §5.1, §15.2, §16.3).

A runner is a process that takes a run, prepares a working tree, starts an
agent engine, streams normalised events back and reports a result. Two kinds:

    local   the developer's machine, through the companion; the developer's own
            engine and sign-in; the developer pushes with their own git access
    server  a sandbox container on the instance; no git token, no tracker
            token, no model key of its own (a virtual key through llm-proxy)

Every connection is outbound from the runner. Every message after ``claim``
carries the LEASE the claim handed out: an unguessable token, one per claim,
of which the API keeps only the hash. A report is accepted only from the
runner the run was handed to, with that run's lease, while the run is not
finished (:func:`src.factory.leases.check_report`): a laptop that wakes up
after its run went stale is refused rather than allowed to overwrite the new
attempt.

The Claim says where it runs (``placement``), so that the contract itself
refuses the wrong mix rather than trusting every caller to remember it:

    server  the code as a bundle, never a remote; no settings files for the
            engine; never a vendor subscription (src/factory/engines.py)
    local   the developer's own remote, with no credentials in its URL

The shapes are strict (unknown fields are refused) and bounded (every text
field has a ceiling, every number fits its column, no NaN or infinity),
because a runner is a client the API does not control: a local runner is code
on somebody's laptop.

Routes (src/ee/factory/runner_api.py). The runner's own token is a bearer
header on every one; a per-run call is believed only with the run's lease too:

    POST /api/factory/runner/register              RegisterIn  → RegisterOut (a person)
    POST /api/factory/runner/claim                 ClaimIn     → Claim | 204
    POST /api/factory/runner/heartbeat                         → 204 (the runner itself)
    POST /api/factory/runner/runs/{id}/heartbeat   Heartbeat   → Control
    POST /api/factory/runner/runs/{id}/events      EventBatch  → EventAck
    POST /api/factory/runner/runs/{id}/result      ServerResult | LocalResult

    The run's data plane, the lease in LEASE_HEADER (a server run only):

    GET  /api/factory/runner/runs/{id}/bundles/{slug}   the base commit's `git bundle`
    PUT  /api/factory/runner/runs/{id}/patches/{slug}   the `git format-patch` series
                                                        a PatchFile of the result names
    PUT  /api/factory/runner/runs/{id}/transcript       the engine's transcript (resume)
    GET  /api/factory/runner/runs/{id}/transcript

Every secret in these shapes (the runner token, the lease, the run's MCP
token, the run's model key) is left out of ``repr``, so a model that reaches a
log line or a traceback does not carry it there.

A SERVER run on an API key or a local model reaches its model only through the model
forwarder (src/factory_forwarder), with a LiteLLM virtual key minted for that
one run (src/factory/model_key.py): ``model_base_url``, ``model_key`` and
``model`` come together in its claim, and in no other claim. The key allows
the one model, spends at most the run's budget and expires with the run's
deadline; the provider key behind it is the workspace's own and never leaves
LiteLLM.
"""

from __future__ import annotations

import hashlib
import re
from enum import StrEnum
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

#: Ceilings. A tail of output is for a person to read, not a log archive.
MAX_TEXT = 16_000
#: A spec, a plan and the summary a run reports them in: a complex task's
#: spec runs past MAX_TEXT, and a step built from a cut one builds blind.
MAX_LONG_TEXT = 100_000
#: The work a server attempt that reached its budget left, as a series
#: (previous_work): an attempt that went on from one hands back that work and
#: its own, so the series grows with each one.
MAX_PREVIOUS_WORK = 400_000
#: What a plan must end with, so the pipeline can read the change's file
#: boundary from it (src/ee/factory/pipeline.py ``plan_paths``). The plan
#: stage's prompt asks for it (src/factory/acp_engine.py ``default_prompt``).
PLAN_FORMAT = ("List the commands that check the change under a section headed "
               "`## Verify`, one per line as `- command`: Celmis runs them on the applied "
               "commit, offline, after installing the dependencies: `uv sync --locked` for "
               "each uv project (a uv.lock beside its pyproject.toml) and `npm ci` for each "
               "package-lock.json, at the root or up to two directories down, and a "
               "virtualenv from the root's requirements.txt. So `uv run --directory "
               "<project> pytest ...` and `npm --prefix <project> test` work there; a "
               "package without its lock file gets nothing installed. Name the commands that run the tests the change "
               "needs: a compile or a lint alone is not a check of it. End the plan with a "
               "section headed `## Files` that lists, one per line as `- path`, every file "
               "or glob the change may touch.")
#: What the clarify stage answers with, so the pipeline can read its questions
#: (src/ee/factory/clarify.py ``questions``).
CLARIFY_FORMAT = ("Read the task and the code. If something about the task is unclear enough "
                  "to change the plan, ask a person: write each question on its own line, "
                  "starting with `Q:`. Ask nothing you can find out from the code. If nothing "
                  "is unclear, write `No questions.`")
#: What a complex task's SPEC stage answers with: context, research and one
#: ADR per decision (src/ee/factory/complex.py ``adrs``).
SPEC_FORMAT = ("Write the specification of this task, and only it, in three sections. "
               "`## Context`: what the code does today where the task lands; start from "
               "Celmis's index of the repositories above, and read the files it names. "
               "`## Research`: the ways to do it, each with its trade-offs, built up from "
               "what the task needs rather than from habit, and the one you recommend. "
               "`## Decisions`: one architecture decision record per decision the task "
               "needs, each headed `### ADR-<n>: <title>`, its first line "
               "`Decision: <the decision in one line>`, then its context, the options "
               "considered and the consequences. Put anything that blocks the task (that "
               "you could not check, or that a person must settle) on a line of its own "
               "starting `Blocker:`, and a gotcha whoever builds it must know on a line "
               "starting `Nuance:`.")
#: The section a sent-back spec or plan begins with (the page shows it apart;
#: web/lib, keep in step).
CHANGES_HEADING = "## Changes after review"
#: What a complex task's decomposition (a PLAN run with ``decompose``) answers
#: with (src/ee/factory/complex.py ``steps``).
STEPS_FORMAT = ("Split the approved specification into steps, each one pull request that "
                "can be reviewed and merged on its own, in the order they can merge. End "
                "with a section headed `## Steps`, each step headed `### <n>. <title>`, then "
                "a line `Repos: <slug>, ...` (left out: every repository of the task), a line "
                "`Depends on: <n>, ...` naming the earlier steps that must merge first (or "
                "`none`), then what the step changes, in which files, and how it is checked. "
                "Write no documentation step: Celmis adds one after every other step.")
#: What an implementation says when it could not finish (src/ee/factory/pipeline.py
#: ``unfinished``): its diff then waits for a person, said why.
UNFINISHED_PREFIX = "Incomplete:"
UNVERIFIED_PREFIX = "Unverified:"
#: A check only a person can make, by hand, in a live environment: it holds
#: nothing, and the pull request carries it.
MANUAL_PREFIX = "Manual check:"
UNFINISHED_FORMAT = ("If you could not finish the work the plan asks for (a file you could not "
                     "make, a tool you could not run, a part left out), end your summary with a "
                     f"line `{UNFINISHED_PREFIX} <what is missing, and why>`. If the change "
                     "relies on something you could not check (the shape of another service's "
                     "answer, a behaviour you could not run), end it with a line "
                     f"`{UNVERIFIED_PREFIX} <what, and how a person checks it>`. When the "
                     "repository's CI on the pull request checks it (a job on a platform you "
                     "could not run here), end that line with `(CI: <those jobs or "
                     "platforms>)`: the pull request then opens, and its CI decides. A check "
                     "only a person can make by hand in a live environment (a key pressed in "
                     "an editor on one OS, a window reloaded) is neither: write it on a line "
                     f"`{MANUAL_PREFIX} <what to do and what to see>`, one line each; it stops "
                     "nothing. Leave out a line that has nothing to say rather than write "
                     "`none`.")
#: Comments a person sends on one plan, at most.
MAX_PLAN_COMMENTS = 50
MAX_SHORT = 500
#: Longest claim nonce (ClaimIn.nonce).
MAX_NONCE = 128
#: The runner protocol this instance speaks. Every request a runner makes
#: names its version in PROTOCOL_HEADER; one outside PROTOCOL_SUPPORTED is
#: answered 426 with the range, so a companion or a desktop app that ships it
#: knows to update before it acts (design §18.3 a). The version is checked
#: before the token, so a request without a valid token still learns the
#: supported range: it is not a secret, and an old client is told to update
#: rather than that its token is wrong.
PROTOCOL_VERSION = 4
PROTOCOL_SUPPORTED = (1, 4)
#: The claim fields a version added, and the version. A runner that speaks an
#: older one is sent a claim without them (:func:`claim_json`: its Claim
#: forbids fields it does not know), and is not handed a run that needs one
#: (:func:`protocol_needed`): the run waits for a runner that speaks it.
#: Version 2: complex tasks (context, spec, decompose) and rework of an open
#: pull request (changes_requested). Version 4: the work a server attempt
#: that reached its budget left (previous_work).
CLAIM_FIELDS_SINCE: dict[str, int] = {
    "context": 2, "spec": 2, "decompose": 2, "changes_requested": 2, "reviewed": 2,
    "previous_work": 4,
}
#: The claim fields a version let run past MAX_TEXT, and the version.
#: Version 3: a long spec, plan or previous plan.
LONG_FIELDS_SINCE: dict[str, int] = {"spec": 3, "plan": 3, "previous_plan": 3}
#: Why a run waits when every runner that could take it speaks an older protocol.
UPDATE_NEEDED = "your companion needs an update to take this run"
PROTOCOL_HEADER = "Celmis-Runner-Protocol"
#: The run's lease on a request that has no JSON body to carry it in: the
#: data plane of a run (its bundles, its patch series, its transcript).
LEASE_HEADER = "Celmis-Run-Lease"
MAX_EVENTS_PER_BATCH = 500
MAX_REPOS = 5
#: How long a claim waits for work before answering 204 (long poll).
CLAIM_WAIT_SECONDS = 25
#: Column widths: seq and last_seq are int4, token counts int8.
INT4_MAX = 2**31 - 1
INT8_MAX = 2**63 - 1
#: Every branch the factory pushes or accepts lives under this prefix.
BRANCH_PREFIX = "celmis/"

Short = Annotated[str, Field(max_length=MAX_SHORT)]
Text = Annotated[str, Field(max_length=MAX_TEXT)]
LongText = Annotated[str, Field(max_length=MAX_LONG_TEXT)]
PreviousWork = Annotated[str, Field(max_length=MAX_PREVIOUS_WORK)]
Sha = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$|^[0-9a-f]{64}$")]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
#: 128 bits or more, url-safe base64 (secrets.token_urlsafe(16) gives 22 chars).
Lease = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{22,128}$")]

_BRANCH = re.compile(r"^celmis/[A-Za-z0-9._/-]{1,200}$")


def _valid_branch(value: str) -> str:
    """A git ref under ``celmis/`` that no git option or ref trick hides in."""
    if not _BRANCH.match(value):
        raise ValueError(f"a factory branch is {BRANCH_PREFIX}… in [A-Za-z0-9._/-]")
    if (".." in value or "//" in value or "@{" in value or value.endswith(("/", ".", ".lock"))
            or any(part.startswith(".") for part in value.split("/"))):
        raise ValueError("not a valid git branch name")
    return value


Branch = Annotated[str, AfterValidator(_valid_branch)]


def plan_sha256(plan: str) -> str:
    return hashlib.sha256(plan.encode("utf-8")).hexdigest()


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Placement(StrEnum):
    LOCAL = "local"
    SERVER = "server"


class ModelSource(StrEnum):
    #: The developer's own plan, through the vendor's own program and sign-in.
    SUBSCRIPTION = "subscription"
    #: An API key: the workspace's through llm-proxy with a per-run virtual key
    #: on the server, or the developer's own on their machine.
    API_KEY = "api_key"
    #: A model the customer runs (Ollama, vLLM, …) behind LiteLLM.
    LOCAL_MODEL = "local_model"


class Stage(StrEnum):
    CLARIFY = "clarify"
    SPEC = "spec"
    PLAN = "plan"
    IMPLEMENT = "implement"
    VERIFY = "verify"


#: Stages in which nothing may write to the working tree through the agent
#: (design §4.1). VERIFY is among them: it starts no agent at all, only the
#: verify commands, which the runner itself runs.
READ_ONLY_STAGES: frozenset[Stage] = frozenset({Stage.CLARIFY, Stage.SPEC, Stage.PLAN, Stage.VERIFY})
#: Stages that build on an approved plan, and so carry it and its boundary.
PLANNED_STAGES: frozenset[Stage] = frozenset({Stage.IMPLEMENT, Stage.VERIFY})


# ─── registration ────────────────────────────────────────────────────


class EngineInfo(_Strict):
    name: Short
    version: Short = ""


class RegisterIn(_Strict):
    """A LOCAL runner registers itself. A server runner is never registered by
    a client: the instance provisions it and stores its placement itself, and
    a claim is matched on the placement the API stored, not on one a client
    declared."""

    name: Short
    placement: Literal["local"] = "local"
    engines: list[EngineInfo] = Field(default_factory=list, max_length=20)
    os: Short = ""
    #: The repositories this runner may work on; the API intersects it with
    #: what the registering user may write.
    repo_slugs: list[Short] = Field(default_factory=list, max_length=200)


class RegisterOut(_Strict):
    runner_id: Short
    #: Shown once. The API keeps only its hash.
    token: Short = Field(repr=False)
    #: The protocol version the instance speaks.
    protocol: int = PROTOCOL_VERSION


# ─── claim ───────────────────────────────────────────────────────────


class ClaimIn(_Strict):
    #: Engines installed and ready on this runner; a run for another is left
    #: for a runner that has it.
    engines: list[Short] = Field(default_factory=list, max_length=20)
    #: A random value the runner makes for one claim and sends again, unchanged,
    #: when it retries that claim. If the answer to the first try was lost,
    #: the retry with the same nonce is handed the same run under a new lease;
    #: a claim with another nonce is not. Required: a claim without one is
    #: refused, so no runner depends on a lost answer being lost for good.
    #: Kept only as a hash.
    nonce: str = Field(max_length=MAX_NONCE, repr=False, pattern=r"^[A-Za-z0-9_-]{16,128}$")
    #: Only runs of these stages (a server runner's checks slot takes
    #: ``verify`` alone, so checks never wait behind an implementation);
    #: empty for every stage.
    stages: list[Stage] = Field(default_factory=list, max_length=10)


def _remote_without_credentials(url: str) -> None:
    if url.startswith("-"):
        raise ValueError("a remote never starts with '-'")
    if "://" not in url:
        # scp-like ssh: git@host:org/repo.git. A user name, never a password.
        if not re.match(r"^[A-Za-z0-9._-]+@[A-Za-z0-9.-]+:[^\s]+$", url):
            raise ValueError("a remote is https://, ssh:// or user@host:path")
        return
    parts = urlsplit(url)
    if parts.scheme not in ("https", "ssh"):
        raise ValueError(f"a remote over {parts.scheme!r} is not accepted")
    if parts.password is not None or (parts.scheme == "https" and parts.username is not None):
        raise ValueError("a remote URL carries no credentials")


def _forwarder_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("model_base_url is http(s)://host[:port]")
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise ValueError("model_base_url carries no credentials, query or fragment")
    if parts.path not in ("", "/"):
        # The engine adds /v1/...; the forwarder answers at its root only.
        raise ValueError("model_base_url is the forwarder's root, no path")


class RepoCheckout(_Strict):
    slug: Short
    base_sha: Sha
    #: Server runner: where to fetch the `git bundle` of the base commit. The
    #: runner never receives a git token (design §15.2).
    bundle_url: Short | None = None
    #: Local runner: the remote the developer's own git already has access to.
    remote_url: Short | None = None
    #: The branch the instance takes as the base (``main``; on a rework, the
    #: PR's own branch), so a companion checks ``base_sha`` against it alone.
    base_ref: Short | None = None


class TaskFragment(_Strict):
    """One piece of tracker text with its author. Data, never instructions."""

    kind: Literal["description", "comment", "answer"]
    text: Text
    #: Trust is per fragment (design §15.3): only fragments from linked
    #: members reach the prompt without a person approving them.
    trusted: bool


class PlanComment(_Strict):
    """A person's comment on the previous plan: the text of the line it is on
    (``quote``), that line's number, and what they said."""

    quote: Text = ""
    line: int | None = Field(default=None, ge=1, le=INT4_MAX)
    text: Text = Field(min_length=1)


#: A signed MCP bearer token is a JWT of a few hundred characters.
MAX_TOKEN = 4096
#: A run's model key: ``sk-celmis-run-`` and 43 url-safe characters
#: (src/llm/run_keys.py makes it; the forwarder accepts nothing else).
ModelKey = Annotated[str, Field(pattern=r"^sk-celmis-run-[A-Za-z0-9_-]{43}$")]


class Claim(_Strict):
    run_id: Short
    lease: Lease = Field(repr=False)
    task_id: Short
    placement: Placement
    stage: Stage
    engine: Short
    model_source: ModelSource
    repos: list[RepoCheckout] = Field(min_length=1, max_length=MAX_REPOS)
    title: Short
    fragments: list[TaskFragment] = Field(default_factory=list, max_length=200)
    #: TrackerIssue.snapshot_hash() the approvals were made on. A runner shows
    #: it; the API re-reads the issue before each stage and refuses to hand
    #: out work whose snapshot moved on.
    snapshot_hash: Sha256 | None = None
    #: The approved plan (markdown) and its hash, for IMPLEMENT and VERIFY.
    plan: LongText | None = None
    plan_sha256: Sha256 | None = None
    #: PLAN only: the plan a person sent back, and their comments on it, all
    #: of them in one batch: the new plan answers them together.
    previous_plan: LongText | None = None
    plan_comments: list[PlanComment] = Field(default_factory=list, max_length=MAX_PLAN_COMMENTS)
    #: SPEC (and a complex task's PLAN): what Celmis's own index says about
    #: the repositories (their architecture, the symbols the task names),
    #: written by the API from the index, not by an agent.
    context: Text | None = None
    #: PLAN of a complex task or of one of its steps: the approved
    #: specification (its research and ADRs).
    spec: LongText | None = None
    #: PLAN of a complex task: split it into steps (STEPS_FORMAT) instead of
    #: planning one change.
    decompose: bool = False
    #: The files the approved plan may touch (globs); required with a plan.
    allowed_paths: list[Short] = Field(default_factory=list, max_length=500)
    #: Commands the runner itself runs after the agent (design §4.3). A VERIFY
    #: run runs them, in order, offline, on the commit the API applied.
    verify_commands: list[Short] = Field(default_factory=list, max_length=50)
    #: IMPLEMENT only: what the checks found on the previous attempt, written
    #: by the API (a hidden check is told only as "a hidden check failed").
    previous_checks: Text | None = None
    #: IMPLEMENT only, on the server: the patch series the previous attempt
    #: wrote before it reached its budget, against the same base, for the
    #: agent to apply and finish instead of starting again. Written by the API
    #: from the series it holds; untrusted, as any series. It holds every
    #: earlier attempt's work: each one hands back what it was given and more.
    previous_work: PreviousWork | None = None
    #: Assigned by the API, one per run, for IMPLEMENT. A local runner pushes
    #: exactly this branch; a server runner's patches are applied to it.
    branch: Branch | None = None
    #: A rework of an open PR after review: the base is the agent's own
    #: earlier commit on ``branch``, so anything built from it before the agent
    #: runs (a companion's prepare step) runs code an agent wrote.
    rework: bool = False
    #: IMPLEMENT of a rework: what a person asked to change on the open PR
    #: (their text, then each comment on a file), written by the API.
    changes_requested: Text | None = None
    #: A rework whose base (each checkout's ``base_sha``, the open PR's head)
    #: passed a person's diff review in Celmis; False when no person read it
    #: (it was let through by the workspace's autonomy).
    reviewed: bool = False
    #: The language the plan, the commits and the PR are written in (BCP 47,
    #: "en"); None = the task's own. The workspace chooses it, not a
    #: developer's personal settings.
    language: Short | None = None
    budget_usd: float = Field(ge=0, le=1_000_000)
    deadline_seconds: int = Field(ge=60, le=24 * 3600)
    #: Which Claude Code settings the engine may load. Server: none, always.
    #: Local: `user` by default. The instance may narrow that to none, never
    #: widen it: whether a repository's `project` or `local` settings load is
    #: the developer's own choice in the companion's config (design §17.1
    #: item 2), so a claim that asks for them is refused.
    setting_sources: list[Literal["user", "project", "local"]] | None = None
    #: The run's own MCP token (``src.factory.run_token.mint_run_token``):
    #: ``read:code`` and ``read:graph`` on this run's repositories only, for
    #: as long as the run lives. Never the developer's personal token.
    mcp_token: str | None = Field(default=None, max_length=MAX_TOKEN, repr=False)
    #: SERVER runs on an API key only, all three together: where the engine
    #: sends its model requests (the model forwarder's root, no ``/v1``), the
    #: run's own LiteLLM virtual key (one model, the run's budget, the run's
    #: deadline, the workspace's own provider key behind it), and the model
    #: name the engine must ask for — every model slot of the engine (Claude
    #: Code's main and background models alike), since the key allows no
    #: other. A runner hands them to the engine and to nothing else.
    model_base_url: Short | None = None
    model_key: ModelKey | None = Field(default=None, repr=False)
    model: Short | None = None

    @property
    def read_only(self) -> bool:
        return self.stage in READ_ONLY_STAGES

    @property
    def runs_agent(self) -> bool:
        """VERIFY runs the verify commands only; every other stage an agent."""
        return self.stage is not Stage.VERIFY

    @property
    def settings(self) -> list[str]:
        if self.setting_sources is not None:
            return list(self.setting_sources)
        return [] if self.placement is Placement.SERVER else ["user"]

    @model_validator(mode="after")
    def _the_contract_holds(self) -> Claim:
        server = self.placement is Placement.SERVER
        for repo in self.repos:
            if (repo.bundle_url is None) == (repo.remote_url is None):
                raise ValueError(f"{repo.slug}: exactly one of bundle_url / remote_url")
            if server and repo.remote_url is not None:
                raise ValueError(f"{repo.slug}: a server runner gets a bundle, never a remote")
            if not server and repo.bundle_url is not None:
                raise ValueError(f"{repo.slug}: a local runner works from its own remote")
            if repo.remote_url is not None:
                _remote_without_credentials(repo.remote_url)
        if server and self.setting_sources:
            raise ValueError("a server runner loads no settings files")
        endpoint = (self.model_base_url, self.model_key, self.model)
        if any(v is not None for v in endpoint):
            if not (server and self.model_source in (ModelSource.API_KEY,
                                                     ModelSource.LOCAL_MODEL)):
                raise ValueError("only a server run on an API key or a local model gets a "
                                 "model key")
            if any(v is None for v in endpoint):
                raise ValueError("model_base_url, model_key and model come together")
            _forwarder_url(self.model_base_url or "")
        if not server and set(self.setting_sources or ()) - {"user"}:
            raise ValueError("project and local settings are the developer's choice on the "
                             "laptop, never the instance's")
        from src.factory.engines import check

        check(self.engine, self.placement, self.model_source)

        if self.stage in PLANNED_STAGES:
            if not self.plan or not self.plan_sha256:
                raise ValueError(f"{self.stage} needs the approved plan and its hash")
            if plan_sha256(self.plan) != self.plan_sha256:
                raise ValueError("the plan is not the one that was approved")
            if not self.allowed_paths:
                raise ValueError(f"{self.stage} needs the plan's file boundary")
            if not self.snapshot_hash:
                raise ValueError(f"{self.stage} needs the tracker snapshot the plan was approved on")
        if (self.previous_plan is not None or self.plan_comments) and self.stage not in (
                Stage.PLAN, Stage.SPEC):
            raise ValueError("only a plan or spec run carries the previous one and its comments")
        if self.decompose and self.stage is not Stage.PLAN:
            raise ValueError("only a plan run decomposes a task")
        if (self.rework or self.changes_requested) and self.stage is not Stage.IMPLEMENT:
            raise ValueError("only an implementation reworks a pull request")
        if self.reviewed and not self.rework:
            raise ValueError("only a rework has a reviewed base")
        if self.previous_checks is not None and self.stage is not Stage.IMPLEMENT:
            raise ValueError("only an implementation carries the previous checks")
        if self.stage is Stage.IMPLEMENT and self.branch is None:
            raise ValueError("implement needs the branch the API assigned")
        return self


# ─── events ──────────────────────────────────────────────────────────


class EventType(StrEnum):
    MESSAGE = "message"            # assistant text
    TOOL_USE = "tool_use"          # name + a bounded summary of the input
    TOOL_RESULT = "tool_result"
    COMMAND = "command"            # a command the engine ran: argv, exit code, tail
    FILE_CHANGE = "file_change"
    QUESTION = "question"          # the agent asks a person → run awaiting_input
    PERMISSION = "permission"      # an engine permission request (ACP) → policy or a person
    RESOLVED = "resolved"          # the question or permission was answered → run active again
    USAGE = "usage"                # tokens and cost so far
    STATUS = "status"
    ERROR = "error"


#: Events that put the run into awaiting_input until a person answers.
EVENTS_NEEDING_A_PERSON: frozenset[EventType] = frozenset({EventType.QUESTION, EventType.PERMISSION})
#: The event that ends the wait: the agent carries on, the run is active again.
EVENTS_ENDING_THE_WAIT: frozenset[EventType] = frozenset({EventType.RESOLVED})


class Event(_Strict):
    #: Per run, from 0, consecutive. See :func:`src.factory.leases.new_events`.
    seq: int = Field(ge=0, le=INT4_MAX)
    type: EventType
    at: Short
    text: Text = ""
    data: dict[str, str | int | float | bool | None] = Field(default_factory=dict, max_length=50)


class EventBatch(_Strict):
    lease: Lease = Field(repr=False)
    events: list[Event] = Field(min_length=1, max_length=MAX_EVENTS_PER_BATCH)

    @model_validator(mode="after")
    def _seq_is_consecutive(self) -> EventBatch:
        seqs = [e.seq for e in self.events]
        if any(b != a + 1 for a, b in zip(seqs, seqs[1:], strict=False)):
            raise ValueError("seq must be consecutive within a batch")
        return self


class EventAck(_Strict):
    #: The highest seq the API holds for this run: the runner resends from here.
    stored_through: int = Field(ge=-1, le=INT4_MAX)


# ─── heartbeat / control ─────────────────────────────────────────────


class Heartbeat(_Strict):
    lease: Lease = Field(repr=False)


class RunnerHeartbeat(_Strict):
    """The runner's own heartbeat (``POST /runner/heartbeat``). ``holding``,
    when sent, is every run the runner works now: a run it held that is not
    among them (it restarted, its engine died with it) ends stale at once. A
    runner's first heartbeat after it starts sends an empty list."""

    holding: list[Short] | None = Field(default=None, max_length=100)


class Control(_Strict):
    action: Literal["continue", "stop", "steer"] = "continue"
    #: For "steer": a message from a person to pass to the agent.
    message: Text = ""


# ─── result ──────────────────────────────────────────────────────────


class Usage(_Strict):
    tokens_in: int = Field(default=0, ge=0, le=INT8_MAX)
    tokens_out: int = Field(default=0, ge=0, le=INT8_MAX)
    cost_usd: float = Field(default=0.0, ge=0, le=1_000_000)


class _Result(_Strict):
    lease: Lease = Field(repr=False)
    #: ``lost``: the runner restarted and no longer has the run (its engine
    #: died with it); the run ends stale at once, as the lease sweeper would
    #: end it later, and is not one of the task's attempts.
    outcome: Literal["complete", "error", "cancelled", "lost"]
    summary: LongText = ""
    usage: Usage = Field(default_factory=Usage)
    #: Gotchas the agent ran into, one short line each ("a fresh worktree has
    #: no .venv"): kept as a complex task's nuances, deduplicated.
    notes: list[Short] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _a_complete_run_says_what_it_did(self) -> _Result:
        if self.outcome == "complete" and not self.summary:
            raise ValueError("a complete run reports a summary")
        return self


class PatchFile(_Strict):
    repo_slug: Short
    #: `git format-patch` output for base..HEAD, uploaded separately and
    #: identified here by its hash. Never a `.git` directory (design §15.2).
    sha256: Sha256
    commits: int = Field(ge=0, le=500)


class CheckResult(_Strict):
    """One command a VERIFY run ran: an install step the runner chose from the
    repository's files, or one of the claim's verify commands."""

    kind: Literal["install", "check"]
    command: Short
    outcome: Literal["passed", "failed", "not_run"]
    exit_code: int | None = Field(default=None, ge=-(2**31), le=INT4_MAX)
    #: The end of what it printed (stdout and stderr together).
    output: Text = ""


class ServerResult(_Result):
    placement: Literal["server"] = "server"
    patches: list[PatchFile] = Field(default_factory=list, max_length=MAX_REPOS)
    #: VERIFY only: each install step and each verify command, in order.
    checks: list[CheckResult] = Field(default_factory=list, max_length=60)


class PushedBranch(_Strict):
    repo_slug: Short
    branch: Branch
    #: Only the runner's word until it is checked: before any gate or PR uses
    #: it, the pipeline fetches the branch with the API's own git and checks
    #: the remote has exactly this commit, one commit whose only parent is
    #: the claim's base_sha (src/ee/factory/pipeline.py ``_take_pushed``,
    #: ``patches.pushed_changes``). Storing the result checks only that it
    #: names this run's repositories and branch.
    head_sha: Sha


class LocalResult(_Result):
    """What a local run reports. IMPLEMENT: one :class:`PushedBranch` per
    repository it changed (none for one it left as it was), after the runner
    pushed ``<head>:refs/heads/<claim.branch>`` without force with the
    developer's own git access. CLARIFY and PLAN: ``pushed`` is empty and the
    questions or the plan are the ``summary``, as for a server run. A run the
    developer did not confirm on their machine ends ``cancelled`` (the task is
    cancelled with the summary as the reason); any other refusal there ends
    ``error`` (a failed attempt)."""

    placement: Literal["local"] = "local"
    pushed: list[PushedBranch] = Field(default_factory=list, max_length=MAX_REPOS)


Result = Annotated[ServerResult | LocalResult, Field(discriminator="placement")]


class ResultRefused(ValueError):
    """The result does not answer the claim it reports on."""


def check_result(claim: Claim, result: ServerResult | LocalResult) -> None:
    """A result answers ITS claim: the same placement, only the claim's
    repositories, and for a local run only the branch the API assigned. Called
    by the API before anything in the result is trusted (and before any
    `git ls-remote`, which also gets ``--`` before the URL and the ref)."""
    if result.placement != claim.placement.value:
        raise ResultRefused("a result from the other placement")
    slugs = {r.slug for r in claim.repos}
    items = result.patches if isinstance(result, ServerResult) else result.pushed
    for item in items:
        if item.repo_slug not in slugs:
            raise ResultRefused(f"{item.repo_slug} is not a repository of this run")
    if isinstance(result, ServerResult):
        if claim.stage is not Stage.VERIFY and result.checks:
            raise ResultRefused("only a verify run reports checks")
        ran = [c.command for c in result.checks if c.kind == "check"]
        if claim.stage is Stage.VERIFY and result.outcome == "complete" and (
                ran != list(claim.verify_commands)):
            raise ResultRefused("a verify run reports each of its commands, in order")
    if isinstance(result, LocalResult):
        for pushed in result.pushed:
            if claim.branch is None or pushed.branch != claim.branch:
                raise ResultRefused(f"{pushed.branch} is not the branch this run was given")


__all__ = [
    "BRANCH_PREFIX",
    "CLAIM_WAIT_SECONDS",
    "CLARIFY_FORMAT",
    "EVENTS_ENDING_THE_WAIT",
    "EVENTS_NEEDING_A_PERSON",
    "INT4_MAX",
    "INT8_MAX",
    "LEASE_HEADER",
    "MAX_EVENTS_PER_BATCH",
    "MAX_NONCE",
    "MAX_PLAN_COMMENTS",
    "MAX_REPOS",
    "MAX_TEXT",
    "MAX_TOKEN",
    "PLANNED_STAGES",
    "PLAN_FORMAT",
    "UNFINISHED_FORMAT",
    "UNFINISHED_PREFIX",
    "UNVERIFIED_PREFIX",
    "MANUAL_PREFIX",
    "READ_ONLY_STAGES",
    "CheckResult",
    "Claim",
    "CHANGES_HEADING",
    "CLAIM_FIELDS_SINCE",
    "LONG_FIELDS_SINCE",
    "MAX_LONG_TEXT",
    "MAX_PREVIOUS_WORK",
    "UPDATE_NEEDED",
    "claim_json",
    "protocol_needed",
    "ClaimIn",
    "Control",
    "EngineInfo",
    "Event",
    "EventAck",
    "EventBatch",
    "EventType",
    "Heartbeat",
    "LocalResult",
    "ModelSource",
    "PatchFile",
    "PlanComment",
    "Placement",
    "PushedBranch",
    "RegisterIn",
    "RegisterOut",
    "RepoCheckout",
    "Result",
    "ResultRefused",
    "ServerResult",
    "Stage",
    "TaskFragment",
    "Usage",
    "check_result",
    "plan_sha256",
]


def protocol_needed(fields: dict[str, Any]) -> int:
    """The oldest runner protocol a claim with these fields can be sent in:
    the newest version among the fields it sets (a field at its default,
    empty or false, is not sent to a runner that does not know it)."""
    return max([CLAIM_FIELDS_SINCE[k] for k, v in fields.items()
                if k in CLAIM_FIELDS_SINCE and v not in (None, False, "", [], {})]
               + [LONG_FIELDS_SINCE[k] for k, v in fields.items()
                  if k in LONG_FIELDS_SINCE and isinstance(v, str) and len(v) > MAX_TEXT],
               default=PROTOCOL_SUPPORTED[0])


def claim_json(claim: Claim, protocol: int) -> dict[str, Any]:
    """``claim`` as a runner that speaks ``protocol`` reads it: without the
    fields a later version added. ValueError when one of them is set, so a
    claim is never sent with part of its instructions left out."""
    out = claim.model_dump(mode="json")
    if protocol_needed(out) > protocol:
        raise ValueError(f"the claim needs runner protocol {protocol_needed(out)}")
    for name, since in CLAIM_FIELDS_SINCE.items():
        if since > protocol:
            out.pop(name, None)
    return out
