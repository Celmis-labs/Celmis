import { describe, expect, it } from "vitest";

import { guardedDestination, type LinkClick } from "./leave-guard";

const here = new URL("https://celmis.test/settings/llm?tab=choices");
const click = (over: Partial<LinkClick> = {}): LinkClick => ({
  href: "/settings", target: null, download: false, button: 0, modified: false, ...over,
});

describe("guardedDestination", () => {
  it("asks before an in-app link leaves a page with unsaved changes", () => {
    expect(guardedDestination(click(), true, here)).toBe("/settings");
    expect(guardedDestination(click({ href: "/dashboard?x=1#top" }), true, here)).toBe("/dashboard?x=1#top");
  });
  it("lets every link through when nothing is unsaved", () => {
    expect(guardedDestination(click(), false, here)).toBeNull();
  });
  it("leaves new-tab clicks to the browser", () => {
    expect(guardedDestination(click({ modified: true }), true, here)).toBeNull();
    expect(guardedDestination(click({ button: 1 }), true, here)).toBeNull();
    expect(guardedDestination(click({ target: "_blank" }), true, here)).toBeNull();
    expect(guardedDestination(click({ download: true }), true, here)).toBeNull();
  });
  it("does not ask for links that stay on this page or go to another site", () => {
    expect(guardedDestination(click({ href: "?tab=prices" }), true, here)).toBeNull();
    expect(guardedDestination(click({ href: "#review-agents" }), true, here)).toBeNull();
    expect(guardedDestination(click({ href: "https://docs.example.com/x" }), true, here)).toBeNull();
  });
  it("still asks for a link whose target is _self", () => {
    expect(guardedDestination(click({ target: "_self" }), true, here)).toBe("/settings");
  });
});
