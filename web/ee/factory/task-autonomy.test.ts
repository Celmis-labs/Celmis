// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

import { afterEach, describe, expect, it, vi } from "vitest";

import { factoryWriteApi } from "@/ee/factory/factory-api";
import {
  autonomyField, choiceOf, effectiveLevel, overrideOf, workspaceLevelOf,
} from "@/ee/factory/task-autonomy";
import type { FactoryStatusDoc } from "@/lib/factory";

const status = (workspace_autonomy?: "L0" | "L1" | "L2" | null) =>
  ({ workspace_autonomy }) as FactoryStatusDoc;

describe("a task's own level", () => {
  it("is the workspace's while it has none", () => {
    expect(choiceOf(null)).toBe("workspace");
    expect(choiceOf(undefined)).toBe("workspace");
    expect(choiceOf("L2")).toBe("L2");
    expect(overrideOf("workspace")).toBeNull();
    expect(overrideOf("L1")).toBe("L1");
  });

  it("runs the task at the workspace's level, or its own", () => {
    expect(effectiveLevel("workspace", "L0")).toBe("L0");
    expect(effectiveLevel("workspace", null)).toBeNull();
    expect(effectiveLevel("L2", "L0")).toBe("L2");
  });
});

describe("a new task's body", () => {
  it("carries a level only from the workspace's owner", () => {
    expect(autonomyField(true, "L2")).toEqual({ autonomy: "L2" });
    expect(autonomyField(false, "L2")).toEqual({});
  });

  it("carries none for the workspace's level", () => {
    expect(autonomyField(true, "workspace")).toEqual({});
  });
});

describe("the workspace's level for 'As the workspace'", () => {
  it("comes from the status document", () => {
    expect(workspaceLevelOf(status("L1"))).toBe("L1");
  });

  it("falls back to the task's when the task runs at the workspace's", () => {
    expect(workspaceLevelOf(status(), { autonomy: "L0", autonomy_source: "workspace" })).toBe("L0");
    expect(workspaceLevelOf(status(), { autonomy: "L2", autonomy_source: "task" })).toBeNull();
    expect(workspaceLevelOf(status(), { autonomy: "L1", autonomy_source: "parent" })).toBeNull();
  });
});

describe("setAutonomy", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("posts the level, and null for the workspace's", async () => {
    const calls: { url: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
      calls.push({ url, body: JSON.parse(String(init.body)) });
      return new Response(JSON.stringify({ id: "t-1" }), { status: 200, headers: { "content-type": "application/json" } });
    }));

    await factoryWriteApi.setAutonomy("tok", "t-1", "L2");
    await factoryWriteApi.setAutonomy("tok", "t-1", null);

    expect(calls.map((c) => c.url.endsWith("/api/factory/tasks/t-1/autonomy"))).toEqual([true, true]);
    expect(calls.map((c) => c.body)).toEqual([{ autonomy: "L2" }, { autonomy: null }]);
  });
});
