// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

import { afterEach, describe, expect, it, vi } from "vitest";

import { factoryWriteApi } from "@/ee/factory/factory-api";
import { retryable, retryAs } from "@/ee/factory/retry-task";
import { ApiError } from "@/lib/api";
import { factoryApi } from "@/lib/factory";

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
  const detail = (retry_from: "start" | "implement" | null) =>
    ({ retry_from }) as Awaited<ReturnType<typeof factoryApi.task>>;

  it("asks where the task can start, then posts that once", async () => {
    for (const from of ["implement", "start"] as const) {
      vi.spyOn(factoryApi, "task").mockResolvedValue(detail(from));
      const retry = vi.spyOn(factoryWriteApi, "retry").mockResolvedValue(done);
      await expect(retryAs("tok", "t", "where-it-can")).resolves.toBe(done);
      expect(retry.mock.calls.map((c) => c[2])).toEqual([from]);
      vi.restoreAllMocks();
    }
  });

  it("does not start over when the server refuses", async () => {
    vi.spyOn(factoryApi, "task").mockResolvedValue(detail("implement"));
    const retry = vi.spyOn(factoryWriteApi, "retry").mockRejectedValue(new ApiError(409, {}, "the task moved on"));
    await expect(retryAs("tok", "t", "where-it-can")).rejects.toBeInstanceOf(ApiError);
    expect(retry).toHaveBeenCalledTimes(1);
  });

  it("does not start over when the money limit refuses", async () => {
    vi.spyOn(factoryApi, "task").mockResolvedValue(detail("implement"));
    const retry = vi.spyOn(factoryWriteApi, "retry").mockRejectedValue(new ApiError(402, {}, "raise the run budget"));
    await expect(retryAs("tok", "t", "where-it-can")).rejects.toMatchObject({ status: 402 });
    expect(retry).toHaveBeenCalledTimes(1);
  });

  it("asks for the step it is given without reading the task", async () => {
    const read = vi.spyOn(factoryApi, "task");
    const retry = vi.spyOn(factoryWriteApi, "retry").mockResolvedValue(done);
    await retryAs("tok", "t", "start");
    expect(retry.mock.calls.map((c) => c[2])).toEqual(["start"]);
    expect(read).not.toHaveBeenCalled();
  });
});
