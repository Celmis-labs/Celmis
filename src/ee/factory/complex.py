# Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
# see LICENSING.md and ee/README.md in the repository root.
"""A complex task: one the factory takes to a verified deploy in steps
(docs/factory-complex-tasks.md).

A task with ``size_class = "complex"`` goes, after its optional clarify:

1. SPECIFYING: one read-only SPEC run, its claim carrying Celmis's own index
   of the repositories (:func:`context_brief`: their architecture summaries
   and where the symbols the task names live); it answers with context,
   research and ADRs (``SPEC_FORMAT``). Each ADR becomes an ``adr`` artefact.
2. AWAITING_SPEC_APPROVAL: the decision gate. A person approves the spec (its
   ADRs accepted) or sends it back with comments; at autonomy L2 it passes.
3. PLANNING: one PLAN run with ``decompose`` and the approved spec: the steps,
   their order and repositories (``STEPS_FORMAT``, :func:`steps`).
4. AWAITING_PLAN_APPROVAL: a person approves the steps (L0); at L1 and L2
   they pass. Celmis adds a last docs step that depends on every other.
5. IMPLEMENTING: each step is a task of its own (``parent_id``), started by
   the worker once every step it ``depends_on`` merged; each goes through the
   ordinary pipeline, its plan carrying the approved spec. At L1 and L2 a
   step's plan passes when it names its files (the protected paths and the
   diff stay gates). When every step merged, the complex task is merged.

The decisions a person makes are audited like every gate's; one the policy's
autonomy makes is recorded as decided by :data:`AUTONOMY`.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import sqlalchemy as sa

from src.ee.factory import artefacts, eta
from src.ee.factory import policy as policies
from src.factory.protocol import MAX_LONG_TEXT, MAX_PLAN_COMMENTS, MAX_TEXT, Stage
from src.factory.states import TaskStatus

logger = logging.getLogger(__name__)

T = TaskStatus

COMPLEX = "complex"
#: Who an approval the policy's autonomy made is recorded as decided by.
AUTONOMY = "celmis:autonomy"
#: Steps of one complex task, the docs step not counted.
MAX_STEPS = 20
#: A step's own statuses after which the steps that depend on it may start.
DONE = frozenset({T.MERGED.value, T.MEASURING.value, T.MEASURED.value})
#: Characters of one repository's architecture summary in the index brief.
SUMMARY_CHARS = 4000
#: Names the brief looks up in the index, at most, and places per name.
LOOKUPS, PLACES = 8, 5
EVERY_STEP_MERGED = "every step merged"
#: Why a step went back to NEW: its files overlap a step planned before it.
OVERLAP_WAIT = "starts again from the new base once these steps merge, as both change the same files"
DOCS_TITLE = "Docs: README, CHANGELOG and docs"

_ADR = re.compile(r"^\s{0,3}#{2,4}\s*ADR[- ]?(\d{1,3})\s*[:.\u2014\u2013-]\s*(.+?)\s*#*\s*$",
                  re.I | re.M)
_DECISION = re.compile(r"^\s*\**decision\**\s*:\s*\**\s*(.+?)\s*$", re.I | re.M)
_STEPS_HEADING = re.compile(r"^\s{0,3}##\s*steps\s*#*\s*$", re.I | re.M)
_STEP = re.compile(r"^\s{0,3}#{3,4}\s*(\d{1,2})[.)]\s+(.+?)\s*#*\s*$", re.M)
_REPOS = re.compile(r"^\s*\**repos?\**\s*:\s*(.+?)\s*$", re.I | re.M)
_DEPENDS = re.compile(r"^\s*\**depends\s+on\**\s*:\s*(.+?)\s*$", re.I | re.M)
_H2 = re.compile(r"^\s{0,3}##\s", re.M)
_NAME = re.compile(r"`([A-Za-z_][A-Za-z0-9_.]{2,80})`|\b([A-Za-z_]*[a-z][A-Z][A-Za-z0-9]*|"
                   r"[a-z][a-z0-9]*_[a-z0-9_]+)\b")


# ─── what a task is ──────────────────────────────────────────────────


def is_complex(task) -> bool:  # noqa: ANN001
    """A complex task itself, not one of its steps."""
    return (task.size_class or "") == COMPLEX and not task.parent_id


def is_step(task) -> bool:  # noqa: ANN001
    return bool(task.parent_id)


def autonomy_of(session, task):  # noqa: ANN001,ANN201
    from src.factory import autonomy as levels

    return levels.of(session, task)


def autonomy(session, task) -> str:  # noqa: ANN001
    return policies.for_task(session, task).autonomy


def steps_of(session, task) -> list:  # noqa: ANN001
    """A complex task's steps, in the order they were made."""
    from src.db.models import FactoryTask

    rows = list(session.scalars(sa.select(FactoryTask).where(FactoryTask.parent_id == task.id)))
    return sorted(rows, key=lambda r: r.external_id)


def ready(session, task) -> bool:  # noqa: ANN001
    """A task the worker may start: any task that is not a step, and a step
    whose complex task is building and every step it depends on merged."""
    from src.db.models import FactoryTask

    if not task.parent_id:
        return True
    parent = session.get(FactoryTask, task.parent_id)
    if parent is None or parent.status != T.IMPLEMENTING.value:
        return False
    deps = [session.get(FactoryTask, d) for d in task.depends_on or []]
    return all(d is not None and d.status in DONE for d in deps)


# ─── reading what the agent wrote ────────────────────────────────────


_FLAG = re.compile(r"^\s*(?:[-*]\s+)?\**\s*(Blocker|Nuance)\s*\**\s*:\s*\**\s*(.+?)\s*\**\s*$",
                   re.IGNORECASE)
