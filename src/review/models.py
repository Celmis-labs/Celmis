"""PR Review domain model — provider-agnostic.

Universal data structures that abstract over GitHub/GitLab/Bitbucket diffs +
findings + verdicts. Provider-specific code converts raw API responses into
these types.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

# The one shape every runtime adjustment travels in — see the block above it
# in src/llm/capabilities.py. Imported here, in the domain model, because the
# batch is where the agents' adjustments are merged and where the PR comment
# reads them from; capabilities.py imports litellm only inside its probes, so
# this costs the domain model nothing at import.
from src.llm.capabilities import (
    ADJUST_CLAMPED,
    ADJUST_DROPPED,
    ADJUST_SWAPPED,
    PARAM_MAX_OUTPUT_TOKENS,
    PARAM_MODEL,
    PARAM_REASONING,
    PARAM_TEMPERATURE,
    ParameterAdjustment,
    adjustment_as_dict,
)
from src.review import messages


class FindingSeverity(StrEnum):
    """Review finding severity (industry standard 4-level)."""

    INFO = "info"          # nitpick / style suggestion
    WARNING = "warning"    # quality issue, not blocker
    ERROR = "error"        # likely bug
    CRITICAL = "critical"  # security / data-loss risk


#: Severity as a number, higher = worse. The per-repo comment threshold
#: (`RepoReviewPolicy.comment_min_severity`) compares against this; the
#: prefilter's sort keeps its own order in agents/verifier.py.
SEVERITY_RANK: dict[str, int] = {
    "info": 0, "warning": 1, "error": 2, "critical": 3,
}


def severity_value(severity: object) -> str:
    """'warning' for FindingSeverity.WARNING and for 'WARNING' alike — the
    plain lowercase word, whatever shape the finding carried it in."""
    return str(getattr(severity, "value", severity) or "").strip().lower()


class ReviewVerdict(StrEnum):
    """Overall PR verdict — analog GitHub review event."""

    APPROVE = "approve"          # all clean, no blockers
    REQUEST_CHANGES = "changes"  # ≥1 critical/error finding
    COMMENT = "comment"          # findings present but not blockers
    SKIPPED = "skipped"          # nothing reviewed (draft / no hunks / all filtered)


class ReviewRunStatus(StrEnum):
    """Lifecycle of a persisted review run.

    These are the strings `ReviewRun.status` (src/api/review_runs.py) has
    always held; PARTIAL and SKIPPED are the additions. Each is deliberately a
    member of the SAME vocabulary rather than a second flag beside it, because
    every consumer that already switches on status — the metrics gauge, the
    history row, a future re-run command — then has to acknowledge the case
    instead of quietly bucketing it with COMPLETE.

    PARTIAL means what Kodus calls PARTIAL_ERROR: the pipeline never aborted,
    every comment it did produce was posted, and a stage is missing from the
    answer. That is not FAILED — a failed run produced no answer at all — and
    it must not be COMPLETE, because "complete" is the word the product uses
    when it has actually looked everywhere.

    FAILED is reached two ways. The pipeline can raise, in which case the row
    is written by the caller's except-branch and carries an `error_message`.
    Or every stage it dispatched can come back empty-handed, which raises
    nothing — the run finishes normally with no signal in it. That second
    shape used to read back as PARTIAL, i.e. "one stage is missing" for a
    review in which no stage was present, so see `ReviewBatch.nothing_ran`.

    SKIPPED means no stage was ever dispatched, so there is no review for this
    row to be the status of. It used to read back as COMPLETE — both rosters
    empty, nothing failed, therefore "complete" — which is how a repository
    whose policy lists every agent in `disabled_agents` put a green tick and
    an APPROVE verdict on every pull request nothing had looked at. It is not
    FAILED, because nothing errored; it must not be COMPLETE for the same
    reason PARTIAL must not be: "complete" is the word the product uses when
    it has actually looked.
    """

    QUEUED = "queued"
    RUNNING = "running"
    #: Waiting for the review model to come back (a job parked in the queue's
    #: deferred list). Not finished, not failed: the review runs again by itself.
    DEFERRED = "deferred"
    COMPLETE = "complete"
    PARTIAL = "partial"
    SKIPPED = "skipped"
    FAILED = "failed"


class HunkSide(StrEnum):
    """Diff side — for line numbers context."""

    LEFT = "left"    # removed line — old file
    RIGHT = "right"  # added line — new file (most comments go here)
    BOTH = "both"    # context line


@dataclass
class Hunk:
    """One @@ hunk in a unified diff."""

    file_path: str           # new path (post-change); old path if file deleted
    old_file_path: str       # before change (= file_path for modified files)
    old_start: int           # line in the old file (1-indexed)
    old_count: int
    new_start: int
    new_count: int
    content: str             # full hunk text including the '@@' header
    is_binary: bool = False
    is_new_file: bool = False
    is_deleted_file: bool = False
    is_renamed: bool = False

    @property
    def added_lines(self) -> int:
        """Number of '+' lines — a proxy for review effort."""
        return sum(1 for line in self.content.split("\n") if line.startswith("+") and not line.startswith("+++"))

    @property
    def removed_lines(self) -> int:
        return sum(1 for line in self.content.split("\n") if line.startswith("-") and not line.startswith("---"))


@dataclass
class ScopeInfo:
    """What an INCREMENTAL review read: only the commits since the last
    reviewed one. Present on `PullRequest.scope` for such a run, None for a
    full review.

    While it is set, `PullRequest.raw_diff` / `hunks` hold the increment (what
    the agents read); the whole PR's diff is kept here, because the comments
    must anchor on lines the PR's diff shows and the issue ledger must hash
    the whole PR (see `PullRequest.anchor_hunks` / `whole_diff`).
    """

    base_sha: str                 # the last reviewed commit the increment starts from
    new_commits: int = 0          # commits of the PR that are new since then
    reason: str = ""              # a sentence for the run's scope stage
    full_raw_diff: str = ""       # the whole PR's diff
    full_hunks: list[Hunk] = field(default_factory=list)
    #: path -> lines of the OLD side the increment removed or replaced (1-based).
    removed_lines: dict[str, set[int]] = field(default_factory=dict)
    #: paths the increment deleted outright.
    deleted_files: set[str] = field(default_factory=set)
    #: the files the WHOLE PR skipped (lockfiles, binaries, ignore globs);
    #: while the scope is set `PullRequest.skipped_files` holds the increment's.
    full_skipped_files: list[str] = field(default_factory=list)


@dataclass
class PullRequest:
    """Provider-agnostic PR representation."""

    provider: str            # 'github' | 'gitlab' | 'bitbucket'
    repo: str                # owner/name or slug
    number: int              # PR number / MR iid / PR id
    title: str
    description: str
    author: str              # login
    base_ref: str            # target branch (e.g. 'main')
    base_sha: str
    head_ref: str            # source branch
    head_sha: str
    state: str               # 'open' | 'closed' | 'merged' | 'draft'
    is_draft: bool = False
    url: str = ""            # web URL for the PR
    #: True / False when the provider said whether the repository is private,
    #: None when it did not. A public repository's pull request text is a
    #: stranger's, which decides what of the Jira site a review may echo.
    repo_private: bool | None = None
    hunks: list[Hunk] = field(default_factory=list)
    raw_diff: str = ""       # unified diff text (for debugging / fallback parsing)
    skipped_files: list[str] = field(default_factory=list)
    # Files filtered out during diff parsing (skip_patterns / binary / too-large)
    # How many changed files the PROVIDER says this PR has, when it was asked
    # (GitHub `changed_files`, GitLab `changes_count`, Bitbucket's diffstat —
    # the last only when the diff came back empty). None = not known. The
    # orchestrator uses it to tell "nothing to review" (0) from "the diff was
    # lost on the way" (> 0 with an empty diff).
    reported_files: int | None = None
    #: Set for an incremental review (see `ScopeInfo`); None = the whole PR.
    scope: ScopeInfo | None = None

    @property
    def anchor_hunks(self) -> list[Hunk]:
        """The hunks a comment may be anchored on: the WHOLE PR's, also when
        the agents only read an increment (the provider validates an anchor
        against the PR's diff, not against the increment)."""
        return self.scope.full_hunks if self.scope is not None else self.hunks

    @property
    def whole_diff(self) -> str:
        """The whole PR's diff text, also when `raw_diff` holds an increment."""
        return self.scope.full_raw_diff if self.scope is not None else self.raw_diff

    @property
    def is_incremental(self) -> bool:
        return self.scope is not None

    @property
    def repo_slug(self) -> str:
        """Slug-safe identifier — for CACHE KEYS, not for addresses.

        Always prefixed, so two providers cannot collide in one cache. That is
        not what the rest of the product is keyed on: clones, vaults, graphs,
        review policies and group membership all use `ParsedRepo.slug`, which
        drops the prefix for Bitbucket and Generic. Use `local_slug` to reach
        any of them.
        """
        return f"{self.provider}_{self.repo.replace('/', '-')}"

    @property
    def local_slug(self) -> str:
        """The slug this repository was actually registered and cloned under.

        Asks the canonical parser rather than rebuilding the rule, because the
        rule has an exception — Bitbucket and Generic carry no provider prefix,
        for clones that predate it — and a second copy of a rule with an
        exception is a second chance to miss it. Every Bitbucket review lost
        its policy, its vault, its clone and its group this way: four lookups
        against an address nothing was ever written to, each answering with a
        silent default.
        """
        from src.sync.git_providers import parse_repo_url

        try:
            return parse_repo_url(f"{self.provider}:{self.repo}").slug
        except Exception:  # noqa: BLE001
            return self.repo_slug

    @property
    def total_added_lines(self) -> int:
        return sum(h.added_lines for h in self.hunks)

    @property
    def total_removed_lines(self) -> int:
        return sum(h.removed_lines for h in self.hunks)

    @property
    def changed_files(self) -> list[str]:
        # Preserves order, dedupes
        seen: set[str] = set()
        out: list[str] = []
        for h in self.hunks:
            if h.file_path not in seen:
                seen.add(h.file_path)
                out.append(h.file_path)
        return out


@dataclass
class TemplateText:
    """The fixed text a finder wrote into a finding, kept to be said again.

    A finder that fills in a template (a structural rule, a dependency
    advisory, a breaking-change notice) writes English, and the English is what
    the issue fingerprint is made of — a title that changed with the review
    language would make the same finding a new one. The pull request is shown
    the same finding in the review language instead: `key` and `args` name the
    template and what filled it, and `title`, `body` and `suggestion` are the
    English as written, so `src.review.finding_text` can find them again inside
    a body that was merged with another agent's and put the translation in
    their place.
    """

    key: str
    args: dict[str, Any] = field(default_factory=dict)
    title: str = ""
    body: str = ""
    suggestion: str | None = None


@dataclass
class Finding:
    """One review finding — mapped to a provider comment."""

    file_path: str           # new file path (where comment goes)
    line: int                # 1-indexed line in the new file (or old if deleted line)
    side: HunkSide = HunkSide.RIGHT
    severity: FindingSeverity = FindingSeverity.WARNING
    title: str = ""          # short summary (1-line)
    body: str = ""           # markdown body — full explanation
    suggestion: str | None = None  # optional fix hint — prose or a snippet, never applied as-is
    agent: str = ""          # 'defect' | 'contract' | 'security' | 'performance' | 'business_logic' | … — provenance; `src.review.categories` maps it to a category
    rule_id: str = ""        # stable ID for dedup (e.g. 'arch.unused-import')
    confidence: float = 0.7  # 0.0-1.0 — used by verifier for FP filtering
    #: The agent's one-sentence derivation, written BEFORE the finding: the
    #: line, the value, and what happens. Borrowed from the tool ranked first
    #: on the Martian benchmark, which reports a 51% drop in false positives
    #: without losing recall from exactly this ordering — a model made to
    #: state its evidence first cannot assert a conclusion it has none for.
    #: Empty means the agent predates the field or had nothing to say.
    reasoning: str = ""
    #: How this finding was arrived at, which is a different question from how
    #: sure we are about it.
    #:
    #: `proven` — produced by reading files. A structural rule that matched, a
    #: constant found hardcoded in a sibling repository, a lock file that does
    #: not match its manifest. It carries a file, a line and the text, and a
    #: reader agrees or disagrees in seconds.
    #: `inferred` — a language model's judgement. Often right, occasionally
    #: not, and never checkable at a glance.
    #:
    #: `confidence` cannot express this. A float mixes "the grep matched" with
    #: "the model felt strongly", and once they share a scale the UI has no
    #: honest way to separate them — which matters because 20% false positives
    #: is where people stop reading a tool at all. Keeping the proven findings
    #: in their own section is what protects them from the inferred ones'
    #: reputation.
    evidence_kind: str = "inferred"
    #: The exact replacement for lines `line`..`suggested_end_line` of the new
    #: file — whole lines, indentation included — when the agent is certain
    #: of one. `suggestion` is a hint a human reads; this is text a provider
    #: may offer as a one-click commit (GitHub/GitLab suggestion blocks, when
    #: the repository's `committable_suggestions` is on). The structural rules
    #: ship prose hints such as "=== / !==", which is why the two are separate
    #: fields: a hint rendered as a committable block commits the prose.
    suggested_code: str | None = None
    #: Last new-file line the replacement covers; None means `line` alone.
    suggested_end_line: int | None = None
    #: The title of the review rule (/admin/review-rules) this finding is a
    #: violation of, as the agent cited it; "" when it cites none. The
    #: orchestrator keeps it only when it names a rule in force for this
    #: review (`_cite_review_rules`), so a free-form id an agent writes into
    #: the same field never reads as a citation.
    rule: str = ""
    #: Set by a finder that fills in a fixed template; see `TemplateText`.
    #: Nothing reads `title`, `body` or `suggestion` differently for it: the
    #: stored finding, the fingerprint and the run record stay in English, and
    #: only the text posted to the pull request is swapped.
    template: TemplateText | None = None

    @property
    def is_proven(self) -> bool:
        return self.evidence_kind == "proven"

    @property
    def is_program_written(self) -> bool:
        """Written by a program, not by a model: the language check leaves it
        alone, since its title feeds the fingerprint and its text is said in
        the review language by its template instead."""
        return self.is_proven or self.template is not None

    @property
    def dedup_key(self) -> tuple[str, int, str]:
        """Match similar findings across multiple agents."""
        return (self.file_path, self.line, self.rule_id)


#: Allowed words for the PR-action settings with a fixed vocabulary.
SUMMARY_TARGETS = ("comment", "description")
SUMMARY_ON_NEW_COMMITS = ("nothing", "append", "replace")
SUMMARY_EXISTING_DESCRIPTION = ("append", "complement", "replace")
COMPLETED_COMMENTS = ("completed", "classic")


@dataclass
class PRActions:
    """What the review may DO on the pull request beyond commenting.

    Resolved once per review from the repository policy (repo > workspace >
    built-in, see `pr_actions.pr_actions_from_policy`) and carried on the
    batch so the providers, which only ever see the batch, can read it. The
    defaults are the built-in ones: comment only — no approval, no request
    for changes, no committable suggestions, the summary in a comment.
    """

    approve_when_clean: bool = False
    request_changes_on_critical: bool = False
    status_feedback: bool = True
    committable_suggestions: bool = False
    #: Post the `celmis/breaking-change` commit status on the PR head.
    breaking_change_gate: bool = False
    summary_target: str = "comment"
    summary_on_new_commits: str = "replace"
    summary_existing_description: str = "append"
    message_started: str | None = None
    message_finished_header: str | None = None
    #: "completed" writes the "Code Review Completed" comment; "classic" keeps
    #: the summary layout of earlier releases. A hand-built batch stays
    #: classic, so a test's comment does not change underneath it; the
    #: orchestrator reads the repository's setting (built-in: completed).
    completed_comment: str = "classic"
    #: List the bot's commands in the completed comment.
    commands_guide_enabled: bool = False
    #: Commands this repository's settings turn off (chat, remember,
    #: business-logic): the guide does not list them.
    guide_commands_off: tuple[str, ...] = ()

    @property
    def manages_review_state(self) -> bool:
        """True when this review may approve or block — and so must also be
        the one to take an earlier approval or block back."""
        return self.approve_when_clean or self.request_changes_on_critical


#: Where a summary section may be shown.
SECTION_TARGETS = frozenset({"comment", "description"})


@dataclass(frozen=True)
class SummarySection:
    """One block of the review summary, owned by whichever stage produced it.

    The comment and the pull request description both render their extra
    blocks from `ReviewBatch.summary_sections`, ordered by `order` (lower
    first), so a later stage (the earlier-issues line, the incremental banner,
    the requirements check) adds a section instead of editing the composers.
    `markdown` is provider-neutral (no raw HTML); `targets` says which of the
    two surfaces shows it.
    """

    key: str
    order: int
    markdown: str
    targets: frozenset[str] = SECTION_TARGETS


@dataclass
class EarlierIssues:
    """What the "Resolve earlier issues" stage found out about the backlog.

    `resolved` is what the completed comment names ([{id, title, file, pr,
    sha}]); `resolutions` are the `issues.Resolution` rows the ledger writes
    after the run (the stage itself writes nothing, so a dry run leaves the
    ledger alone); the counts say how much of the backlog was looked at.
    """

    resolved: list[dict] = field(default_factory=list)
    resolutions: list = field(default_factory=list)
    still_open: int = 0
    unreadable: int = 0
    skipped_budget: int = 0
    llm_calls: int = 0
    #: The repository's `issues_announce_resolved`: show the list in the comment.
    announce: bool = True


@dataclass
class ReviewBatch:
    """All findings + summary for a PR — atomic unit for posting."""

    pull_request: PullRequest
    #: The language the bot's own text on the PR is written in (a catalog code
    #: of `src.review.messages`); None reads as English.
    review_language: str | None = None
    findings: list[Finding] = field(default_factory=list)
    summary: str = ""        # markdown summary for the top-level PR comment
    verdict: ReviewVerdict = ReviewVerdict.COMMENT
    #: The breaking-change check ran to the end, so its silence is an answer.
    #: Only then may the `celmis/breaking-change` status say "success".
    breaking_change_checked: bool = False
    #: Why that check was not complete ("2 repositories not checked"), or "".
    breaking_change_incomplete: str = ""

    # Telemetry
    started_at: str = ""
    completed_at: str = ""
    elapsed_seconds: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    agents_run: list[str] = field(default_factory=list)
    agents_failed: list[str] = field(default_factory=list)     # Stage 11 — was silently dropped before
    #: Stages switched off by policy for this run — today only "verifier".
    #: Distinct from `agents_failed` on purpose: a stage nobody asked to run
    #: is not a failure, and a review with no filter must not read as one
    #: that was filtered and found everything clean.
    agents_skipped: list[str] = field(default_factory=list)
    #: Why an agent that skipped ITSELF did — {agent: sentence}. Today the
    #: business-logic agent on a pull request with no stated intent. Kept
    #: apart from `agent_errors` on purpose: a reason there marks a stage
    #: that was meant to run and could not (`_degraded_notice` reads it as a
    #: thinner review), while this is a stage with nothing to do.
    skip_reasons: dict[str, str] = field(default_factory=dict)
    #: The Jira task(s) the run read for the business-logic agent
    #: (`src.review.task_context.models.TaskContext`), or None when nobody
    #: looked — the setting is off, or the agent was not going to run.
    #: `issues._record` stores its refs on the pull-request row.
    task_context: Any = None
    #: The requirements check (`task_context.checklist.Requirement` rows, one
    #: per acceptance criterion), or None when nothing was checked.
    #: `issues._record` stores it on the pull-request row.
    requirements: list[Any] | None = None
    #: Why each failed agent failed — {agent: a sentence a user can act on}.
    #:
    #: The reason existed all along. `classify` produced a curated sentence
    #: per failure code, `AgentRunResult.error` carried it, and the
    #: orchestrator logged it and appended the agent's NAME to
    #: `agents_failed`. So the pull-request comment and the run row rendered
    #: byte-identical text for a timeout, an exhausted quota, a rejected key
    #: and a model that refused — four problems with four different owners and
    #: one sentence: "Check server logs for LLM errors", which is an
    #: instruction a SaaS user cannot follow.
    #:
    #: Keyed by agent because two agents can fail differently in one review,
    #: and "security and defect did not run" over one reason would be a new
    #: way of saying less than we know.
    agent_errors: dict[str, str] = field(default_factory=dict)
    #: rule_id → findings the prefilter's deny-list hid this run
    #: (`ReviewSettings.suppressed_rules`, or the repo policy's own list).
    #: By rule rather than a total, so the record can say WHAT was hidden:
    #: a filter that reports only "dropped 7" is the shape that let the LLM
    #: veto delete true positives for five runs while reading as a success.
    dropped_by_rule: dict[str, int] = field(default_factory=dict)
    #: The rest of what this run hid, by cause, so the record can answer
    #: "where did the other findings go" without the log. Exact copies of
    #: one finding from several agents; near-duplicates clustered into one
    #: comment; findings under the confidence floor; claims the parser
    #: refused for want of evidence (no reasoning, a file the PR does not
    #: touch); and what the LLM veto dropped when the policy ran it.
    dropped_duplicates: int = 0
    dropped_near_duplicates: int = 0
    dropped_low_confidence: int = 0
    dropped_no_evidence: int = 0
    #: Claims whose reasoning sentence complained that a test is missing,
    #: reaches too little, or mocks the thing away, instead of naming a
    #: defect (`reads_as_a_coverage_claim` in agents/base.py). Separate from
    #: `dropped_no_evidence` for the reason the paragraph above gives: on
    #: runG2 this cause alone accounts for 8 of 69 comments, and a record
    #: that folded it into the neighbour could not say so.
    dropped_coverage_claim: int = 0
    dropped_by_veto: int = 0
    #: Findings the team already judged (the learned filter, `learning_suppression`
    #: = on), and — in shadow mode, the built-in — the ones it WOULD have hidden,
    #: with up to ten of them described for the run record.
    dropped_by_feedback: int = 0
    would_drop_by_feedback: int = 0
    learned_items: list[dict] = field(default_factory=list)
    skipped_files: list[str] = field(default_factory=list)
    cross_repo_callers: int = 0  # unique cross-repo blast radius
    # Stage 11 (BYOK) — sum across all agents; None if any agent had unknown model.
    cost_usd: float | None = None
    cost_source: str = "unknown"   # 'openrouter_actual' | 'manual_price' | 'proxy_price' | 'litellm_estimate' | 'unknown' | 'mixed'
    #: Every parameter Celmis changed between what was asked and what was sent,
    #: for every agent of this run — a ceiling clamped to the model max, a
    #: reasoning word or a temperature the provider refused, a fallback model
    #: called. Merged from each AgentRunResult by the orchestrator's
    #: aggregation loop, FAILED agents included: an agent that was clamped and
    #: then died still made the adjustment. The banner below and the run row
    #: both read this one list, so the PR comment cannot name an adjustment
    #: the API says nothing about — the same rule `partial_banner` already
    #: keeps with `agents_failed`.
    parameter_adjustments: list[ParameterAdjustment] = field(default_factory=list)
    #: The lowest severity the pull request is told about, from the repo
    #: policy: "critical" | "error" | "warning" | "info". None reports every
    #: finding, the same as "info". Findings below it stay in `findings` —
    #: they are stored on the run row and tracked as issues — but the pull
    #: request never hears of them: no inline comment, no place in the counts
    #: of the summary, and no part in the verdict (`postable_findings` is the
    #: one list every one of those reads).
    comment_min_severity: str | None = None
    #: The repo policy's cap on inline comments (1..100). None leaves the
    #: install default, REVIEW_MAX_INLINE_COMMENTS, which every provider
    #: passes to `inline_findings` as `cap`.
    max_inline_comments: int | None = None
    #: When True, a finding that cites a review rule (`Finding.rule`) is
    #: posted whatever the comment threshold says and does not count against
    #: the inline cap — the policy's `apply_filters_to_rules` switched off. A
    #: rule an operator wrote is an instruction to say something, and the
    #: two filters exist to quiet the agents' own judgement, not that.
    rules_bypass_filters: bool = False
    #: The Kodus-style summary comment: when True `_format_summary` renders
    #: Summary / Changes walkthrough / Findings sections instead of the compact
    #: form. Off by default so any caller that builds a batch by hand (tests,
    #: the CLI) keeps today's comment byte for byte; the orchestrator turns it
    #: on from the repo policy's `summary_enabled`.
    rich_summary: bool = False
    #: 2-5 sentences on what the pull request changes, written by ONE cheap
    #: LLM call over the diff digest (src/review/pr_summary.py). "" when that
    #: call was not made or failed — the section is then simply not rendered.
    pr_overview: str = ""
    #: changed file path -> one-line description of its change, from the same
    #: call. Empty on failure, and the walkthrough table is then omitted.
    walkthrough: dict[str, str] = field(default_factory=dict)
    #: The repository's PR-action settings for this review (approve, request
    #: changes, suggestions, where the summary goes, message templates).
    pr_actions: PRActions = field(default_factory=PRActions)
    #: True once the overview + walkthrough live in the pull request's
    #: description — the summary comment then keeps the verdict and the
    #: findings only, so the walkthrough is not shown twice.
    summary_in_description: bool = False
    #: Extra blocks of the summary, see `SummarySection`. One per key: adding a
    #: key again replaces the earlier block.
    summary_sections: list[SummarySection] = field(default_factory=list)
    #: Why the run ended before reading anything because of the REVIEW SCOPE
    #: (`no_new_commits` | `only_merge_commits` | `no_reviewable_new_changes`),
    #: else None. Such a run is not
    #: a review of the PR: the ledger and the "reviewed" state ignore it.
    scope_skip: str | None = None
    #: What the run read once the scope stage decided: `full` or `incremental`;
    #: None when the run ended before that stage (a draft, a gate).
    scope_mode: str | None = None

    def add_section(
        self, key: str, markdown: str, *, order: int = 500,
        targets: frozenset[str] | set[str] = SECTION_TARGETS,
    ) -> None:
        """Add (or replace) the section `key`; an empty text removes it."""
        self.summary_sections = [x for x in self.summary_sections if x.key != key]
        if markdown and markdown.strip():
            self.summary_sections.append(SummarySection(
                key=key, order=order, markdown=markdown.strip(),
                targets=frozenset(targets) & SECTION_TARGETS,
            ))

    def sections_for(self, target: str) -> list[SummarySection]:
        """The sections `target` ("comment" | "description") shows, in order."""
        return sorted(
            (x for x in self.summary_sections if target in x.targets),
            key=lambda x: (x.order, x.key),
        )
    #: Backlog issues this review found fixed on the target branch (the
    #: "Resolve earlier issues" stage); None when the stage did not run.
    #: `issue_resolver.earlier_issues_section` renders it for the summary.
    earlier_issues: EarlierIssues | None = None

    def __post_init__(self) -> None:
        if not self.started_at:
            self.started_at = datetime.now(UTC).isoformat()

    @property
    def critical_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == FindingSeverity.CRITICAL)

    @property
    def error_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == FindingSeverity.ERROR)

    @property
    def warning_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == FindingSeverity.WARNING)

    @property
    def info_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == FindingSeverity.INFO)

    def meets_comment_threshold(self, finding: Finding) -> bool:
        """Whether `finding` is severe enough to be posted as a comment.

        An unknown threshold word posts everything rather than nothing: a
        typo in a policy row must not silence a review.
        """
        if self.bypasses_filters(finding):
            return True
        floor = SEVERITY_RANK.get(severity_value(self.comment_min_severity))
        if floor is None:
            return True
        return SEVERITY_RANK.get(severity_value(finding.severity), 0) >= floor

    def bypasses_filters(self, finding: Finding) -> bool:
        """A rule-cited finding on a review whose policy exempts rules from
        the threshold and the cap."""
        return bool(self.rules_bypass_filters and getattr(finding, "rule", ""))

    @property
    def postable_findings(self) -> list[Finding]:
        """The findings at or above the comment threshold, in batch order."""
        return [f for f in self.findings if self.meets_comment_threshold(f)]

    @property
    def below_threshold_count(self) -> int:
        """Findings kept off the pull request by the severity threshold.

        For the run record and the web app. The posted text never says it: a
        count of what the reader cannot see is a remark with no body.
        """
        return len(self.findings) - len(self.postable_findings)

    def reported_count(self, severity: FindingSeverity) -> int:
        """How many findings of `severity` the pull request is told about.

        `critical_count` and its siblings count everything the run found, and
        the run row, the API and the CLI read those. This is the same count
        over `postable_findings`, which is what the posted summary and the
        verdict must use: a finding below the comment threshold is neither
        shown nor counted nor weighed.
        """
        return sum(1 for f in self.postable_findings if f.severity == severity)

    @property
    def blocking_compliance_findings(self) -> list[Finding]:
        """Compliance findings that block the pull request, threshold or not.

        A rule an operator marked blocking is an instruction to stop the
        merge, so it is read from ALL findings: it holds even when its
        severity sits below the comment threshold and the finding is not
        posted (the summary then names it, see `_blocked_by_rule_line`).
        """
        return [
            f for f in self.findings
            if f.agent == "compliance"
            and f.severity in {FindingSeverity.CRITICAL, FindingSeverity.ERROR}
        ]

    def inline_findings(
        self, cap: int, *, skip: Callable[[Finding], bool] | None = None,
    ) -> list[Finding]:
        """What a provider posts inline: over the threshold, then capped.

        One method so the three providers cannot apply the two filters in a
        different order — threshold first, so a nit never takes the place of
        an error under the cap.

        A finding exempt from the filters (`bypasses_filters`) is posted in
        its place in the order and takes no slot of the cap.

        `skip` drops a finding BEFORE the cap (an incremental review does not
        post again what is already on the PR; such a finding must not use up a
        slot a new one needs). Called once per postable finding, in order.
        """
        limit = self.inline_cap(cap)
        postable = self.postable_findings
        if skip is not None:
            postable = [f for f in postable if not skip(f)]
        if not self.rules_bypass_filters:
            return postable[:limit]
        out: list[Finding] = []
        used = 0
        for f in postable:
            if self.bypasses_filters(f):
                out.append(f)
            elif used < limit:
                out.append(f)
                used += 1
        return out

    def inline_cap(self, default: int) -> int:
        """The inline-comment cap in force: the repo's own, else `default`."""
        own = self.max_inline_comments
        return max(0, int(own if own is not None else default))

    # Agents whose failure invalidates an APPROVE verdict. If one of the LLM
    # finders never ran, we do not know whether the change is safe — the right
    # answer is COMMENT with a summary that names the missing signal, not a
    # silent APPROVE. This closes the Stage 11 false-negative gap.
    #
    # EVERY LLM FINDER, and the set went stale once already. It read
    # `{"architect", "security"}`, and the Phase-18 restructure retired
    # `architect` — so a review in which `defect` failed had no critical agent
    # in `agents_failed`, took the non-critical banner arm, and
    # `mark_complete` upgraded it to APPROVE. Reproduced:
    #
    #     agents_run=["cve","structural"] agents_failed=["defect","contract"]
    #       → failed_critical_agents []  → verdict APPROVE
    #
    # `defect` produces 60% of every confirmed finding on the benchmark. So
    # the agent that does most of the looking could die on every pull request
    # and the product would answer "approved" — the exact failure this set
    # exists to prevent, reintroduced by renaming its members.
    #
    # `test_a_dead_finder_cannot_approve` derives the expected membership from
    # the orchestrator's own LLM roster rather than restating it, so the next
    # rename cannot go stale silently.
    #
    # `architect` stays, and ONLY architect. Nothing dispatches it any more,
    # so it costs nothing live, and a historical batch rehydrated from a
    # pre-restructure row still marks its critical failure as critical.
    #
    # `quality` and `tests` are deliberately NOT here, and the first draft of
    # this fix had them — caught by `test_a_non_critical_gap_is_still_a_gap`,
    # which is right: those two were never critical, so adding them would
    # retroactively change what an old row MEANT. A quality agent's absence
    # never touched a verdict; a banner saying it did is the same species of
    # untrue claim as the "downgraded from APPROVE to COMMENT" line that test
    # was written to kill. Their remit moved into `defect`, and `defect` is
    # critical on its own account, not by inheritance.
    #
    # `performance` and `business_logic` (2.3) are LLM finders like the three
    # above, so the same rule holds: a finder that was asked to look and fell
    # over cannot be read as "found nothing". A business-logic agent that
    # SKIPPED itself (no stated intent) never reaches `agents_failed`, and a
    # dormant one is never dispatched, so neither costs an approval.
    _CRITICAL_AGENTS = frozenset({
        "defect", "contract", "security", "performance", "business_logic",
        "architect",  # retired; was critical, so old rows keep their meaning
    })

    @property
    def failed_critical_agents(self) -> list[str]:
        """The failed agents a verdict actually depends on, in run order.

        The orchestrator used to re-spell `{"architect", "security"}` inline
        when it built the summary banner, so the set that decides the verdict
        and the set the pull request is told about were two literals that
        happened to match.
        """
        return [a for a in self.agents_failed if a in self._CRITICAL_AGENTS]

    @property
    def nothing_ran(self) -> bool:
        """True when every stage this run dispatched failed.

        The question `agents_failed` alone cannot answer. A run with one
        failure out of five has four agents' worth of signal in it; a run with
        five failures out of five has none, and the two were being reported
        with the same word. Read as "did anything answer?", not "did anything
        break?" — which is why it is `agents_run` that is tested, and why a
        deterministic stage such as breaking_change landing in `agents_run`
        is enough to make this False.

        Both lists empty is not this either: nothing was dispatched, so
        nothing can have failed. But it is not therefore fine. The
        early-return skips (draft PR, no hunks, policy off) do produce that
        shape and set `verdict = SKIPPED` themselves before returning — a
        per-repo policy whose `disabled_agents` names the whole roster
        produces the SAME shape while falling all the way through the
        pipeline, and an earlier revision of this docstring claimed the
        early returns covered it. They never did: that fall-through reached
        `compute_verdict` with no findings and came out APPROVE/COMPLETE — a
        green tick on a pull request no agent had looked at. Both-empty is
        its own case, `nothing_dispatched` below, and gets SKIPPED.
        """
        return bool(self.agents_failed) and not self.agents_run

    @property
    def nothing_dispatched(self) -> bool:
        """True when no stage was ever started — both rosters empty.

        Two paths leave this shape. The early-return skips (draft PR, no
        hunks, policy off) write their own summary and verdict and never
        reach the agent loop. And a per-repo policy whose `disabled_agents`
        names every agent makes `_run_agents_parallel` dispatch nothing, so
        the aggregation loop never runs and control falls through the FULL
        pipeline with both lists still empty. Neither is a failure — nothing
        errored — but neither is a review, and reading the shape as "no
        failures, therefore COMPLETE/APPROVE" is exactly how the second path
        used to approve pull requests nothing had read.
        """
        return not self.agents_run and not self.agents_failed

    @property
    def run_status(self) -> ReviewRunStatus:
        """COMPLETE, PARTIAL when a stage is missing, FAILED when all are,
        SKIPPED when none was ever started.

        Any failure, not just a critical one, makes a run PARTIAL: a quality
        agent that never answered still means the review the user is reading
        has a hole in it, and the row is the only place that can still say so
        once the run is over. Policy-disabled agents never reach
        `agents_failed` (see `_run_agents_parallel`), so switching an agent
        off does not make every run partial.

        The FAILED arm is the one this property was missing. It asked only
        whether anything had failed, never whether anything had succeeded, so
        a review in which every single agent errored — an expired API key, a
        provider outage, a quota wall, all of which hit every agent at once —
        came back as "partial", the status the product uses to mean "we
        looked nearly everywhere". Nothing looked anywhere.

        The SKIPPED arm closes the same hole from the other side. A run in
        which nothing was even dispatched — a per-repo policy disabling every
        agent, or an early skip (draft, no hunks, policy off) — has no
        failures in it, so it used to fall through to COMPLETE, and the row
        for a repository nobody reviews read exactly like the row for one
        that was. The `not self.findings` guard keeps this arm on the same
        condition as `compute_verdict`'s SKIPPED arm, so status and verdict
        cannot disagree about whether a review happened.
        """
        if self.nothing_ran:
            return ReviewRunStatus.FAILED
        if self.nothing_dispatched and not self.findings:
            return ReviewRunStatus.SKIPPED
        return (ReviewRunStatus.PARTIAL if self.agents_failed
                else ReviewRunStatus.COMPLETE)

    @property
    def adjustments_notice(self) -> str:
        """One line per adjustment the run carries — "" when it carries none.

        The second half of `partial_banner`. A review whose reasoning level
        was refused, or whose architect ran on the fallback model, is not
        PARTIAL — every stage answered — but it is not the review the
        operator configured either, and until this existed nothing told them:
        the fields that knew lived on LLMResult and AgentRunResult and reached
        neither the PR comment nor the API. Invisible self-healing is how a
        review quietly gets worse and nobody knows which knob to turn.

        Derived from `parameter_adjustments`, the same list the run row
        persists and the API serves, for the reason `partial_banner` gives for
        `agents_failed`: one source, so the comment cannot name an adjustment
        the API says nothing about. One line per KIND — the same adjustment
        made by three agents is one line naming three agents, because an
        operator fixes a ceiling once, not once per agent.
        """
        if not self.parameter_adjustments:
            return ""
        # Group identical adjustments across agents, first-seen order kept.
        # `repr` on the two values only because the key has to be hashable
        # and a requested value may be anything JSON can carry.
        grouped: dict[tuple, tuple[dict, list[str]]] = {}
        for raw in self.parameter_adjustments:
            a = adjustment_as_dict(raw)
            key = (a["parameter"], a["action"], repr(a["requested"]),
                   repr(a["sent"]), a["reason"], a["model"])
            _first, agents = grouped.setdefault(key, (a, []))
            if a["agent"] and a["agent"] not in agents:
                agents.append(str(a["agent"]))
        lang = self.review_language
        lines: list[str] = []
        for first, agents in grouped.values():
            parameter, action = first["parameter"], first["action"]
            requested, sent = first["requested"], first["sent"]
            reason, model = first["reason"], first["model"]
            who = ", ".join(agents)
            by = model or messages.t("adjust.the_provider", lang)
            who_clause = messages.t("adjust.for", lang, who=who) if who else ""
            if parameter == PARAM_MAX_OUTPUT_TOKENS and action == ADJUST_CLAMPED:
                line = messages.t(
                    "adjust.clamped", lang, requested=requested, by=by, sent=sent,
                    who_clause=who_clause)
            elif parameter == PARAM_REASONING and action == ADJUST_DROPPED:
                line = messages.t(
                    "adjust.reasoning", lang, requested=repr(requested), by=by,
                    who_clause=who_clause)
            elif parameter == PARAM_TEMPERATURE and action == ADJUST_DROPPED:
                line = messages.t(
                    "adjust.temperature", lang, requested=requested, by=by,
                    who_clause=who_clause)
            elif parameter == PARAM_MODEL and action == ADJUST_SWAPPED:
                line = messages.t(
                    "adjust.model", lang,
                    who=who or messages.t("adjust.a_stage", lang), sent=sent,
                    requested=requested or messages.t("adjust.configured_model", lang))
            elif parameter == "agent_reply":
                # Literal for the same reason as "graph_context" below.
                line = messages.t(
                    "adjust.agent_reply", lang,
                    who=who or messages.t("adjust.an_agent", lang))
            elif parameter == "graph_context":
                # The graph stage, not a model parameter — it rides this list
                # because this list is the road to the row and the banner.
                # A literal, not graph_context.PARAM_GRAPH_CONTEXT: that
                # module imports this one.
                line = (
                    messages.t("adjust.graph_unavailable", lang)
                    if action == "unavailable"
                    else messages.t("adjust.graph_partial", lang, sent=sent)
                )
            else:
                # A kind this wording does not know yet still gets said,
                # plainly, rather than dropped on the floor — silence is the
                # bug this property exists to end.
                line = messages.t(
                    "adjust.other", lang, parameter=parameter,
                    requested=repr(requested), action=action, sent=repr(sent),
                    who_clause=who_clause)
            if reason:
                line = f"{line}: {reason}"
            lines.append(messages.t("adjust.line", lang, line=line.rstrip(".")))
        return "\n".join(lines) + "\n\n"

    @property
    def partial_banner(self) -> str:
        """The gap notice prepended to `summary` — "" when nothing was missed.

        Where it actually surfaces: via `summary` it reaches the run row, the
        notification body and the MCP tool's payload — the places a human
        asks "what happened to that review?" after the fact. And
        `_format_summary` (src/review/providers/base.py) reads this property
        directly when it composes the posted PR comment. It has to read the
        property, not `summary`: for one whole wave it read neither, and a
        review in which nothing ran posted "💬 _No issues detected._" to the
        author while the row and the notification said FAILED.

        It reads the same `agents_failed` list that `run_status` reads and
        that the run row persists, so the banner can no longer name an agent
        the API says nothing about — or stay silent about one it does. And
        it ends with `adjustments_notice`, read off the same run's
        `parameter_adjustments`, under the same rule: what Celmis changed
        behind the operator's back is said where the gap is said, to the
        same reader, from the same record.

        The old wording claimed "Verdict downgraded from APPROVE to COMMENT",
        which was already untrue whenever findings had pushed the verdict to
        REQUEST_CHANGES, and would be untrue again for a non-critical agent
        that never touched the verdict at all.

        Its replacement, "Every other stage completed; its comments are
        below.", had the same disease one layer down: a fixed sentence
        describing a shape the run was assumed to have. Both halves could be
        false at once — the failed agent may have been the only stage that
        ran, and a review that finds nothing has no comments below anything.
        So the fallback now counts `agents_run` and `findings` and says what
        it counted. The critical arm is left alone: "cannot be an approval" is
        a claim about `compute_verdict`, which is right there refusing to
        approve, and it holds however many stages ran.
        """
        return self._gap_notice + self._degraded_notice + self.adjustments_notice

    @property
    def _degraded_notice(self) -> str:
        """A stage that was meant to run, did not, and left the review thinner.

        `agents_skipped` holds three different things by now — a veto the
        installation does not run by default, two tail stages a wall-clock
        budget stood down, and a stage inside an agent that fell over. Only
        the last is news, and the list of names cannot tell them apart.

        What tells them apart is whether we have a REASON. An agent reports
        the stages it could not finish together with why, and nothing else
        writes a reason for a skip: configuration does not have one, because
        nothing went wrong. So "in `agents_skipped` AND in `agent_errors`" is
        the test, and it needs no name matching — which is what would have
        turned this into a literal that stops being true the day a stage is
        renamed.

        Worth a line at all because the second pass of the defect finder is
        worth roughly 8pp of recall. A review that looked once used to publish
        as COMPLETE, with an APPROVE available to it, byte-identical to one
        that looked twice.
        """
        degraded = {
            stage: self.agent_errors[stage]
            for stage in self.agents_skipped
            if stage in self.agent_errors and stage not in self.agents_failed
        }
        if not degraded:
            return ""
        lang = self.review_language
        parts = ", ".join(
            f"{stage} ({messages.localise_reason(why, lang)})"
            for stage, why in degraded.items()
        )
        return messages.t("banner.degraded", lang, parts=parts) + "\n\n"

    @property
    def _failure_reasons(self) -> str:
        """" Because X." for each failed agent whose reason we can publish.

        What replaced "Check server logs for LLM errors" — an instruction a
        SaaS user cannot follow, printed identically for a timeout, an
        exhausted quota, a rejected key and a model that refused. Four
        problems, four different owners, one sentence.

        Empty when no failure carried a code with a curated row, and the
        banner then simply stops after the count. Silence is the correct
        ending for "we have no sentence for this yet"; the alternative is
        inventing one, which would dress an unknown failure as a familiar one
        and stop the next reader looking — the rule `_agent_error_text`
        already follows for the record.

        One clause per reason, because two agents can fail differently in one
        review and a single shared sentence would be a new way of saying less
        than we know. Grouped by reason rather than listed per agent, because
        three agents stopped by one exhausted quota is one fact, not three.
        """
        grouped: dict[str, list[str]] = {}
        for agent in self.agents_failed:
            reason = self.agent_errors.get(agent)
            if reason:
                grouped.setdefault(reason, []).append(agent)
        return "".join(
            f" {', '.join(agents)}: {messages.localise_reason(reason, self.review_language)}."
            for reason, agents in grouped.items()
        )

    @property
    def _gap_notice(self) -> str:
        """The missing-stage half of `partial_banner` — see there."""
        if self.nothing_dispatched and not self.findings:
            # Same condition as `run_status`'s SKIPPED arm and
            # `compute_verdict`'s SKIPPED arm: the three claims ship in one
            # run row and must not disagree. Only one path reaches banner
            # application with an empty roster — a per-repo policy whose
            # `disabled_agents` names every agent, the case that used to fall
            # through to APPROVE/COMPLETE with no banner at all. (The early
            # skips — draft, no hunks, policy off — write their own reason
            # into `summary` and return before any banner is applied, and are
            # never posted.) So the banner can name the one cause an operator
            # can actually act on.
            return messages.t("banner.skipped", self.review_language) + "\n\n"
        if not self.agents_failed:
            return ""
        lang = self.review_language
        failed = ", ".join(self.agents_failed)
        if self.nothing_ran and not self.findings:
            # Not a partial anything. There is no review under this notice.
            # The `findings` half of the test keeps this arm and
            # `compute_verdict`'s SKIPPED arm on the same condition, so the
            # banner cannot announce an unreviewed PR above a list of
            # comments; anything with findings falls through to the counted
            # wording below, which describes whatever it actually finds.
            return (
                messages.t("banner.failed", lang, failed=failed)
                + self._failure_reasons + "\n\n"
            )
        blocked = self.failed_critical_agents
        if blocked:
            tail = messages.tn(
                "banner.critical", len(blocked), lang, names=", ".join(blocked))
        else:
            ran = len(self.agents_run)
            # What the pull request is told about, not everything the stages
            # found: "their 3 comments are below" over a comment that lists
            # none of them is the sentence the comment threshold exists to end.
            found = len(self.postable_findings)
            if found:
                group = "banner.answered_one" if ran == 1 else "banner.answered_many"
                tail = messages.tn(group, found, lang, ran=ran, found=found)
            else:
                tail = messages.tn("banner.nothing", ran, lang, ran=ran)
        return (
            messages.t("banner.partial", lang, failed=failed, tail=tail)
            + self._failure_reasons + "\n\n"
        )

    def apply_partial_banner(self) -> None:
        """Prepend the gap notice to the summary, at most once."""
        banner = self.partial_banner
        if banner and not (self.summary or "").startswith(banner):
            self.summary = banner + (self.summary or "")

    def compute_verdict(self) -> ReviewVerdict:
        """Auto-set verdict from the findings the pull request is told about
        (at or above the comment threshold) and from agent health.

        Findings below the threshold are stored but never weigh here: a
        verdict of COMMENT over remarks nobody can read is what a team that
        set "errors only" saw as "there are warnings, but which?". With
        nothing at or above the threshold the verdict is APPROVE, at every
        threshold, unless one of the rules below forbids it.
        """
        # Stage 14: any BLOCKING compliance failure is a hard REJECT — never
        # downgradable to COMMENT/APPROVE even if severity=warning elsewhere,
        # and never hidden by the comment threshold (an operator wrote the
        # rule to stop the merge).
        if self.blocking_compliance_findings:
            return ReviewVerdict.REQUEST_CHANGES
        # Nothing answered, so there is nothing to have a verdict about. Every
        # other member of this enum is a claim about the code: APPROVE says it
        # is clean, COMMENT says there are findings worth reading (and renders
        # "_No issues detected._" underneath when there are none), and
        # REQUEST_CHANGES says we found blockers — which would make our own
        # provider outage into the author's merge block. SKIPPED is the only
        # one that is a claim about the review instead of about the code:
        # "nothing reviewed". Two shapes land here. `nothing_ran`: every
        # dispatched agent errored. `nothing_dispatched`: no agent was ever
        # started, which is what a policy disabling the whole roster looks
        # like from inside the batch — the shape that used to slide past this
        # arm (it has no failures) and come out APPROVE. `run_status` tells
        # them apart: FAILED for the first, SKIPPED for the second. Providers
        # map an unrecognised verdict to a plain non-blocking comment, so the
        # pull request is neither approved nor blocked while the banner
        # explains why.
        if (self.nothing_ran or self.nothing_dispatched) and not self.findings:
            return ReviewVerdict.SKIPPED
        critical = self.reported_count(FindingSeverity.CRITICAL)
        errors = self.reported_count(FindingSeverity.ERROR)
        warnings = self.reported_count(FindingSeverity.WARNING)
        # If any critical agent failed, never approve — degrade to COMMENT so the
        # summary surfaces the miss instead of hiding it.
        if self.failed_critical_agents:
            if critical > 0 or errors >= 3:
                return ReviewVerdict.REQUEST_CHANGES
            return ReviewVerdict.COMMENT
        if critical > 0 or errors >= 3:
            return ReviewVerdict.REQUEST_CHANGES
        if warnings > 0 or errors > 0:
            return ReviewVerdict.COMMENT
        return ReviewVerdict.APPROVE

    def mark_complete(self) -> None:
        from time import time
        self.completed_at = datetime.now(UTC).isoformat()
        if self.started_at:
            try:
                t0 = datetime.fromisoformat(self.started_at).timestamp()
                self.elapsed_seconds = time() - t0
            except (ValueError, TypeError):
                pass
        # "COMMENT with nothing to say" normally means APPROVE — but not when
        # compute_verdict() chose COMMENT precisely *because* a critical agent
        # never produced a verdict. Upgrading that case undid the guard three
        # lines of comment above it were written to provide: an agent whose
        # reply could not be read has no findings by definition, so this is
        # exactly the path a broken architect or security run takes.
        if (
            self.verdict == ReviewVerdict.COMMENT
            and not self.postable_findings
            and not self.failed_critical_agents
        ):
            self.verdict = ReviewVerdict.APPROVE


