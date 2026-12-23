import { describe, expect, it } from "vitest";

import { etaText, moneyText } from "@/app/(app)/factory/_components/overview";
import type { ComplexTaskSummary } from "@/lib/factory-complex";

// The key and its values, so a test reads which sentence was chosen.
const t = ((key: string, v?: Record<string, unknown>) =>
  v ? `${key} ${JSON.stringify(v)}` : key) as unknown as Parameters<typeof etaText>[0];

const eta = { basis: "history", low_hours: 0.01, high_hours: 0.02, gates_left: 0 } as ComplexTaskSummary["eta"];
const money = { spent_usd: 15.81, cap_usd: 6 };

describe("an ended complex task", () => {
  it("is Done, not minutes from production, whatever eta says", () => {
    expect(etaText(t, { eta, stopped: null, stage: "done" })).toBe("factory.progress.done");
    expect(etaText(t, { eta: null, stopped: null, stage: "done" })).toBe("factory.progress.done");
  });

  it("has no time ahead once rolled back or cancelled", () => {
    expect(etaText(t, { eta, stopped: null, stage: "rolled_back" })).toBe("—");
    expect(etaText(t, { eta, stopped: null, stage: "cancelled" })).toBe("—");
  });

  it("shows what it spent without a limit it is no longer held to", () => {
    expect(moneyText(t, money, "done")).toBe("$15.81");
    expect(moneyText(t, money, "cancelled")).toBe("$15.81");
  });
});

describe("an open complex task", () => {
  it("keeps its estimate and its limit", () => {
    expect(etaText(t, { eta, stopped: null, stage: "building" })).toMatch(/^factory\.eta\.range /);
    expect(moneyText(t, money, "building")).toMatch(/^factory\.money\.ofCap /);
    expect(moneyText(t, money)).toMatch(/^factory\.money\.ofCap /);
  });
});
