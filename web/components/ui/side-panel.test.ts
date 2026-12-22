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

describe("SidePanel title", () => {
  const titled = (title: unknown) =>
    renderToStaticMarkup(h(SidePanel, { open: true, onClose: () => undefined, title, placement: "inline" }, "BODY"));
  const long = "Block merges that add a new dependency without a licence the legal team has approved for distribution";

  it("wraps a text title to two lines and carries the whole text on hover", () => {
    const h2 = titled(long).match(/<h2[^>]*>/)![0];
    expect(h2).toContain(`title="${long}"`);
    expect(h2).toContain("line-clamp-2");
    expect(h2).toContain("break-words");
    expect(h2).not.toMatch(/\btruncate\b/);
  });

  it("leaves a title marked data-panel-title to wrap as it decides, with its own hover text", () => {
    const out = titled(h("span", { title: long, "data-panel-title": "", className: "block whitespace-normal" }, long));
    const h2 = out.match(/<h2[^>]*>/)![0];
    expect(h2).not.toContain("title=");
    // The clamp is lifted for exactly that marker, so the page's own title wraps freely.
    expect(h2).toContain("has-[[data-panel-title]]:line-clamp-none");
    expect(h2).not.toMatch(/\btruncate\b/);
    expect(out).toContain(`<span title="${long}" data-panel-title=""`);
  });

  it("clamps any other element title to two lines and reads its text for the hover", () => {
    const path = "services/billing/src/main/java/com/example/billing/invoices/InvoiceRenderer.java";
    const h2 = titled(h("span", { className: "font-mono" }, path)).match(/<h2[^>]*>/)![0];
    expect(h2).toContain("line-clamp-2");
    expect(h2).toContain("break-words");
    expect(h2).toContain(`title="${path}"`);
  });

  it("joins the text of nested children for the hover and skips an element that has its own", () => {
    const nested = titled(h("span", null, "Alert ", h("b", null, "disk full"), " on ", 3, " hosts")).match(/<h2[^>]*>/)![0];
    expect(nested).toContain('title="Alert disk full on 3 hosts"');
    const own = titled(h("span", { title: "Disk full" }, "Disk full on db-1")).match(/<h2[^>]*>/)![0];
    expect(own).not.toContain("title=");
    expect(own).toContain("line-clamp-2");
  });
});
