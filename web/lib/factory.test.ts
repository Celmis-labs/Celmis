import { describe, expect, it } from "vitest";

import {
  autonomyChanges, attentionStatus, canCreateTask, factoryMode, holdOf, planSteps, reposOf, revisionSection, waitsForAnswers, type FactoryStatusDoc,
} from "@/lib/factory";

const base: FactoryStatusDoc = {
  licensed: false, trial: false, expires_at: null, ended: false, limits: null,
  tasks_used: 0, repos_used: null, trial_repos: [], installation_id: "inst",
  has_access: true, can_grant: false, grantors: [],
};
const doc = (o: Partial<FactoryStatusDoc>): FactoryStatusDoc => ({ ...base, ...o });

describe("factoryMode", () => {
  it("explains the factory when no key grants it", () => {
    expect(factoryMode(base)).toBe("no_licence");
  });
  it("treats a licence for SSO only (no end date, not ended) as no licence", () => {
    expect(factoryMode(doc({ expires_at: null, ended: false }))).toBe("no_licence");
  });
  it("is active on a trial and on a paid key", () => {
    const trial = doc({ licensed: true, trial: true, expires_at: "2027-01-04T00:00:00Z", limits: { tasks: 2, repos: 1 } });
    expect(factoryMode(trial)).toBe("active");
    expect(factoryMode(doc({ licensed: true, expires_at: "2027-06-01T00:00:00Z" }))).toBe("active");
  });
  it("is ended, read-only, once a key that granted it is no longer in force", () => {
    const s = doc({ licensed: false, ended: true, expires_at: "2026-12-01T00:00:00Z" });
    expect(factoryMode(s)).toBe("ended");
    expect(canCreateTask(s)).toBe(false);
  });
  it("is read-only, not unlicensed, while a trial is paused by the clock", () => {
    const s = doc({ licensed: false, trial: true, suspended: "the clock is more than a day behind the latest time seen" });
    expect(factoryMode(s)).toBe("ended");
    expect(canCreateTask(s)).toBe(false);
  });
  it("offers no new task while the workspace's factory is switched off", () => {
    const s = doc({ licensed: true, switched_off: { by: null, at: "2026-12-22T10:00:00Z" } });
    expect(factoryMode(s)).toBe("active");
    expect(canCreateTask(s)).toBe(false);
  });
  it("offers to buy the module, not a second trial, once the trial was used", () => {
    expect(factoryMode(doc({ trial_used: true }))).toBe("buy_module");
    // A paid key without factory beside a trial that ran out: history stays
    // readable (ended), and the banner offers the module.
    const s = doc({ ended: true, trial_used: true, expires_at: "2026-12-01T00:00:00Z" });
    expect(factoryMode(s)).toBe("ended");
    expect(canCreateTask(s)).toBe(false);
  });
  it("asks for access before showing history", () => {
    expect(factoryMode(doc({ licensed: true, has_access: false }))).toBe("no_access");
    expect(factoryMode(doc({ ended: true, has_access: false }))).toBe("no_access");
  });
  it("offers no new task on a trial that used its tasks", () => {
    const s = doc({ licensed: true, trial: true, limits: { tasks: 2 }, tasks_used: 2 });
    expect(canCreateTask(s)).toBe(false);
  });
});

describe("attentionStatus", () => {
  it("draws waiting (pull request open) like the state machine's ready_for_review", () => {
    expect(attentionStatus("waiting")).toBe("waiting");
    expect(attentionStatus("waiting")).toBe(attentionStatus("ready_for_review"));
    expect(attentionStatus("needs_you")).toBe("waiting");
  });
  it("draws queued (no runner holds the run yet) as queued, apart from running", () => {
    expect(attentionStatus("queued")).toBe("queued");
    expect(attentionStatus("queued")).not.toBe(attentionStatus("running"));
  });
  it("maps the rest and never reads an unknown word as done", () => {
    expect(attentionStatus("running")).toBe("running");
    expect(attentionStatus("done")).toBe("success");
    expect(attentionStatus("failed")).toBe("failed");
    expect(attentionStatus("???")).toBe("waiting");
  });
});

describe("planSteps", () => {
  const step = { n: 1, title: "Schema", repos: ["r1"], depends_on: [] };
  it("is null for a plan of files and for no plan", () => {
    expect(planSteps(undefined)).toBeNull();
    expect(planSteps({})).toBeNull();
    expect(planSteps({ decompose: false, steps: [], docs_step: null })).toBeNull();
  });
  it("reads the steps the artifact carries itself", () => {
    const docs = { ...step, n: 2, title: "Docs", depends_on: [1] };
    expect(planSteps({ decompose: true, steps: [step], docs_step: docs })).toEqual({ steps: [step], docs });
  });
  it("gives an empty list for a split with no steps, so approval stays off", () => {
    expect(planSteps({ decompose: true })).toEqual({ steps: [], docs: null });
  });
});

