# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A workspace's factory policy as the pipeline reads it (design §10, §17.7, §17.9).

One JSON document per workspace (``factory_policies.policy``). Every key has
its default HERE and nowhere else, so an owner's answer to an open question
changes a value, not code:

    push_before_diff_review  False   Q17.2: the diff gate is on; true lifts it
                                     (the branch and the PR follow the push at
                                     once), only for a change whose every
                                     repository passes the secrets check at that
                                     moment (§17.9 item 2, ``Hosting.secrets_check``),
                                     that touches no protected path and no file
                                     outside the approved plan
    max_attempts             2       Q17.9: attempts per TASK; a run that ends in
                                     error or goes stale makes a new attempt
                                     until this many failed, then the task fails
    run_budget_usd           5.0     §10: the budget of one run
    task_cost_multiple       5.0     Q17.9: what a task may spend in all, in run
                                     budgets (5 x $5 = $25 by default)
    engine                   claude-code   the engine of the runs the pipeline makes
    model_source             api_key       never "subscription": the pipeline's runs
                                           are server runs (src/factory/engines.py)
    deadline_seconds         3600    a run's deadline
    protected_paths          []      globs a person approves before a push (§9.4),
                                     on top of what src/factory/patches.py always
                                     protects
    verify_commands          []      commands run on the applied commit, offline, in
                                     the run's checks container (with the plan's
                                     ``## Verify`` commands); the agent is told
                                     what they found when they fail
    hidden_checks            []      D9: the same, but only people see them: the
                                     agent is never given one, and when one fails
                                     its next prompt says only "a hidden check failed"
    clarify                  auto    D7: "auto" makes one read-only clarify run
                                     before the plan (its questions wait for a
                                     person); "off" goes straight to the plan
    autonomy                 L0      how far a task goes without a person:
                                     L0 every gate; L1 a person decides a
                                     complex task's ADRs and merges, a diff whose
                                     checks pass needs nobody; L2 up to a
                                     verified deploy, auto-merge on green CI and
                                     a clean Celmis review, a revert PR when the
                                     post-deploy check fails. Hard stops
                                     (protected paths, CI files, secrets, the
                                     budget, a policy denial) wait at every level
    language                 ""      the language of a task's plan, commits and
                                     PR ("en", "uk", …); "" = the language the
                                     task is written in. A local run is told it
                                     so a developer's own settings do not choose

A value of the wrong type or out of range is replaced by its default, and the
log says so: a mistyped policy must not stop the factory or widen it. The
range is what a run's claim takes (src/factory/protocol.py ``Claim``): at most
:data:`MAX_VERIFY_COMMANDS` verify commands of at most ``MAX_SHORT``
characters, and an engine and a model source a server runner may use
(``src.factory.engines.check``), checked as a pair.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from src.factory.protocol import MAX_SHORT

logger = logging.getLogger(__name__)

#: ``Claim.verify_commands`` takes at most this many.
MAX_VERIFY_COMMANDS = 50

DEFAULTS: dict[str, Any] = {
    "push_before_diff_review": False,
    "max_attempts": 2,
    "run_budget_usd": 5.0,
    "task_cost_multiple": 5.0,
    "engine": "claude-code",
    "model_source": "api_key",
    "deadline_seconds": 3600,
    "protected_paths": [],
    "verify_commands": [],
    "hidden_checks": [],
    "clarify": "auto",
    "autonomy": "L0",
    "language": "",
}

AUTONOMY_LEVELS = ("L0", "L1", "L2")