#: The longest replacement a finding may carry as `suggested_code`, in lines.
#: A committable block replaces exactly the lines it covers, so a model that
#: rewrites half a file is not offering a suggestion.
SUGGESTED_CODE_MAX_LINES = 40


def parse_suggested_code(data: object) -> str | None:
    """`suggested_code` from an agent's JSON finding, or None.

    A string only, with trailing newlines trimmed (the block adds its own).
    Over SUGGESTED_CODE_MAX_LINES lines it is not a suggestion and is
    dropped. An empty string is a valid replacement: it deletes the lines.
    """
    if not isinstance(data, dict):
        return None
    raw = data.get("suggested_code")
    if not isinstance(raw, str):
        return None
    code = raw.rstrip("\n")
    if code.count("\n") + 1 > SUGGESTED_CODE_MAX_LINES:
        return None
    return code


def parse_suggested_end_line(data: object, line: int) -> int | None:
    """The last line `suggested_code` replaces — None for the anchored line
    alone, or for anything that is not a line after it within the
    SUGGESTED_CODE_MAX_LINES window."""
    if not isinstance(data, dict) or parse_suggested_code(data) is None:
        return None
    raw = data.get("suggested_end_line")
    if raw is None or isinstance(raw, bool):
        return None
    try:
        end = int(raw)
    except (TypeError, ValueError):
        return None
    if end <= line or end - line >= SUGGESTED_CODE_MAX_LINES:
        return None
    return end