#: Blockers and nuances one spec names, at most each.
MAX_FLAGS = 20


def flags(text: str) -> dict[str, list[str]]:
    """The lines of a spec that start ``Blocker:`` or ``Nuance:`` (bold or
    in a list too), each kind in order, without repeats."""
    out: dict[str, list[str]] = {"blocker": [], "nuance": []}
    for line in text.splitlines():
        m = _FLAG.match(line)
        if not m:
            continue
        kind, said = m.group(1).lower(), " ".join(m.group(2).split()).strip("* ")
        if said and said not in out[kind] and len(out[kind]) < MAX_FLAGS:
            out[kind].append(said[:2000])
    return out


def adrs(text: str) -> list[dict[str, Any]]:
    """The ADRs of a spec: ``### ADR-<n>: <title>`` each, its decision the
    line ``Decision: …`` under it, its body up to the next ADR or section."""
    found = list(_ADR.finditer(text))
    out: list[dict[str, Any]] = []
    for i, m in enumerate(found):
        end = found[i + 1].start() if i + 1 < len(found) else len(text)
        nxt = _H2.search(text, m.end(), end)
        body = text[m.end():nxt.start() if nxt else end].strip()
        decision = _DECISION.search(body)
        out.append({"n": int(m.group(1)), "title": m.group(2).strip()[:300],
                    "decision": decision.group(1).strip()[:500] if decision else "",
                    "body": body[:MAX_TEXT]})
    return out


def section(text: str, name: str) -> str:
    """The body of the ``## <name>`` section, or ""."""
    m = re.search(rf"^\s{{0,3}}##\s*{re.escape(name)}\s*#*\s*$", text, re.I | re.M)
    if m is None:
        return ""
    nxt = _H2.search(text, m.end())
    return text[m.end():nxt.start() if nxt else len(text)].strip()


def steps(text: str, repos: list[str]) -> list[dict[str, Any]]:
    """The steps of a decomposition, in their order: each ``### <n>. <title>``
    under ``## Steps``, its ``Repos:`` (only the task's own; none named means
    all of them) and ``Depends on:`` (earlier steps only), its body the rest."""
    head = _STEPS_HEADING.search(text)
    if head is None:
        return []
    nxt = _H2.search(text, head.end())
    block = text[head.end():nxt.start() if nxt else len(text)]
    found = list(_STEP.finditer(block))
    out: list[dict[str, Any]] = []
    numbers: set[int] = set()
    for i, m in enumerate(found[:MAX_STEPS]):
        n = int(m.group(1))
        if n in numbers:
            continue
        body = block[m.end():found[i + 1].start() if i + 1 < len(found) else len(block)].strip()
        named = _REPOS.search(body)
        chosen = [r for r in re.split(r"[,\s]+", named.group(1).strip("` ")) if r in repos] \
            if named else []
        depends = _DEPENDS.search(body)
        on = sorted({int(d) for d in re.findall(r"\d+", depends.group(1))} & numbers) \
            if depends else []
        out.append({"n": n, "title": m.group(2).strip()[:250], "repos": chosen or list(repos),
                    "depends_on": on, "body": body[:MAX_TEXT]})
        numbers.add(n)
    return out


def docs_step(task, made: list[dict[str, Any]]) -> dict[str, Any]:  # noqa: ANN001
    """The step Celmis adds last: the documentation of every other step."""
    listed = "\n".join(f"- {s['n']}. {s['title']}" for s in made)
    n = max((s["n"] for s in made), default=0) + 1
    return {"n": n, "title": DOCS_TITLE, "repos": list(task.repo_slugs or []),
            "depends_on": [s["n"] for s in made], "docs": True,
            "body": ("Bring the documentation up to date with what the other steps of this task "
                     "changed: the README, the CHANGELOG (or the repository's changelog "
                     "fragments) and the docs that describe the changed behaviour. Change no "
                     f"code.\n\nThe steps:\n{listed}")}


# ─── Celmis's own index, for the spec run ────────────────────────────


def _whole(text: str, what: str) -> str:
    """``text`` for a claim: whole up to MAX_LONG_TEXT; past it, cut with a
    line that says so, so the agent knows what it did not get."""
    if len(text) <= MAX_LONG_TEXT:
        return text
    note = (f"\n\n(The {what} is cut here: {MAX_LONG_TEXT - 200} of {len(text)} characters. "
            "Read the rest on the task's page before you rely on what is missing.)")
    return text[:MAX_LONG_TEXT - 200] + note


def _names(text: str) -> list[str]:
    seen: list[str] = []
    for m in _NAME.finditer(text):
        name = (m.group(1) or m.group(2) or "").strip(".")
        if name and name not in seen:
            seen.append(name)
        if len(seen) >= LOOKUPS:
            break
    return seen


def context_brief(session, task, text: str) -> str:  # noqa: ANN001
    """What Celmis's index says about the task's repositories: each one's
    architecture summary, and where the code names the task's text mentions
    are defined. Written by Celmis, from its index; "" when it knows nothing.
    Nothing here stops a run: an index that cannot be read is left out."""
    from src.db.models import RepoSummary

    parts: list[str] = []
    names = _names(f"{task.title}\n{text}")
    for slug in task.repo_slugs or []:
        lines = [f"## {slug}"]
        try:
            row = session.get(RepoSummary, slug)
        except Exception:  # noqa: BLE001
            session.rollback()
            row = None
        if row is not None and (row.summary_md or "").strip():
            lines += ["", "Architecture (Celmis's summary):", "",
                      row.summary_md.strip()[:SUMMARY_CHARS]]
        places = _places(slug, names)
        if places:
            lines += ["", "Where the names in the task are defined:", *places]
        notes = _notes(task.workspace_id, slug, f"{task.title}\n{text}")
        if notes:
            lines += ["", "What Celmis's notes on the code find closest to the task "
                      "(read these first):", *notes]
        if len(lines) > 1:
            parts.append("\n".join(lines))
    return "\n\n".join(parts)[:MAX_TEXT]


