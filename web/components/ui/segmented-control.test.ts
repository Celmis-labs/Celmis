import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { SegmentedControl, segmentedPanelProps } from "@/components/ui/segmented-control";

const h = createElement as (
  type: unknown, props: Record<string, unknown> | null, ...children: unknown[]
) => ReactElement;

const segments = [
  { value: "url", label: "URL" },
  { value: "browse", label: "Browse" },
  { value: "archive", label: "Archive" },
];

/** The opening tag of the element whose text is `text`. */
const tagOf = (html: string, text: string) => {
  const m = new RegExp(`<[a-z]+ [^>]*>(?=${text}<)`).exec(html);
  if (!m) throw new Error(`no element with text ${text} in ${html}`);
  return m[0];
};
const attr = (tag: string, name: string) => new RegExp(` ${name}="([^"]*)"`).exec(tag)?.[1];

const render = (value: string, panelId?: string) => renderToStaticMarkup(
  h("div", null,
    h(SegmentedControl, {
      value, onValueChange: () => {}, segments, label: "Add", semantics: "tabs", panelId,
    }),
    panelId ? h("div", segmentedPanelProps(panelId, value), "panel") : null,
  ),
);

describe("SegmentedControl as tabs with a panel", () => {
  it("points every tab at the panel, not only the first or the chosen one", () => {
    const html = render("browse", "p1");
    for (const label of ["URL", "Browse", "Archive"]) {
      expect(attr(tagOf(html, label), "aria-controls"), label).toBe("p1");
    }
  });

  it("labels the panel by the tab now chosen", () => {
    for (const [value, label] of [["url", "URL"], ["archive", "Archive"]]) {
      const html = render(value, "p1");
      const panel = tagOf(html, "panel");
      expect(attr(panel, "role")).toBe("tabpanel");
      expect(attr(panel, "id")).toBe("p1");
      expect(attr(panel, "aria-labelledby")).toBe(attr(tagOf(html, label), "id"));
    }
  });

  it("gives each tab its own id", () => {
    const html = render("url", "p1");
    const ids = ["URL", "Browse", "Archive"].map((l) => attr(tagOf(html, l), "id"));
    expect(new Set(ids).size).toBe(3);
  });

  it("names no panel when the page draws none", () => {
    const html = render("url");
    expect(html).not.toContain("aria-controls");
  });
});
