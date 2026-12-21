import { describe, expect, it } from "vitest";

import type { AccessRule } from "@/lib/api";
import {
  bodyOf, canSave, EMPTY_RULE, formOf, mergeGlobs, repoLabel, ruleFor, seesStatus, sortRules, unruledRows,
} from "./access-model";

const rule = (over: Partial<AccessRule> = {}): AccessRule => ({
  id: "r1", workspace_id: "w", team_id: "t1", team_name: "Backend", repo_slug: "org/api",
  visibility: "metadata", allow_globs: ["src/**"], deny_globs: ["**/.env*"],
  sensitivity_tags: ["creds"], note: "why", ...over,
});

describe("rule form", () => {
  it("opens an existing rule filled in and sends it back unchanged", () => {
    const r = rule();
    const body = bodyOf(formOf(r));
    expect(body).toEqual({
      team_id: "t1", repo_slug: "org/api", visibility: "metadata", allow_globs: ["src/**"],
      deny_globs: ["**/.env*"], sensitivity_tags: ["creds"], note: "why",
    });
  });
  it("trims the repository and the note", () => {
    const body = bodyOf({ ...EMPTY_RULE, repoSlug: " org/x ", teamId: "t", note: "  hi " });
    expect(body.repo_slug).toBe("org/x");
    expect(body.note).toBe("hi");
  });
  it("needs a repository and a team", () => {
    expect(canSave(EMPTY_RULE)).toBe(false);
    expect(canSave({ ...EMPTY_RULE, repoSlug: "a" })).toBe(false);
    expect(canSave({ ...EMPTY_RULE, repoSlug: "a", teamId: "t" })).toBe(true);
  });
});

describe("ruleFor", () => {
  it("finds the rule a pair already has, so saving can say it replaces it", () => {
    expect(ruleFor([rule()], "org/api", "t1")?.id).toBe("r1");
    expect(ruleFor([rule()], "org/api", "t2")).toBeUndefined();
    expect(ruleFor([rule()], "", "t1")).toBeUndefined();
  });
});

describe("mergeGlobs and sortRules", () => {
  it("keeps what is there and adds only what is new", () => {
    expect(mergeGlobs(["a", "b"], ["b", "c"])).toEqual(["a", "b", "c"]);
  });
  it("sorts by repository then team", () => {
    const rows = sortRules([
      rule({ id: "3", repo_slug: "z", team_name: "A" }),
      rule({ id: "2", repo_slug: "a", team_name: "B" }),
      rule({ id: "1", repo_slug: "a", team_name: "A" }),
    ]);
    expect(rows.map((r) => r.id)).toEqual(["1", "2", "3"]);
  });
});

describe("unruledRows", () => {
  it("names a repository by its full name and keeps the slug the rule is saved under", () => {
    const rows = unruledRows(["org/site", "mystery"], [{ slug: "site", full_name: "org/site" }]);
    expect(rows).toEqual([
      { kind: "unruled", id: "unruled:site", slug: "site", label: "org/site" },
      { kind: "unruled", id: "unruled:mystery", slug: "mystery", label: "mystery" },
    ]);
  });
});

describe("seesStatus", () => {
  it("gives each level its own state", () => {
    expect(seesStatus("code")).toBe("success");
    expect(seesStatus("metadata")).toBe("partial");
    expect(seesStatus("none")).toBe("skipped");
  });
});

describe("repoLabel", () => {
  const repos = [{ slug: "demo-shop", full_name: "upload/demo-shop" }, { slug: "bare", full_name: null }];
  it("names a rule's repository the way the rule dialog lists it", () => {
    expect(repoLabel("demo-shop", repos)).toBe("upload/demo-shop");
  });
  it("falls back to the slug", () => {
    expect(repoLabel("bare", repos)).toBe("bare");
    expect(repoLabel("gone", repos)).toBe("gone");
  });
});