#: Notes of the code a task's context names, at most, per repository.
NOTES = 8


def _notes(workspace_id: str, slug: str, text: str) -> list[str]:
    """The notes of Celmis's vault (its generated docs of the code: modules,
    flows, decisions) closest to the task, by meaning: one embedding call. A
    vault never generated, or one that cannot be read, gives nothing."""
    query = " ".join(text.split())[:1000]
    if not query:
        return []
    try:
        from src.config import get_settings
        from src.retrieval.tier1_vault import VaultRetriever

        hits = VaultRetriever(get_settings(), workspace_id=workspace_id).search(
            query, repo=slug, top_k=NOTES)
    except Exception:  # noqa: BLE001 — no vault is no context
        return []
    out: list[str] = []
    for h in hits:
        if h.repo and h.repo != slug:
            continue
        what = getattr(h, "module", None) or getattr(h, "note_path", "") or "?"
        where = getattr(h, "path", None)
        kind = getattr(h, "type", None) or "note"
        out.append(f"- {what} ({kind})" + (f": {where}" if where else ""))
    return out[:NOTES]


def _places(slug: str, names: list[str]) -> list[str]:
    try:
        from src.mcp_server.tools import find_symbol
    except Exception:  # noqa: BLE001
        return []
    out: list[str] = []
    for name in names:
        try:
            hits = find_symbol(name.rsplit(".", 1)[-1], slug, limit=PLACES)
        except Exception:  # noqa: BLE001 — an index not built is no context
            continue
        for hit in hits[:PLACES]:
            where = hit.get("file") or hit.get("file_path") or hit.get("path") or "?"
            line = hit.get("start_line") or hit.get("line")
            kind = hit.get("kind") or "symbol"
            out.append(f"- `{name}` ({kind}): {where}" + (f":{line}" if line else ""))
    return out


# ─── the runs' extras ────────────────────────────────────────────────


def spec_extra(session, task) -> dict[str, Any]:  # noqa: ANN001
    """What a SPEC run carries: the text's snapshot, Celmis's index brief (kept
    as the task's ``context`` artifact, for its page), and when a spec was sent
    back, that spec and every comment on it."""
    from src.ee.factory import pipeline as p

    fragments = p._fragments(session, task)
    extra: dict[str, Any] = {"snapshot_hash": p._snapshot(task, fragments)}
    brief = context_brief(session, task, "\n".join(f["text"] for f in fragments))
    if brief:
        extra["context"] = brief
        latest = p._latest_artifact(session, task.id, "context")
        if latest is None or latest.content != brief:
            p._add_artifact(session, task, "context", brief, {}, author="celmis")
            session.commit()
    spec = p._latest_artifact(session, task.id, "spec")
    if spec is not None and (spec.structured or {}).get("run_id") in {
            r.id for r in p._this_start(session, task)}:
        extra["previous_plan"] = _whole(spec.content, "specification")
        comments = _sent_back(session, task, spec, gate="spec")
        if comments:
            extra["plan_comments"] = comments[:MAX_PLAN_COMMENTS]
    return extra


def _sent_back(session, task, row, *, gate: str) -> list[dict]:  # noqa: ANN001
    from src.db.models import FactoryApproval

    out: list[dict] = []
    for a in session.scalars(sa.select(FactoryApproval).where(
            FactoryApproval.task_id == task.id, FactoryApproval.artifact_id == row.id,
            FactoryApproval.gate == gate, FactoryApproval.decision == "changes_requested")
            .order_by(FactoryApproval.decided_at)):
        for c in a.comments or []:
            if isinstance(c, dict) and str(c.get("text") or "").strip():
                line = c.get("line")
                out.append({"quote": str(c.get("quote") or "")[:MAX_TEXT],
                            "line": line if isinstance(line, int) and line > 0 else None,
                            "text": str(c["text"])[:MAX_TEXT]})
    return out


def approved_spec(session, task):  # noqa: ANN001,ANN202
    """The spec a person (or the autonomy) approved, of ``task`` or of the
    complex task it is a step of; None when there is none."""
    from src.ee.factory import pipeline as p

    root = artefacts.root_of(session, task)
    spec = p._latest_artifact(session, root.id, "spec")
    if spec is None or p._approval(session, root.id, "spec", spec.id) is None:
        return None
    return spec


def plan_extra(session, task, extra: dict[str, Any]) -> dict[str, Any]:  # noqa: ANN001
    """A plan run's extras for a complex task (a decomposition, with its
    approved spec and the index brief) or one of its steps (the spec)."""
    from src.ee.factory import pipeline as p

    if not (is_complex(task) or is_step(task)):
        return extra
    spec = approved_spec(session, task)
    if spec is not None:
        extra["spec"] = _whole(spec.content, "specification")
    if is_complex(task):
        extra["decompose"] = True
        context = p._latest_artifact(session, task.id, "context")
        if context is not None:
            extra["context"] = context.content[:MAX_TEXT]
    return extra


# ─── the spec ────────────────────────────────────────────────────────


