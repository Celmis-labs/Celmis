# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""The clarify stage: questions before the plan (design §4.1, decision D7).

With the workspace policy ``clarify: auto`` (the default) a started task is
in CLARIFYING and its first run is a read-only CLARIFY run, whose prompt asks
for questions in one shape (``src.factory.protocol.CLARIFY_FORMAT``: a line
each, starting ``Q:``). What the run reports becomes a ``clarification``
artifact with the questions it asked:

* no questions: the task goes straight on to PLANNING and its plan run;
* questions: the task waits in CLARIFYING with no live run, so it holds no
  runner, until a person posts the answers
  (``POST /api/factory/tasks/{id}/answers``, src/ee/factory/gates.py). They
  become an ``answers`` artifact written by that person, and the next brief
  carries them as trusted ``answer`` fragments (pipeline ``_fragments``).

The agent's own text is never an answer: a ``clarification`` artifact is
read for its questions only, and only an ``answers`` artifact a person wrote
reaches a prompt.
"""

from __future__ import annotations

import logging
import re

import sqlalchemy as sa

from src.ee.factory import pipeline
from src.factory.protocol import MAX_TEXT, Stage
from src.factory.states import RUN_LIVE, TaskStatus

logger = logging.getLogger(__name__)

T = TaskStatus

MAX_QUESTIONS = 20
MAX_ANSWER = 4000
_QUESTION = re.compile(r"^\s*(?:[-*+]\s+|\d{1,3}[.)]\s+)?\**Q\**\s*[:.)]\**\s*(.+?)\s*$", re.I)


def questions(text: str) -> list[str]:
    """The questions a clarify run asked: each line that starts ``Q:``
    (after a list marker, if any), at most :data:`MAX_QUESTIONS`."""
    found = []
    for line in (text or "").splitlines():
        m = _QUESTION.match(line)
        if m and m.group(1).strip():
            found.append(m.group(1).strip()[:1000])
    return found[:MAX_QUESTIONS]


def on_clarify(session, task, run) -> None:  # noqa: ANN001
    """The clarify run's report becomes the clarification artifact; without
    questions the task goes on to its plan run, with them it waits. A run
    made from text that changed since is not read: another clarify run."""
    if pipeline._stale(session, task, run):
        pipeline._next_run(session, task, Stage.CLARIFY, {
            "snapshot_hash": pipeline._snapshot(task, pipeline._fragments(session, task))})
        return
    text = str((run.result or {}).get("summary") or "")
    asked = questions(text)
    pipeline._add_artifact(session, task, "clarification", text[:MAX_TEXT],
                           {"run_id": run.id, "questions": asked}, author=f"agent:{run.id}")
    if asked:
        from src.db.models import FactoryTask

        waits = session.execute(
            sa.update(FactoryTask).where(FactoryTask.id == task.id,
                                         FactoryTask.status == T.CLARIFYING.value)
            .values(status_reason=f"the agent asks {len(asked)} question(s) before it plans",
                    updated_at=pipeline._now())
            .execution_options(synchronize_session=False)).rowcount == 1
        if not waits:
            session.rollback()
            return
        session.commit()
        logger.info("factory_clarify_questions task=%s run=%s n=%d", task.id, run.id, len(asked))
        pipeline._emit(session, "questions_asked", task, run=run, questions=asked)
        return
    status, stage = pipeline.after_clarify(task)
    if not pipeline._move(session, task, T.CLARIFYING, status):
        session.rollback()
        return
    session.commit()
    pipeline._next_run(session, task, stage, pipeline.stage_extra(session, task, stage))


def answer(session, task, *, user, sha256: str, answers: list[str],  # noqa: ANN001
           ip: str | None = None) -> None:
    """A person answers the questions of the clarification whose sha256 they
    name, one answer per question (an empty one is "no answer"); the task
    goes on to its plan run, which reads the answers. Commits."""
    row = pipeline._awaiting(session, task, T.CLARIFYING, "clarification", sha256)
    asked = [str(q) for q in (row.structured or {}).get("questions") or []]
    if not asked:
        raise pipeline.GateRefused(409, "the clarify run asked nothing")
    if any(r.status in {s.value for s in RUN_LIVE} for r in pipeline._runs(session, task.id)):
        raise pipeline.GateRefused(409, "a run of this task is still working; read the task again")
    if len(answers) != len(asked):
        raise pipeline.GateRefused(422, f"give one answer per question ({len(asked)})")
    pairs = [(q, a.strip()[:MAX_ANSWER]) for q, a in zip(asked, answers, strict=True)]
    if not any(a for _, a in pairs):
        raise pipeline.GateRefused(422, "answer at least one question")
    content = "\n\n".join(f"Question: {q}\nAnswer: {a or '(no answer)'}" for q, a in pairs)
    pipeline._add_artifact(session, task, "answers", content,
                           {"clarification_id": row.id,
                            "answers": [{"question": q, "answer": a} for q, a in pairs]},
                           author=f"user:{user.id}")
    status, stage = pipeline.after_clarify(task)
    if not pipeline._move(session, task, T.CLARIFYING, status, pipeline.ANSWERED):
        session.rollback()
        raise pipeline.GateRefused(409, "the task moved on while it was answered")
    session.commit()
    pipeline._emit(session, "questions_answered", task, answers=[a for _, a in pairs])
    pipeline._audit("factory.clarify_answered", task, actor=user.email, actor_id=user.id, ip=ip,
                    detail={"sha256": sha256, "answered": sum(1 for _, a in pairs if a),
                            "questions": len(pairs)})
    pipeline._next_run(session, task, stage, pipeline.stage_extra(session, task, stage))


__all__ = ["MAX_QUESTIONS", "answer", "on_clarify", "questions"]
