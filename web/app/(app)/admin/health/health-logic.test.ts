import { describe, expect, it } from "vitest";

import { healthTone, summarize } from "./health-logic";

describe("health statuses", () => {
  it("sorts the words the endpoint uses into verdicts and settings", () => {
    expect(healthTone("healthy")).toBe("ok");
    expect(healthTone("connected")).toBe("ok");
    expect(healthTone("degraded")).toBe("partial");
    expect(healthTone("unreachable")).toBe("failed");
    expect(healthTone("error")).toBe("failed");
    for (const s of ["configured", "not_configured", "enabled", "disabled", "something_new"]) {
      expect(healthTone(s)).toBe("setting");
    }
  });

  it("counts only verdicts as needing attention, never a setting", () => {
    const s = summarize([
      { status: "connected" }, { status: "degraded" }, { status: "error" },
      { status: "not_configured" }, { status: "disabled" },
    ]);
    expect(s).toEqual({ total: 5, ok: 1, degraded: 1, failed: 1 });
    expect(summarize([])).toEqual({ total: 0, ok: 0, degraded: 0, failed: 0 });
  });
});
