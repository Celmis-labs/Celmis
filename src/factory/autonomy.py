"""How far a task goes without a person: its autonomy level, and where it comes from.

The workspace's policy sets one level for every task (``autonomy``: L0, every
gate; L1; L2, merged without a person). A task may have its own L1 or L2
instead, set when it is created or later by whoever may change the policy.
A step of a complex task has its parent's. The hard stops (secrets, the
budget, a protected symlink or submodule, a PR head moved outside Celmis)
hold at every level.

The task's own level is an artifact of kind :data:`KIND`, one version per
change, so the task's history says who changed it, when, and from what. Its
``structured["autonomy"]`` is the level, or None when it went back to the
workspace's.

Read by the reads (AGPL) and by the pipeline (EE, through
``src.ee.factory.policy.for_task``): one answer for both.
"""

from __future__ import annotations

from typing import Any, NamedTuple

import sqlalchemy as sa

#: Every level, as the workspace's policy takes it.
LEVELS = ("L0", "L1", "L2")
#: The levels a task may have instead of the workspace's.
TASK_LEVELS = ("L1", "L2")
#: The workspace's level when its policy names none.
DEFAULT = "L0"
#: The artifact kind a task's own level is kept in.
KIND = "autonomy"


class Level(NamedTuple):
    #: The level the task is held to.
    level: str
    #: "task" (its own), "parent" (its complex task's), or "workspace".
    source: str
    #: The task's own setting, None when it has none (a step never has one).
    override: str | None


def own(session: Any, task_id: str) -> str | None:
    """The level a task was given instead of the workspace's, or None."""
    from src.db.models import FactoryArtifact

    row = session.scalars(sa.select(FactoryArtifact).where(
        FactoryArtifact.task_id == task_id, FactoryArtifact.kind == KIND)
        .order_by(FactoryArtifact.version.desc()).limit(1)).first()
    level = (row.structured or {}).get("autonomy") if row is not None else None
    return level if level in TASK_LEVELS else None


def workspace(session: Any, workspace_id: str) -> str:
    """The level the workspace's policy names."""
    from src.db.models import FactoryPolicy

    row = session.get(FactoryPolicy, workspace_id)
    level = (row.policy or {}).get("autonomy") if row is not None else None
    return level if level in LEVELS else DEFAULT


def instead(session: Any, task: Any) -> tuple[str, str] | None:
    """``(level, "task" | "parent")`` when the task is held to a level other
    than the workspace's: its own, or, for a step, its complex task's."""
    parent = getattr(task, "parent_id", None)
    if parent:
        level = own(session, parent)
        return (level, "parent") if level else None
    level = own(session, task.id)
    return (level, "task") if level else None


def of(session: Any, task: Any) -> Level:
    """The level ``task`` is held to, where it comes from, and its own setting."""
    found = instead(session, task)
    if found is not None:
        return Level(found[0], found[1], found[0] if found[1] == "task" else None)
    return Level(workspace(session, task.workspace_id), "workspace", None)


__all__ = ["DEFAULT", "KIND", "LEVELS", "TASK_LEVELS", "Level", "instead", "of", "own",
           "workspace"]
