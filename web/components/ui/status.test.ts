import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { RunStatePill } from "@/components/ui/run-state";
import {
  RUN_STATUSES, RUN_STATUS_LABEL_KEY, StatusIcon, StatusPill, toRunStatus, type RunStatus,
} from "@/components/ui/status";
import en from "@/lib/i18n/messages/en.json";

const words = en as Record<string, string>;

/** The states the product needs next, and the word each one shows. */
const NEEDED: Array<[RunStatus, string]> = [
  ["queued", "Queued"],
  ["running", "Running"],
  ["waiting", "Waiting for you"],
  ["success", "Passed"],
  ["partial", "Partial"],
  ["failed", "Failed"],
  ["stale", "Stale"],
];

describe("toRunStatus", () => {
  it("keeps every word it folded before", () => {
    expect(toRunStatus("queued")).toBe("queued");
    expect(toRunStatus("pending")).toBe("queued");
    expect(toRunStatus("deferred")).toBe("deferred");
    expect(toRunStatus("running")).toBe("running");
    expect(toRunStatus("complete")).toBe("success");
    expect(toRunStatus("completed")).toBe("success");
    expect(toRunStatus("success")).toBe("success");
    expect(toRunStatus("partial")).toBe("partial");
    expect(toRunStatus("skipped")).toBe("skipped");
  });

  it("knows the new words", () => {
    expect(toRunStatus("waiting")).toBe("waiting");
    expect(toRunStatus("passed")).toBe("success");
    expect(toRunStatus("stale")).toBe("stale");
  });

  it("still reads an unknown word as a failure", () => {
    expect(toRunStatus("failed")).toBe("failed");
    expect(toRunStatus("exploded")).toBe("failed");
    expect(toRunStatus("")).toBe("failed");
    expect(toRunStatus(null)).toBe("failed");
    expect(toRunStatus(undefined)).toBe("failed");
  });
});

describe("run states", () => {
  it("lists every state once", () => {
    expect([...RUN_STATUSES].sort()).toEqual(Object.keys(RUN_STATUS_LABEL_KEY).sort());
    expect(new Set(RUN_STATUSES).size).toBe(RUN_STATUSES.length);
  });

  it("puts what needs a person first", () => {
    expect(RUN_STATUSES[0]).toBe("waiting");
  });

  it("has an English word for every state", () => {
    for (const state of RUN_STATUSES) {
      const key = RUN_STATUS_LABEL_KEY[state];
      expect(words[key], key).toBeTruthy();
    }
  });

  it("gives every state an icon of its own", () => {
    const drawings = RUN_STATUSES.map((status) =>
      // The paths only: class names differ for the spinner and say nothing
      // about the shape.
      renderToStaticMarkup(h(StatusIcon, { status })).replace(/ class="[^"]*"/g, ""));
    for (const svg of drawings) expect(svg).toMatch(/^<svg/);
    expect(new Set(drawings).size).toBe(RUN_STATUSES.length);
  });
});

describe("RunStatePill", () => {
  it.each(NEEDED)("shows %s with an icon and the word %s", (state, word) => {
    const html = renderToStaticMarkup(h(RunStatePill, { state }));
    expect(html).toContain("<svg");
    expect(html).toContain('aria-hidden="true"');
    expect(html).toContain(`${word}</span>`);
  });

  it("takes its colour from the status and attention tokens only", () => {
    for (const state of RUN_STATUSES) {
      const html = renderToStaticMarkup(h(RunStatePill, { state }));
      const vars = [...html.matchAll(/var\((--[\w-]+)\)/g)].map((m) => m[1]);
      expect(vars.length, state).toBeGreaterThanOrEqual(2);
      for (const v of vars) expect(v, state).toMatch(/^--color-(status-\w+|attention)(-soft)?$/);
    }
  });

  it("uses the attention hue for waiting, the one that means a person is needed", () => {
    const html = renderToStaticMarkup(h(RunStatePill, { state: "waiting" }));
    expect(html).toContain("var(--color-attention)");
    expect(html).toContain("var(--color-attention-soft)");
  });
});

describe("StatusPill, as it was", () => {
  it("still draws the dot and the caller's label when no icon is asked for", () => {
    const html = renderToStaticMarkup(h(StatusPill, { status: "running", label: "In progress" }));
    expect(html).not.toContain("<svg");
    expect(html).toContain("animate-pulse-dot");
    expect(html).toContain("In progress</span>");
  });

  it("draws the icon instead of the dot when asked", () => {
    const html = renderToStaticMarkup(
      h(StatusPill, { status: "failed", label: "Broken", icon: true }));
    expect(html).toContain("<svg");
    expect(html).not.toContain("rounded-full bg-current");
    expect(html).toContain("Broken</span>");
  });
});