def on_spec(session, task, run) -> None:  # noqa: ANN001
    """The spec a run reported becomes the spec artifact and its ADRs the
    task's ``adr`` artefacts; the task waits at the decision gate, or at L2
    the spec passes."""
    from src.ee.factory import pipeline as p

    if p._stale(session, task, run):
        p._next_run(session, task, Stage.SPEC, spec_extra(session, task))
        return
    text = str((run.result or {}).get("summary") or "")
    found = adrs(text)
    p._add_artifact(session, task, "spec", text, {"run_id": run.id, "adrs": found},
                    author=f"agent:{run.id}", sha256=p.plan_sha256(text))
    owner = artefacts.Owner(kind="person", user_id=task.accountable_user_id,
                            action="Decide the task's ADRs", link=f"/factory/{task.id}")
    for adr in found:
        artefacts.upsert(session, task, "adr", f"adr:{adr['n']}",
                         title=f"ADR-{adr['n']}: {adr['title']}", summary=adr["decision"],
                         body=adr["body"], state="proposed", owner=owner,
                         source=("decision|", ""))
    said = flags(text)
    for n, blocker in enumerate(said["blocker"], 1):
        artefacts.upsert(session, task, "blocker", f"spec:{task.id}:{n}",
                         title=blocker[:200], summary=blocker if len(blocker) > 200 else "",
                         owner=artefacts.Owner("person", task.accountable_user_id,
                                               "Settle it at the spec gate",
                                               f"/factory/{task.id}"),
                         source=("decision|specification", f"/factory/{task.id}"))
    for nuance in said["nuance"]:
        artefacts.upsert(session, task, "nuance", artefacts.nuance_key(nuance),
                         title=nuance[:200], summary=nuance if len(nuance) > 200 else "",
                         source=("decision|specification", f"/factory/{task.id}"))
    if not p._move(session, task, T.SPECIFYING, T.AWAITING_SPEC_APPROVAL):
        session.rollback()
        return
    session.commit()
    logger.info("factory_spec_ready task=%s run=%s adrs=%d", task.id, run.id, len(found))
    if autonomy(session, task) == "L2":
        spec = p._latest_artifact(session, task.id, "spec")
        _approve_spec(session, task, spec, user_id=AUTONOMY)


def approve_spec(session, task, *, user, sha256: str, ip: str | None = None) -> None:  # noqa: ANN001
    from src.ee.factory import pipeline as p

    spec = p._awaiting(session, task, T.AWAITING_SPEC_APPROVAL, "spec", sha256)
    _approve_spec(session, task, spec, user_id=user.id)
    p._audit("factory.spec_approved", task, actor=user.email, actor_id=user.id, ip=ip,
             detail={"sha256": sha256})


def _approve_spec(session, task, spec, *, user_id: str) -> None:  # noqa: ANN001
    from src.ee.factory import pipeline as p

    p._record(session, task, gate="spec", decision="approved", artifact=spec, user_id=user_id,
              snapshot=p._snapshot(task, p._fragments(session, task)))
    kept = set()
    for adr in (spec.structured or {}).get("adrs") or []:
        kept.add(f"adr:{adr['n']}")
        artefacts.upsert(session, task, "adr", f"adr:{adr['n']}",
                         title=f"ADR-{adr['n']}: {adr['title']}", summary=adr["decision"],
                         body=adr["body"], state="accepted", source=("decision|", ""))
    # An ADR of a spec sent back that the approved one no longer has.
    for row in artefacts.of(session, task.id, kind="adr", open_only=True):
        if row.state == "proposed" and row.dedup_key not in kept:
            artefacts.resolve(session, task, "adr", row.dedup_key, by="spec approved",
                              state="superseded")
    if not p._move(session, task, T.AWAITING_SPEC_APPROVAL, T.PLANNING):
        session.rollback()
        raise p.GateRefused(409, "the task moved on while its spec was approved")
    session.commit()
    p._next_run(session, task, Stage.PLAN, p._plan_extra(session, task))


def reject_spec(session, task, *, user, sha256: str, reason: str = "",  # noqa: ANN001
                comments: list[dict] | None = None, ip: str | None = None) -> None:
    """The spec goes back to the agent with every comment, in one batch: one
    new spec run, whose prompt has this spec and the comments."""
    from src.ee.factory import pipeline as p

    batch = [{"quote": str(c.get("quote") or ""), "line": c.get("line"),
              "text": str(c.get("text") or "").strip()} for c in comments or []]
    if reason.strip():
        batch.append({"quote": "", "line": None, "text": reason.strip()})
    batch = [c for c in batch if c["text"]]
    if not batch:
        raise p.GateRefused(422, "say what to change: a reason or at least one comment")
    if len(batch) > MAX_PLAN_COMMENTS:
        raise p.GateRefused(422, f"at most {MAX_PLAN_COMMENTS} comments in one batch")
    spec = p._awaiting(session, task, T.AWAITING_SPEC_APPROVAL, "spec", sha256)
    p._record(session, task, gate="spec", decision="changes_requested", artifact=spec,
              user_id=user.id, comments=batch)
    if not p._move(session, task, T.AWAITING_SPEC_APPROVAL, T.SPECIFYING,
                   f"a person sent the spec back with {len(batch)} comment(s)"):
        session.rollback()
        raise p.GateRefused(409, "the task moved on while its spec was sent back")
    session.commit()
    p._audit("factory.spec_rejected", task, actor=user.email, actor_id=user.id, ip=ip,
             detail={"sha256": sha256, "comments": len(batch)})
    p._next_run(session, task, Stage.SPEC, spec_extra(session, task))


# ─── the decomposition ───────────────────────────────────────────────


