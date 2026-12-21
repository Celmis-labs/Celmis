import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

// A phone: the viewport is narrower than 768px.
vi.mock("@/lib/use-media-query", () => ({ useIsDesktop: () => false, useMediaQuery: () => false }));

import { SidePanel } from "@/components/ui/side-panel";

const h = createElement as (type: unknown, props: Record<string, unknown> | null, ...children: unknown[]) => ReactElement;
const panel = (placement: "overlay" | "inline") =>
  renderToStaticMarkup(h(SidePanel, { open: true, onClose: () => undefined, title: "Rule 3", placement }, "BODY"));

describe("SidePanel on a phone", () => {
  it("is a modal dialog, since the full-screen sheet hides the page under it", () => {
    const out = panel("overlay");
    expect(out).toContain('role="dialog"');
    expect(out).toContain('aria-modal="true"');
    expect(out).toContain("fixed inset-0");
  });

  it("stays non-modal when laid out in the page", () => {
    expect(panel("inline")).toContain('aria-modal="false"');
  });
});
