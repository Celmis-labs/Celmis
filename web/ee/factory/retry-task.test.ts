// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

import { afterEach, describe, expect, it, vi } from "vitest";

import { factoryWriteApi } from "@/ee/factory/factory-api";
import { retryable, retryAs } from "@/ee/factory/retry-task";
import { ApiError } from "@/lib/api";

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

describe("retryAs", () => {
  afterEach(() => vi.restoreAllMocks());
  const done = { id: "t" } as Awaited<ReturnType<typeof factoryWriteApi.retry>>;

  it("tries implementation first and the start on a 409", async () => {
    const retry = vi.spyOn(factoryWriteApi, "retry")
      .mockRejectedValueOnce(new ApiError(409, {}, "plan changed"))
      .mockResolvedValueOnce(done);
    await expect(retryAs("tok", "t", "implement-or-start")).resolves.toBe(done);
    expect(retry.mock.calls.map((c) => c[2])).toEqual(["implement", "start"]);
  });

  it("stops at implementation when the server takes it", async () => {
    const retry = vi.spyOn(factoryWriteApi, "retry").mockResolvedValue(done);
    await retryAs("tok", "t", "implement-or-start");
    expect(retry.mock.calls.map((c) => c[2])).toEqual(["implement"]);
  });

  it("does not try the start on another refusal", async () => {
    const retry = vi.spyOn(factoryWriteApi, "retry").mockRejectedValue(new ApiError(403, {}, "no"));
    await expect(retryAs("tok", "t", "implement-or-start")).rejects.toBeInstanceOf(ApiError);
    expect(retry).toHaveBeenCalledTimes(1);
  });

  it("asks for the step it is given", async () => {
    const retry = vi.spyOn(factoryWriteApi, "retry").mockResolvedValue(done);
    await retryAs("tok", "t", "start");
    expect(retry.mock.calls.map((c) => c[2])).toEqual(["start"]);
  });
});
