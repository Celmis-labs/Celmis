import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

// The viewport: narrower than 768px (a phone) unless a test says otherwise.
const viewport = vi.hoisted(() => ({ desktop: false }));
vi.mock("@/lib/use-media-query", () => ({
  useIsDesktop: () => viewport.desktop,
  useMediaQuery: () => viewport.desktop,
}));

import { SidePanel } from "@/components/ui/side-panel";

const h = createElement as (type: unknown, props: Record<string, unknown> | null, ...children: unknown[]) => ReactElement;
const panel = (placement: "overlay" | "inline") =>
  renderToStaticMarkup(h(SidePanel, { open: true, onClose: () => undefined, title: "Rule 3", placement }, "BODY"));

afterEach(() => {
  viewport.desktop = false;
});

describe("SidePanel on a phone", () => {
  it("is a modal dialog, since the full-screen sheet hides the page under it", () => {
    const out = panel("overlay");
    expect(out).toContain('role="dialog"');
    expect(out).toContain('aria-modal="true"');
    expect(out).toContain("fixed inset-0");
  });

  it("ends with the marker a Tab past the last stop lands on, to go round to the first", () => {
    expect(panel("overlay")).toMatch(/<span data-panel-end="" tabindex="0" class="sr-only"><\/span><\/aside>$/);
  });

  it("stays non-modal when laid out in the page", () => {
    const out = panel("inline");
    expect(out).toContain('aria-modal="false"');
    expect(out).not.toContain("data-panel-end");
  });
});

describe("SidePanel from 768px", () => {
  it("is non-modal, so the list beside it keeps working and Tab moves on out of it", () => {
    viewport.desktop = true;
    const out = panel("overlay");
    expect(out).toContain('aria-modal="false"');
    expect(out).not.toContain("data-panel-end");
  });
});
