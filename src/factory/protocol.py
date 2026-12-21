"""What a runner and the API say to each other (design §5.1, §15.2, §16.3).

A runner is a process that takes a run, prepares a working tree, starts an
agent engine, streams normalised events back and reports a result. Two kinds:

    local   the developer's machine, through the companion; the developer's own
            engine and sign-in; the developer pushes with their own git access
    server  a sandbox container on the instance; no git token, no tracker
            token, no model key of its own (a virtual key through llm-proxy)

Every connection is outbound from the runner. Every message after ``claim``
carries the LEASE the claim handed out: a laptop that wakes up after its run
went stale, and reports an old attempt, is refused rather than allowed to
overwrite the new one.

The shapes are strict (unknown fields are refused) and bounded (every text
field has a ceiling), because a runner is a client the API does not control:
a local runner is code on somebody's laptop.

Routes, for orientation (implemented with the server runner):

    POST /api/factory/runners/register      RegisterIn      → RegisterOut
    POST /api/factory/runners/{id}/claim    ClaimIn         → Claim | 204
    POST /api/factory/runs/{id}/events      EventBatch      → EventAck
    POST /api/factory/runs/{id}/heartbeat   Heartbeat       → Control
    POST /api/factory/runs/{id}/result      ServerResult | LocalResult
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

#: Ceilings. A tail of output is for a person to read, not a log archive.
MAX_TEXT = 16_000
MAX_SHORT = 500
MAX_EVENTS_PER_BATCH = 500
MAX_REPOS = 5
#: How long a claim waits for work before answering 204 (long poll).
CLAIM_WAIT_SECONDS = 25

Short = Annotated[str, Field(max_length=MAX_SHORT)]
Text = Annotated[str, Field(max_length=MAX_TEXT)]
Sha = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$|^[0-9a-f]{64}$")]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Placement(StrEnum):
    LOCAL = "local"
    SERVER = "server"


class Stage(StrEnum):
    CLARIFY = "clarify"
    SPEC = "spec"
    PLAN = "plan"
    IMPLEMENT = "implement"
    VERIFY = "verify"


#: Stages in which the agent may read but not write (design §4.1).
READ_ONLY_STAGES: frozenset[Stage] = frozenset({Stage.CLARIFY, Stage.SPEC, Stage.PLAN})


# ─── registration ────────────────────────────────────────────────────


class EngineInfo(_Strict):
    name: Short
    version: Short = ""


class RegisterIn(_Strict):
    name: Short
    placement: Placement
    engines: list[EngineInfo] = Field(default_factory=list, max_length=20)
    os: Short = ""
    #: The repositories this runner may work on; the API intersects it with
    #: what the registering user may write.
    repo_slugs: list[Short] = Field(default_factory=list, max_length=200)


class RegisterOut(_Strict):
    runner_id: Short
    #: Shown once. The API keeps only its hash.
    token: Short


# ─── claim ───────────────────────────────────────────────────────────


class ClaimIn(_Strict):
    #: Engines installed and ready on this runner; a run for another is left
    #: for a runner that has it.
    engines: list[Short] = Field(default_factory=list, max_length=20)


class RepoCheckout(_Strict):
    slug: Short
    base_sha: Sha
    #: Server runner: where to fetch the `git bundle` of the base commit. The
    #: runner never receives a git token (design §15.2).
    bundle_url: Short | None = None
    #: Local runner: the remote the developer's own git already has access to.
    remote_url: Short | None = None


class TaskFragment(_Strict):
    """One piece of tracker text with its author. Data, never instructions."""

    kind: Literal["description", "comment", "answer"]
    text: Text
    #: Trust is per fragment (design §15.3): only fragments from linked
    #: members reach the prompt without a person approving them.
    trusted: bool


class Claim(_Strict):
    run_id: Short
    lease: int = Field(ge=1)
    task_id: Short
    stage: Stage
    engine: Short
    model_source: Short
    repos: list[RepoCheckout] = Field(min_length=1, max_length=MAX_REPOS)
    title: Short
    fragments: list[TaskFragment] = Field(default_factory=list, max_length=200)
    #: The approved plan (markdown), for IMPLEMENT and VERIFY.
    plan: Text | None = None
    #: The files the approved plan may touch (globs); empty = no plan yet.
    allowed_paths: list[Short] = Field(default_factory=list, max_length=500)
    #: Commands the runner itself runs after the agent (design §4.3).
    verify_commands: list[Short] = Field(default_factory=list, max_length=50)
    budget_usd: float = Field(ge=0)
    deadline_seconds: int = Field(ge=60, le=24 * 3600)
    #: Local runner only: which Claude Code settings it may load. `user` by
    #: default, never the cloned branch's project settings unless the
    #: workspace policy allows it (design §16.2).
    setting_sources: list[Literal["user", "project", "local"]] = Field(
        default_factory=lambda: ["user"])

    @property
    def read_only(self) -> bool:
        return self.stage in READ_ONLY_STAGES

    @model_validator(mode="after")
    def _one_way_to_get_the_code(self) -> Claim:
        for repo in self.repos:
            if (repo.bundle_url is None) == (repo.remote_url is None):
                raise ValueError(f"{repo.slug}: exactly one of bundle_url / remote_url")
        if self.stage in (Stage.IMPLEMENT, Stage.VERIFY) and not self.plan:
            raise ValueError(f"{self.stage} needs the approved plan")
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
    USAGE = "usage"                # tokens and cost so far
    STATUS = "status"
    ERROR = "error"


#: Events that put the run into awaiting_input until a person answers.
EVENTS_NEEDING_A_PERSON: frozenset[EventType] = frozenset({EventType.QUESTION, EventType.PERMISSION})


class Event(_Strict):
    #: Per run, from 0, strictly increasing. The API stores (run_id, seq) once,
    #: so a batch re-sent after a timeout is harmless.
    seq: int = Field(ge=0)
    type: EventType
    at: Short
    text: Text = ""
    data: dict[str, str | int | float | bool | None] = Field(default_factory=dict, max_length=50)


class EventBatch(_Strict):
    lease: int = Field(ge=1)
    events: list[Event] = Field(min_length=1, max_length=MAX_EVENTS_PER_BATCH)

    @model_validator(mode="after")
    def _seq_increases(self) -> EventBatch:
        seqs = [e.seq for e in self.events]
        if any(b <= a for a, b in zip(seqs, seqs[1:], strict=False)):
            raise ValueError("seq must strictly increase within a batch")
        return self


class EventAck(_Strict):
    #: The highest seq the API holds for this run: the runner resends from here.
    stored_through: int = Field(ge=-1)


# ─── heartbeat / control ─────────────────────────────────────────────


class Heartbeat(_Strict):
    lease: int = Field(ge=1)


class Control(_Strict):
    action: Literal["continue", "stop", "steer"] = "continue"
    #: For "steer": a message from a person to pass to the agent.
    message: Text = ""


# ─── result ──────────────────────────────────────────────────────────


class Usage(_Strict):
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)


class _Result(_Strict):
    lease: int = Field(ge=1)
    outcome: Literal["complete", "error", "cancelled"]
    summary: Text = ""
    usage: Usage = Field(default_factory=Usage)


class PatchFile(_Strict):
    repo_slug: Short
    #: `git format-patch` output for base..HEAD, uploaded separately and
    #: identified here by its hash. Never a `.git` directory (design §15.2).
    sha256: Sha256
    commits: int = Field(ge=0, le=500)


class ServerResult(_Result):
    placement: Literal["server"] = "server"
    patches: list[PatchFile] = Field(default_factory=list, max_length=MAX_REPOS)

    @model_validator(mode="after")
    def _writes_come_as_patches(self) -> ServerResult:
        if self.outcome == "complete" and not self.summary:
            raise ValueError("a complete run reports a summary")
        return self


class PushedBranch(_Strict):
    repo_slug: Short
    branch: Short
    #: The API checks the remote has exactly this commit before trusting it.
    head_sha: Sha


class LocalResult(_Result):
    placement: Literal["local"] = "local"
    pushed: list[PushedBranch] = Field(default_factory=list, max_length=MAX_REPOS)

    @model_validator(mode="after")
    def _a_complete_run_says_what_it_did(self) -> LocalResult:
        if self.outcome == "complete" and not self.summary:
            raise ValueError("a complete run reports a summary")
        return self


Result = Annotated[ServerResult | LocalResult, Field(discriminator="placement")]


__all__ = [
    "CLAIM_WAIT_SECONDS",
    "EVENTS_NEEDING_A_PERSON",
    "MAX_EVENTS_PER_BATCH",
    "MAX_REPOS",
    "MAX_TEXT",
    "READ_ONLY_STAGES",
    "Claim",
    "ClaimIn",
    "Control",
    "EngineInfo",
    "Event",
    "EventAck",
    "EventBatch",
    "EventType",
    "Heartbeat",
    "LocalResult",
    "PatchFile",
    "Placement",
    "PushedBranch",
    "RegisterIn",
    "RegisterOut",
    "RepoCheckout",
    "Result",
    "ServerResult",
    "Stage",
    "TaskFragment",
    "Usage",
]