def on_decomposition(session, task, run) -> None:  # noqa: ANN001
    """The steps a decomposition reported become the plan artifact; the task
    waits for a person (L0) or, at L1 and L2, its steps are made at once."""
    from src.ee.factory import pipeline as p

    if p._stale(session, task, run):
        p._next_run(session, task, Stage.PLAN, p._plan_extra(session, task))
        return
    text = str((run.result or {}).get("summary") or "")
    made = steps(text, list(task.repo_slugs or []))
    p._add_artifact(session, task, "plan", text,
                    {"run_id": run.id, "decompose": True, "steps": made,
                     "docs_step": docs_step(task, made) if made else None},
                    author=f"agent:{run.id}", sha256=p.plan_sha256(text))
    reason = "" if made else "the decomposition named no steps under `## Steps`"
    if not p._move(session, task, T.PLANNING, T.AWAITING_PLAN_APPROVAL, reason):
        session.rollback()
        return
    session.commit()
    plan = p._latest_artifact(session, task.id, "plan")
    p._emit(session, "plan_ready", task, plan=plan)
    if made and autonomy(session, task) in ("L1", "L2"):
        _approve_steps(session, task, plan, user_id=AUTONOMY)


def approve_decomposition(session, task, *, user, sha256: str, ip: str | None = None) -> None:  # noqa: ANN001
    from src.ee.factory import pipeline as p

    plan = p._awaiting(session, task, T.AWAITING_PLAN_APPROVAL, "plan", sha256)
    if not (plan.structured or {}).get("steps"):
        raise p.GateRefused(422, "the decomposition names no steps; send it back")
    _approve_steps(session, task, plan, user_id=user.id)
    p._audit("factory.plan_approved", task, actor=user.email, actor_id=user.id, ip=ip,
             detail={"sha256": sha256, "steps": len(plan.structured["steps"])})


def _approve_steps(session, task, plan, *, user_id: str) -> None:  # noqa: ANN001
    """Record the approval, make each step a task (the docs step last), and
    the complex task is building."""
    import hashlib
    import uuid

    from src.db.models import FactoryArtifact, FactoryTask
    from src.ee.factory import pipeline as p

    p._record(session, task, gate="plan", decision="approved", artifact=plan, user_id=user_id,
              snapshot=p._snapshot(task, p._fragments(session, task)))
    made = list((plan.structured or {}).get("steps") or [])
    docs = (plan.structured or {}).get("docs_step")
    every = [*made, docs] if docs else made
    goal = p._latest_artifact(session, task.id, "brief")
    ids: dict[int, str] = {}
    for st in every:
        ids[st["n"]] = str(uuid.uuid4())
    for st in every:
        child = FactoryTask(
            id=ids[st["n"]], workspace_id=task.workspace_id, source="manual", site="",
            external_id=f"{task.id}:step:{st['n']:03d}", title=f"{st['title']}"[:300],
            status=T.NEW.value, size_class="small", accountable_user_id=task.accountable_user_id,
            repo_slugs=list(st["repos"]), parent_id=task.id,
            depends_on=[ids[d] for d in st["depends_on"] if d in ids])
        session.add(child)
        session.flush()
        text = (f"{st['body']}\n\nThis is step {st['n']} of {len(every)} of the task "
                f"\"{task.title}\".")
        if goal is not None and goal.content.strip():
            text += f" The task as a person wrote it:\n\n{goal.content}"
        text = text[:MAX_TEXT]
        session.add(FactoryArtifact(
            id=str(uuid.uuid4()), workspace_id=task.workspace_id, task_id=child.id,
            kind="brief", version=1, content=text,
            sha256=hashlib.sha256(text.encode()).hexdigest(), author=f"agent:{plan.author}"))
    if not p._move(session, task, T.AWAITING_PLAN_APPROVAL, T.IMPLEMENTING):
        session.rollback()
        raise p.GateRefused(409, "the task moved on while its steps were approved")
    session.commit()
    logger.info("factory_steps_made task=%s steps=%d", task.id, len(every))
    # A step's order is shown on the steps (their depends_on), not as blockers:
    # waiting for an earlier step is the plan, not something stuck.
    p.kick()


#: How a plan's reason starts when the autonomy would pass it but something holds it.
PLAN_HELD = "Celmis did not approve the plan on its own: "


def _plan_holds(session, task, plan, paths: list[str], level: str) -> str:  # noqa: ANN001
    """Why a plan the autonomy would pass waits for a person: no files named,
    or, at L2 (where the merge follows on its own), no check that runs the
    code's tests. Protected paths and files that run in CI hold nothing at
    L2 (the owner's word, 23.12.2026: a person is not asked about them)."""
    from src.ee.factory import evidence
    from src.ee.factory import pipeline as p

    if not paths:
        return "it names no files under `## Files`"
    if any(not p.check_path(x) for x in paths) or len(paths) > p.MAX_PATHS:
        return "it names files Celmis does not take as a boundary"
    if level != "L2":
        return ""
    pol = policies.for_task(session, task)
    checks = [*((plan.structured or {}).get("verify_commands") or []),
              *p._merged_steps_checks(session, task), *pol.verify_commands, *pol.hidden_checks]
    if not evidence.docs_only(paths) and not any(evidence.runs_tests(c) for c in checks):
        return ("its `## Verify` runs no test of the change (a compile, a lint or nothing); "
                "name the commands that run the tests")
    return ""