describe("waitsForAnswers", () => {
  const asked = {
    status: "clarifying",
    runs: [{ stage: "clarify", status: "complete" }],
    artifacts: [{ kind: "clarification", version: 1, questions: ["Which repo?"] }],
  } as unknown as Parameters<typeof waitsForAnswers>[0];
  it("is true once a finished clarify run asked questions", () => {
    expect(waitsForAnswers(asked)).toBe(true);
  });
  it("is false while the clarify run still runs, or asked nothing", () => {
    expect(waitsForAnswers({ ...asked, runs: [{ stage: "clarify", status: "running" }] } as never)).toBe(false);
    expect(waitsForAnswers({ ...asked, artifacts: [{ kind: "clarification", version: 1, questions: [] }] } as never)).toBe(false);
    expect(waitsForAnswers({ ...asked, status: "specifying" } as never)).toBe(false);
  });
});

describe("revisionSection", () => {
  it("leaves a first spec whole", () => {
    expect(revisionSection("## Context\nA")).toEqual({ changes: null, rest: "## Context\nA" });
  });
  it("takes the changes after review apart, up to the next heading of its level", () => {
    const md = "## Changes after review\n- moved X\n### detail\nmore\n## Context\nA";
    expect(revisionSection(md)).toEqual({
      changes: "## Changes after review\n- moved X\n### detail\nmore",
      rest: "## Context\nA",
    });
  });
  it("runs to the end when no heading follows", () => {
    expect(revisionSection("# Spec\n## What changed\nY")).toEqual({ changes: "## What changed\nY", rest: "# Spec" });
  });
});

describe("reposOf", () => {
  const art = (content: string) => ({ content } as Parameters<typeof reposOf>[0]);
  it("reads the repositories of a merge artifact", () => {
    const m = { "o/r": { merge_sha: "abc1234def", number: 7, base_branch: "main", url: "https://x/7" } };
    expect(reposOf(art(JSON.stringify(m)))).toEqual(m);
  });
  it("is null for no artifact, an empty object, a list or text", () => {
    expect(reposOf(undefined)).toBeNull();
    expect(reposOf(art("{}"))).toBeNull();
    expect(reposOf(art("[1]"))).toBeNull();
    expect(reposOf(art("not json"))).toBeNull();
  });
});

describe("holdOf", () => {
  const held = "Celmis did not merge the PR: acme/api: the commit's CI checks could not be read (HTTP 403)";

  it("is null while nothing holds the task", () => {
    expect(holdOf({ status: "pr_open", status_reason: "" })).toBeNull();
    expect(holdOf({ status: "pr_open", status_reason: "  " })).toBeNull();
  });

  it("is null while the task is under way or done, whatever reason it keeps", () => {
    expect(holdOf({ status: "implementing", attention: "running", status_reason: "a person tried the task again" }))
      .toBeNull();
    expect(holdOf({ status: "new", attention: "queued", status_reason: "a person tried the task again" })).toBeNull();
    expect(holdOf({ status: "merged", attention: "done", status_reason: held })).toBeNull();
    expect(holdOf({ status: "pr_open", attention: "needs_you", status_reason: held })).not.toBeNull();
  });

  it("is null where the reason is already shown", () => {
    for (const status of ["failed", "cancelled", "awaiting_patch_approval", "awaiting_diff_review"]) {
      expect(holdOf({ status, status_reason: held })).toBeNull();
    }
  });

  it("gives the reason and each open blocker's fix once", () => {
    const fix = "Give the git connection read access to the commits' CI";
    expect(holdOf({
      status: "pr_open",
      status_reason: held,
      blockers: [
        { id: "a", title: "The policy refused: auto_merge", state: "open", owner: { action: fix } },
        { id: "b", title: "Again", owner: { action: ` ${fix} ` } },
        { id: "c", title: "Old", state: "resolved", owner: { action: "Rebase" } },
        { id: "d", title: "No action", owner: null },
      ],
    })).toEqual({ reason: held, fixes: [fix] });
  });

  it("gives the reason alone when the server sends no blockers", () => {
    expect(holdOf({ status: "awaiting_plan_approval", status_reason: "Celmis did not approve the plan on its own: x" }))
      .toEqual({ reason: "Celmis did not approve the plan on its own: x", fixes: [] });
  });
});

describe("autonomyChanges", () => {
  const art = (id: string, at: string, author: string, autonomy: unknown) =>
    ({ id, kind: "autonomy", version: 1, author, sha256: "", created_at: at, content: "", autonomy }) as never;

  it("lists the task's level changes oldest first, with who made them when the task names them", () => {
    const changes = autonomyChanges({
      accountable_user: { id: "u1", name: "Olena" },
      approvals: [],
      artifacts: [
        art("b", "2026-12-24T10:00:00Z", "user:u2", { to: null, from: "L2", from_source: "task" }),
        art("a", "2026-12-24T09:00:00Z", "user:u1", { to: "L2", from: "L0", from_source: "workspace" }),
        { ...(art("c", "2026-12-24T08:00:00Z", "user:u1", null) as object), kind: "plan" } as never,
      ],
    });
    expect(changes).toEqual([
      { id: "a", at: "2026-12-24T09:00:00Z", to: "L2", from: "L0", fromSource: "workspace", by: "Olena" },
      { id: "b", at: "2026-12-24T10:00:00Z", to: null, from: "L2", fromSource: "task", by: null },
    ]);
  });
});