@dataclass(frozen=True)
class Policy:
    push_before_diff_review: bool = DEFAULTS["push_before_diff_review"]
    max_attempts: int = DEFAULTS["max_attempts"]
    run_budget_usd: float = DEFAULTS["run_budget_usd"]
    task_cost_multiple: float = DEFAULTS["task_cost_multiple"]
    engine: str = DEFAULTS["engine"]
    model_source: str = DEFAULTS["model_source"]
    deadline_seconds: int = DEFAULTS["deadline_seconds"]
    protected_paths: tuple[str, ...] = field(default_factory=tuple)
    verify_commands: tuple[str, ...] = field(default_factory=tuple)
    hidden_checks: tuple[str, ...] = field(default_factory=tuple)
    clarify: str = DEFAULTS["clarify"]
    autonomy: str = DEFAULTS["autonomy"]
    language: str = DEFAULTS["language"]

    @property
    def diff_gate(self) -> bool:
        """Whether a person reviews the diff before the branch and the PR
        exist: unless the policy pushes first, or its autonomy (L1, L2) lets a
        diff whose checks pass go on. The hard stops keep it either way
        (pipeline ``_gate_reason``)."""
        return not self.push_before_diff_review and self.autonomy == "L0"

    @property
    def task_cost_limit_usd(self) -> float:
        return self.run_budget_usd * self.task_cost_multiple


def valid(key: str, value: Any) -> bool:
    """Whether `value` is one the policy takes for `key`."""
    if key == "push_before_diff_review":
        return isinstance(value, bool)
    if key == "max_attempts":
        return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 20
    if key in ("run_budget_usd", "task_cost_multiple"):
        return (isinstance(value, int | float) and not isinstance(value, bool)
                and 0 < float(value) <= 100_000)
    if key in ("engine", "model_source"):
        return isinstance(value, str) and 0 < len(value) <= 100
    if key == "deadline_seconds":
        return isinstance(value, int) and not isinstance(value, bool) and 60 <= value <= 24 * 3600
    if key == "protected_paths":
        return (isinstance(value, list) and len(value) <= 200
                and all(isinstance(v, str) and 0 < len(v) <= 500 for v in value))
    if key in ("verify_commands", "hidden_checks"):
        return (isinstance(value, list) and len(value) <= MAX_VERIFY_COMMANDS
                and all(isinstance(v, str) and 0 < len(v) <= MAX_SHORT for v in value))
    if key == "clarify":
        return value in ("auto", "off")
    if key == "autonomy":
        return value in AUTONOMY_LEVELS
    if key == "language":
        return isinstance(value, str) and re.fullmatch(r"(|[a-z]{2,3}(-[A-Za-z0-9]{2,8})?)", value) \
            is not None
    return False


def _server_cell(engine: str, model_source: str) -> bool:
    from src.factory.engines import EngineNotAllowed, check
    from src.factory.protocol import Placement

    try:
        check(engine, Placement.SERVER, model_source)
    except EngineNotAllowed:
        return False
    return True


def from_document(doc: dict[str, Any] | None) -> Policy:
    """The policy a stored document says, each missing or invalid key at its default."""
    values: dict[str, Any] = {}
    for key, default in DEFAULTS.items():
        value = (doc or {}).get(key, default)
        if not valid(key, value):
            logger.warning("factory_policy_value_ignored key=%s", key)
            value = default
        values[key] = tuple(value) if isinstance(value, list) else value
    if not _server_cell(values["engine"], values["model_source"]):
        logger.warning("factory_policy_value_ignored key=engine,model_source")
        values["engine"], values["model_source"] = DEFAULTS["engine"], DEFAULTS["model_source"]
    values["run_budget_usd"] = float(values["run_budget_usd"])
    values["task_cost_multiple"] = float(values["task_cost_multiple"])
    return Policy(**values)


def for_workspace(session, workspace_id: str) -> Policy:
    from src.db.models import FactoryPolicy

    row = session.get(FactoryPolicy, workspace_id)
    return from_document(dict(row.policy or {}) if row is not None else None)


def for_task(session, task) -> Policy:  # noqa: ANN001
    """The policy ``task`` is held to: its workspace's, at the task's own
    autonomy level when it has one, or its complex task's for a step
    (src/factory/autonomy.py)."""
    from dataclasses import replace

    from src.factory import autonomy

    pol = for_workspace(session, task.workspace_id)
    found = autonomy.instead(session, task)
    return replace(pol, autonomy=found[0]) if found is not None else pol


__all__ = ["AUTONOMY_LEVELS", "DEFAULTS", "Policy", "for_task", "for_workspace",
           "from_document", "valid"]
