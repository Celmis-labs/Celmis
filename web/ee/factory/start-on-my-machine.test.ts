// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.
import { describe, expect, it } from "vitest";

import type { FactoryArtifact, FactoryTaskDetail } from "@/lib/factory";

import type { MyRunner } from "./factory-api";
import { coversTask, placeableNow, placementChoice, runsLocally } from "./start-on-my-machine";

const placement = (content: string, version = 1): FactoryArtifact => ({
  id: `p${version}`, kind: "placement", version, author: "user:u1", sha256: "x",
  created_at: "2026-12-23T10:00:00Z", content,
});
const runner = (repo_slugs: string[], placement = "local"): MyRunner => ({
  id: "r", name: "laptop", placement, os: "darwin", engines: ["claude-code"], repo_slugs,
  created_at: null, last_seen_at: null,
});

describe("runsLocally", () => {
  it("reads the latest placement the server recorded", () => {
    expect(runsLocally({ artifacts: [] })).toBe(false);
    expect(runsLocally({ artifacts: [placement('{"placement": "local"}')] })).toBe(true);
    expect(runsLocally({
      artifacts: [placement('{"placement": "local"}'), placement('{"placement": "server"}', 2)],
    })).toBe(false);
    expect(runsLocally({ artifacts: [placement("not json")] })).toBe(false);
  });
});

describe("coversTask", () => {
  it("needs one local runner registered for every repository of the task", () => {
    expect(coversTask([runner(["a", "b"])], ["a", "b"])).toBe(true);
    expect(coversTask([runner(["a"]), runner(["b"])], ["a", "b"])).toBe(false);
    expect(coversTask([runner(["a"], "server")], ["a"])).toBe(false);
    expect(coversTask([runner(["a"])], [])).toBe(false);
  });
});

describe("placementChoice", () => {
  it("offers only the placement the task is not in", () => {
    expect(placementChoice(true, true)).toBe("server");
    expect(placementChoice(true, false)).toBe("server");
    expect(placementChoice(false, true)).toBe("local");
    expect(placementChoice(false, false)).toBeNull();
  });
});

describe("placeableNow", () => {
  const run = (status: string) => ({ status }) as FactoryTaskDetail["runs"][number];
  it("offers a move only where the server takes it and no run is under way", () => {
    expect(placeableNow({ status: "awaiting_plan_approval", runs: [run("complete")] })).toBe(true);
    expect(placeableNow({ status: "implementing", runs: [run("complete"), run("pending")] })).toBe(true);
    expect(placeableNow({ status: "implementing", runs: [run("complete"), run("active")] })).toBe(false);
    expect(placeableNow({ status: "planning", runs: [run("awaiting_input")] })).toBe(false);
    expect(placeableNow({ status: "verifying", runs: [] })).toBe(false);
  });
});
