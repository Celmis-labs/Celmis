import { describe, expect, it } from "vitest";

import type { FactoryTask } from "@/lib/factory";
import {
  PROGRESS_STAGES, STAGE_KEY, endStatus, hoursRange, hoursText, overviewFromTasks, stageIndex, whatKey,
} from "@/lib/factory-complex";
import { MOCK_OVERVIEW, mockComplex } from "@/lib/factory-complex-mock";

const task = (o: Partial<FactoryTask>): FactoryTask => ({
  id: "t", source: "manual", external_key: "", external_url: "", title: "T", status: "new",
  status_reason: "", attention: "queued", size_class: "small", repo_slugs: [],
  accountable_user: null, created_at: "2026-12-23T08:00:00Z", updated_at: "2026-12-23T08:00:00Z",
  latest_run: null, ...o,
});

describe("overviewFromTasks", () => {
  it("sorts tasks into needs you, running and blocked, and guesses no money", () => {
    const o = overviewFromTasks([
      task({ id: "a", status: "awaiting_plan_approval", attention: "needs_you" }),
      task({ id: "b", status: "implementing", attention: "running", latest_run: { stage: "implement", status: "active", placement: "local" } as FactoryTask["latest_run"] }),
      task({ id: "c", status: "failed", attention: "failed" }),
      task({ id: "d", status: "merged", attention: "done" }),
    ]);
    expect(o.needs_you.map((i) => i.task_id)).toEqual(["a"]);
    expect(o.running.map((i) => [i.task_id, i.what, i.placement])).toEqual([["b", "implement", "local"]]);
    expect(o.blocked.map((i) => [i.task_id, i.what])).toEqual([["c", "failed_run"]]);
    expect(o.week).toBeNull();
    expect(o.complex).toBeNull();
    expect(o.standalone_tasks).toBe(4);
  });
});

describe("whatKey", () => {
  it("names a waiting task by the gate it waits at", () => {
    expect(whatKey("needs_you", "awaiting_plan_approval")).toBe("factory.gate.plan");
    expect(whatKey("needs_you", "decision")).toBe("factory.gate.decision");
    expect(whatKey("running", "implement")).toBe("factory.stage.implement");
    expect(whatKey("blocked", "dependency")).toBe("factory.blocker.dependency");
    expect(whatKey("blocked", "cancelled_step")).toBe("factory.blocker.cancelled_step");
    expect(whatKey("blocked", "no_server_runner")).toBe("factory.blocker.no_server_runner");
    expect(whatKey("needs_you", "step_failed")).toBe("factory.gate.step_failed");
  });
  it("says nothing for a word it does not know", () => {
    expect(whatKey("needs_you", "something_new")).toBeNull();
  });
});

describe("stages", () => {
  it("has a word for every stage, and a rolled-back task stands where it was checked", () => {
    for (const s of PROGRESS_STAGES) expect(STAGE_KEY[s]).toBeTruthy();
    expect(stageIndex("rolled_back")).toBe(PROGRESS_STAGES.indexOf("verifying"));
    expect(stageIndex("unheard_of")).toBe(0);
  });
  it("draws only an ended stage as a state", () => {
    expect(endStatus("building")).toBeNull();
    expect(endStatus("review")).toBeNull();
    expect(endStatus("rolled_back")).toBe("failed");
    expect(endStatus("done")).toBe("success");
  });
});

describe("hoursText", () => {
  const unit = { min: "min", h: "h", d: "d" };
  it("reads minutes, hours and days", () => {
    expect(hoursText(0.3, unit)).toBe("18 min");
    expect(hoursText(5.4, unit)).toBe("5 h");
    expect(hoursText(72, unit)).toBe("3 d");
  });
  it("says the unit of a range once", () => {
    expect(hoursRange(3, 6, unit)).toBe("3–6 h");
    expect(hoursRange(0.6, 2, unit)).toBe("36 min–2 h");
    expect(hoursRange(4, 4.2, unit)).toBe("4 h");
  });
});

describe("the mock", () => {
  it("is marked as a mock and every complex task opens", () => {
    for (const c of MOCK_OVERVIEW.complex ?? []) {
      expect(c.id.startsWith("mock-")).toBe(true);
      expect(mockComplex(c.id)?.id).toBe(c.id);
    }
    expect(mockComplex("mock-nothing")).toBeUndefined();
  });
});