def after_step_plan(session, task, plan) -> None:  # noqa: ANN001
    """A plan is ready: it passes without a person for a step of a complex
    task at L1 and L2, and for any task at L2, unless :func:`_plan_holds`
    says why not (the task's reason says it then). The protected paths and
    the diff are gates still."""
    from src.ee.factory import pipeline as p

    paths = list((plan.structured or {}).get("allowed_paths") or [])
    if is_step(task) and _waits_for_overlap(session, task, plan, paths):
        return
    level = autonomy(session, task)
    if not (level == "L2" or (is_step(task) and level == "L1")):
        return
    why = _plan_holds(session, task, plan, paths, level)
    if why:
        task.status_reason = f"{PLAN_HELD}{why}"[:500]
        session.commit()
        return
    p._record(session, task, gate="plan", decision="approved", artifact=plan, user_id=AUTONOMY,
              snapshot=p._snapshot(task, p._fragments(session, task)),
              comments=[{"allowed_paths": paths}])
    if not p._move(session, task, T.AWAITING_PLAN_APPROVAL, T.IMPLEMENTING):
        session.rollback()
        return
    session.commit()
    p.advance(session, task, heavy=False)


def _overlap(mine: list[str], theirs: list[str]) -> list[str]:
    """The paths of ``mine`` that ``theirs`` names too (as a path or a glob,
    either way round)."""
    from src.ee.factory import pipeline as p

    return sorted({a for a in mine for b in theirs
                   if a == b or p._matches(a, b) or p._matches(b, a)})


def _waits_on(steps: list, step, target_id: str) -> bool:  # noqa: ANN001
    """``step`` waits, through the steps it depends on, for ``target_id``."""
    by_id = {s.id: s for s in steps}
    seen: set[str] = set()
    todo = list(step.depends_on or [])
    while todo:
        dep = todo.pop()
        if dep == target_id:
            return True
        if dep in seen or dep not in by_id:
            continue
        seen.add(dep)
        todo.extend(by_id[dep].depends_on or [])
    return False


def _waits_for_overlap(session, task, plan, paths: list[str]) -> bool:  # noqa: ANN001
    """A step whose plan changes files that a sibling not merged yet planned
    to change first starts again once that sibling merged: from the new base,
    so the two never conflict. The older plan goes first (the step's number
    breaks a tie); the wait is the step's ``depends_on``, shown on the steps."""
    from src.ee.factory import pipeline as p

    if not paths:
        return False
    parent = p._parent(session, task)
    mine = (p._utc(plan.created_at), task.external_id or "")
    first: list[tuple[Any, list[str]]] = []
    siblings = list(steps_of(session, parent)) if parent is not None else []
    for sib in siblings:
        if (sib.id == task.id or sib.id in (task.depends_on or [])
                or sib.status in DONE | {T.FAILED.value, T.CANCELLED.value}
                or _waits_on(siblings, sib, task.id)):
            continue
        theirs = p._latest_artifact(session, sib.id, "plan")
        if theirs is None or (p._utc(theirs.created_at), sib.external_id or "") >= mine:
            continue
        shared = _overlap(paths, list((theirs.structured or {}).get("allowed_paths") or []))
        if shared:
            first.append((sib, shared))
    if not first:
        return False
    names = "; ".join(f"step {_step_number(sib) or sib.title} ({', '.join(shared[:5])})"
                      for sib, shared in first)
    task.depends_on = [*(task.depends_on or []), *[sib.id for sib, _ in first]]
    if not p._move(session, task, T.AWAITING_PLAN_APPROVAL, T.NEW,
                   f"{OVERLAP_WAIT}: {names}"):
        session.rollback()
        return False
    session.commit()
    logger.info("factory_step_waits task=%s for=%s", task.id, [s.id for s, _ in first])
    return True


# ─── the complex task while its steps run ────────────────────────────


def follow_steps(session, task) -> None:  # noqa: ANN001
    """IMPLEMENTING: once every step merged, the complex task is merged."""
    from src.ee.factory import pipeline as p

    made = steps_of(session, task)
    if not made or any(s.status not in DONE for s in made):
        return
    if not p._move(session, task, T.IMPLEMENTING, T.MERGED, EVERY_STEP_MERGED):
        session.rollback()
        return
    session.commit()
    logger.info("factory_complex_merged task=%s steps=%d", task.id, len(made))
    p._emit(session, "finished", task, status=T.MERGED.value)


# ─── what the pages read ─────────────────────────────────────────────

#: A complex task's status as the stage of its way to production
#: (web/lib/factory-complex.ts PROGRESS_STAGES).
_STAGE = {
    T.NEW.value: "research", T.NEEDS_TRIAGE.value: "research",
    T.AWAITING_TASK_APPROVAL.value: "research", T.CLARIFYING.value: "research",
    T.SPECIFYING.value: "research", T.AWAITING_SPEC_APPROVAL.value: "deciding",
    T.PLANNING.value: "deciding", T.AWAITING_PLAN_APPROVAL.value: "deciding",
    T.IMPLEMENTING.value: "building", T.MERGED.value: "done",
    T.MEASURING.value: "verifying", T.MEASURED.value: "done",
    T.CANCELLED.value: "cancelled",
}
#: Statuses that wait for a person.
GATES = frozenset({T.NEEDS_TRIAGE.value, T.AWAITING_TASK_APPROVAL.value,
                   T.AWAITING_SPEC_APPROVAL.value, T.AWAITING_PLAN_APPROVAL.value,
                   T.AWAITING_PATCH_APPROVAL.value, T.AWAITING_DIFF_REVIEW.value,
                   T.PR_OPEN.value})


def stage(task, made: list) -> str:  # noqa: ANN001
    if task.status == T.FAILED.value:
        if "rolled back" in (task.status_reason or ""):
            return "rolled_back"
        return "building" if made else "deciding"
    if task.status == T.IMPLEMENTING.value and made and all(
            s.status in DONE or s.status == T.PR_OPEN.value for s in made):
        return "review"
    return _STAGE.get(task.status, "research")


