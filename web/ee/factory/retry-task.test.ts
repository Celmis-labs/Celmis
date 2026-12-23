// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

import { describe, expect, it } from "vitest";

import { retryable } from "@/ee/factory/retry-task";

describe("retryable", () => {
  it("offers a failed task always", () => {
    expect(retryable({ status: "failed", retry_from: "start" })).toBe(true);
    expect(retryable({ status: "failed", retry_from: null })).toBe(true);
  });

  it("offers a cancelled task where the server says it can start", () => {
    expect(retryable({ status: "cancelled", retry_from: "implement" })).toBe(true);
    expect(retryable({ status: "cancelled", retry_from: "start" })).toBe(true);
    expect(retryable({ status: "cancelled", retry_from: null })).toBe(false);
    expect(retryable({ status: "cancelled" })).toBe(false);
  });

  it("does not offer a task that has not ended", () => {
    expect(retryable({ status: "implementing", retry_from: null })).toBe(false);
  });
});