def summary(session, task, *, people, runs: list | None = None) -> dict[str, Any]:  # noqa: ANN001
    """A complex task as the overview lists it (``ComplexTaskSummary``)."""
    from src.db.models import FactoryRun
    from src.ee.factory import pipeline as p

    made = steps_of(session, task)
    ids = [task.id, *[s.id for s in made]]
    if runs is None:
        runs = list(session.scalars(sa.select(FactoryRun).where(FactoryRun.task_id.in_(ids))))
    runs = [r for r in runs if r.task_id in ids]
    pol = policies.for_task(session, task)
    goal = p._latest_artifact(session, task.id, "brief")
    blockers = artefacts.of(session, task.id, kind="blocker", open_only=True)
    waiting = sum(1 for t in [task, *made] if t.status in GATES or _asks(session, t))
    moments = [task.updated_at, *[s.updated_at for s in made],
               *[r.finished_at or r.heartbeat_at or r.started_at or r.created_at for r in runs]]
    moments = [d for d in moments if d is not None]
    last = max(moments, key=p._utc) if moments else None
    own = [s for s in made if s.status in DONE]
    spent = round(p.tree_spent(session, task), 4)
    cap = _cap(session, task, pol, made, runs)
    level = autonomy_of(session, task)
    held = stopped(task, made, spent=spent, cap=cap, run_budget=pol.run_budget_usd)
    return {
        "id": task.id, "title": task.title,
        "goal": (goal.content if goal is not None else "")[:2000],
        "stage": stage(task, made), "autonomy": pol.autonomy,
        "autonomy_source": level.source, "autonomy_override": level.override,
        "accountable_user": people.get(task.accountable_user_id),
        "repo_slugs": list(task.repo_slugs or []),
        "steps_total": len(made), "steps_done": len(own),
        # Stopped, it reaches production at no time a person did not set;
        # done, it is there.
        "eta": None if held is not None or task.status in DONE else eta.estimate(
            session, task, made, placement=_placement(runs),
            gates_left=_gates_left(task, made, pol.autonomy, diff_gate=pol.diff_gate),
            level=pol.autonomy),
        "money": {"spent_usd": spent,
                  "cap_usd": cap,
                  "subscription_usd": round(sum(float(r.spent_usd or 0) for r in runs
                                                if r.model_source == "subscription"), 4)},
        "blockers": len(blockers),
        # Each stopped step waits for a person; a cap alone, for one.
        "needs_you": waiting + ((len(held["steps"]) or 1) if held is not None else 0),
        "stopped": held,
        "hard_stop": next((k for k in (hard_stop_of(session, t) for t in [task, *made]) if k),
                          None),
        "deploy": None,
        "last_activity_at": last.isoformat() if last is not None else None,
    }


def stopped(task, made: list, *, spent: float, cap: float,  # noqa: ANN001
            run_budget: float) -> dict[str, Any] | None:
    """What stops an open complex task until a person acts, for the banner
    that says why it waits (``ComplexTaskSummary.stopped``): its steps that
    failed or were cancelled (each tried again with POST …/tasks/{id}/retry),
    and whether its money limit refuses the next run (``over_cap``: raise
    the policy's run budget times ``task_cost_multiple``). None while nothing
    stops it, and once it ended."""
    from src.ee.factory import pipeline as p

    if task.status in DONE | {T.FAILED.value, T.CANCELLED.value}:
        return None
    held = [s for s in made if s.status in (T.FAILED.value, T.CANCELLED.value)]
    over = spent + float(run_budget) > float(cap) + 1e-9
    if not held and not over:
        return None
    return {"steps": [{"task_id": s.id, "title": s.title, "index": _step_number(s),
                       "status": s.status, "reason": (s.status_reason or "")[:500],
                       "stop": p.stop_of(s.status_reason or "")} for s in held],
            "over_cap": over, "spent_usd": spent, "cap_usd": float(cap),
            "run_budget_usd": float(run_budget),
            "actions": [*(["retry_step"] if held else []), *(["raise_cap"] if over else [])]}


def hard_stop_of(session, task) -> str | None:  # noqa: ANN001
    """The hard stop ``task`` waits at, as the pages name it
    (``HardStop``): protected paths before a push, a diff the policy would
    let through held all the same, a money limit that refused a run, or a PR
    Celmis held back from the merge at L2."""
    from src.ee.factory import pipeline as p

    if task.status == T.AWAITING_PATCH_APPROVAL.value:
        return "protected_path"
    if task.status == T.AWAITING_DIFF_REVIEW.value:
        diff = p._latest_artifact(session, task.id, "diff")
        reason = str((diff.structured or {}).get("gate_reason") or "") if diff else ""
        return p.stop_of(reason) if reason else None
    if task.status in (T.FAILED.value, T.PR_OPEN.value):
        return p.stop_of(task.status_reason or "")
    return None


def _placement(runs: list) -> str:
    """Where the task's work runs: its newest run's placement (VERIFY is
    always the server's, so it says nothing), else the server."""
    own = [r for r in runs if r.stage != Stage.VERIFY.value and r.created_at is not None]
    newest = max(own, key=lambda r: (r.created_at.replace(tzinfo=None), r.id), default=None)
    return newest.placement if newest is not None else "server"


def _step_number(step) -> int | None:  # noqa: ANN001
    """The step's number in its task's decomposition (``<parent>:step:<n>``)."""
    _, _, n = str(step.external_id or "").rpartition(":step:")
    return int(n) if n.isdigit() else None


def _cap(session, task, pol, made: list | None = None,  # noqa: ANN001
         runs: list | None = None) -> float:
    """The money limit of the task and its steps together: while it runs, the
    policy's now (what its next run is held to, raised or lowered); once it
    ended, the one its last run was held to, which may be a step's: the
    task's own record stays as it was when it decomposed."""
    from src.ee.factory import pipeline as p

    if task.status not in DONE | {T.FAILED.value, T.CANCELLED.value}:
        return float(pol.task_cost_limit_usd)
    tree = {t.id: t for t in [task, *(made or [])]}
    # A step's run never comes before the decomposition that made the step:
    # of runs made in the same instant, a step's is the later.
    last = max((r for r in runs or [] if r.task_id in tree and r.created_at is not None),
               key=lambda r: (p._utc(r.created_at), r.task_id != task.id), default=None)
    for one in ([tree[last.task_id]] if last is not None else []) + [task]:
        base = p._base_row(session, one)
        recorded = (base.structured or {}).get("task_cost_limit_usd") if base is not None else None
        if recorded is not None:
            return float(recorded)
    return float(pol.task_cost_limit_usd)


def _asks(session, task) -> bool:  # noqa: ANN001
    """``task`` waits in CLARIFYING for a person's answers to its questions."""
    from src.ee.factory import pipeline as p

    if task.status != T.CLARIFYING.value:
        return False
    asked = p._latest_artifact(session, task.id, "clarification")
    if asked is None or not (asked.structured or {}).get("questions"):
        return False
    answered = p._latest_artifact(session, task.id, "answers")
    return answered is None or (answered.structured or {}).get("clarification_id") != asked.id


def _gates_left(task, made: list, level: str, *, diff_gate: bool = True) -> int:  # noqa: ANN001
    """Decisions a person still makes on the way, one for each gate: the spec
    (L0, L1) and the steps (L0) of the task; of each step not merged, its plan
    (L0), its diff (L0, unless the policy pushes before the diff review) and
    its merge (L0, L1). None at L2."""
    if level == "L2":
        return 0
    before = {T.NEW.value, T.CLARIFYING.value, T.SPECIFYING.value, T.AWAITING_SPEC_APPROVAL.value}
    unplanned = {T.NEW.value, T.NEEDS_TRIAGE.value, T.AWAITING_TASK_APPROVAL.value,
                 T.CLARIFYING.value, T.SPECIFYING.value, T.PLANNING.value,
                 T.AWAITING_PLAN_APPROVAL.value}
    left = 0
    if task.status in before:
        left += 1
    if task.status in before | {T.PLANNING.value, T.AWAITING_PLAN_APPROVAL.value} and level == "L0":
        left += 1
    for s in made:
        if s.status in DONE or s.status == T.CANCELLED.value:
            continue
        if level == "L0" and s.status in unplanned:
            left += 1   # its plan
        if level == "L0" and diff_gate and s.status != T.PR_OPEN.value:
            left += 1   # its diff
        left += 1       # its merge
    return left


def detail(session, task, *, people, task_out, latest_runs) -> dict[str, Any]:  # noqa: ANN001
    """A complex task's own view (``ComplexTaskDetail``)."""
    from src.db.models import FactoryRun
    from src.ee.factory import pipeline as p

    made = steps_of(session, task)
    ids = [task.id, *[s.id for s in made]]
    runs = list(session.scalars(sa.select(FactoryRun).where(FactoryRun.task_id.in_(ids))))
    body = summary(session, task, people=people, runs=runs)
    latest = latest_runs(session, task.workspace_id, [s.id for s in made])
    body["steps"] = [{**{k: v for k, v in task_out(s, latest.get(s.id), people).items()
                         if k in ("id", "title", "status", "attention", "status_reason",
                                  "repo_slugs", "latest_run")},
                      "task_id": s.id, "index": _step_number(s),
                      "hard_stop": hard_stop_of(session, s),
                      "depends_on": list(s.depends_on or [])} for s in made]
    by_id = {t.id: t for t in [task, *made]}
    now = []
    for r in sorted(runs, key=lambda r: p._utc(r.created_at), reverse=True):
        if r.status in ("active", "awaiting_input", "pending"):
            t = by_id[r.task_id]
            now.append({"task_id": t.id, "title": t.title,
                        "parent_id": task.id if t.id != task.id else None,
                        "parent_title": task.title if t.id != task.id else None,
                        "what": r.stage, "placement": r.placement,
                        "since": (r.started_at or r.created_at).isoformat()})
    body["now"] = now
    gate = next((t for t in [task, *made] if t.status in GATES), None)
    body["next_gate"] = None if gate is None else {
        "task_id": gate.id, "title": gate.title,
        "parent_id": task.id if gate.id != task.id else None,
        "parent_title": task.title if gate.id != task.id else None,
        "what": gate.status, "since": gate.updated_at.isoformat() if gate.updated_at else None}
    rows = artefacts.of(session, task.id)
    body["artefacts"] = [_with_names(artefacts.artefact_out(r), people) for r in rows]
    context = p._latest_artifact(session, task.id, "context")
    spec = p._latest_artifact(session, task.id, "spec")
    body["context_brief"] = context.content if context is not None else None
    body["research_note"] = (section(spec.content, "Research") or None) if spec else None
    return body


def _with_names(out: dict[str, Any], people) -> dict[str, Any]:  # noqa: ANN001
    owner = out.get("owner")
    if owner and owner.get("user_id"):
        person = people.get(owner["user_id"])
        if isinstance(person, dict):
            owner["name"] = person.get("name") or person.get("email")
    return out


__all__ = ["AUTONOMY", "COMPLEX", "DONE", "MAX_STEPS", "adrs", "after_step_plan",
           "approve_decomposition", "approve_spec", "context_brief", "detail", "docs_step",
           "follow_steps", "is_complex", "is_step", "on_decomposition", "on_spec", "plan_extra",
           "ready", "reject_spec", "section", "spec_extra", "stage", "steps", "steps_of",
           "stopped", "summary"]
