import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { tabDomId, tabKeyTarget } from "@/components/ui/tabs-keys";

describe("tabKeyTarget", () => {
  it("moves to the neighbour with the arrows", () => {
    expect(tabKeyTarget("ArrowRight", 0, 3)).toBe(1);
    expect(tabKeyTarget("ArrowLeft", 2, 3)).toBe(1);
  });

  it("wraps at both ends", () => {
    expect(tabKeyTarget("ArrowRight", 2, 3)).toBe(0);
    expect(tabKeyTarget("ArrowLeft", 0, 3)).toBe(2);
  });

  it("jumps to the ends with Home and End", () => {
    expect(tabKeyTarget("Home", 2, 3)).toBe(0);
    expect(tabKeyTarget("End", 0, 3)).toBe(2);
  });

  it("stays put in a list of one", () => {
    expect(tabKeyTarget("ArrowRight", 0, 1)).toBe(0);
    expect(tabKeyTarget("ArrowLeft", 0, 1)).toBe(0);
  });

  it("enters from the matching end when focus is on no tab", () => {
    expect(tabKeyTarget("ArrowRight", -1, 3)).toBe(0);
    expect(tabKeyTarget("ArrowLeft", -1, 3)).toBe(2);
    expect(tabKeyTarget("ArrowRight", 7, 3)).toBe(0);
  });

  it("leaves every other key alone", () => {
    for (const key of ["ArrowDown", "ArrowUp", "Enter", " ", "Tab", "a", "Escape"]) {
      expect(tabKeyTarget(key, 1, 3), key).toBeNull();
    }
  });

  it("handles nothing in an empty list", () => {
    expect(tabKeyTarget("ArrowRight", 0, 0)).toBeNull();
    expect(tabKeyTarget("Home", -1, 0)).toBeNull();
  });
});

describe("tabDomId", () => {
  it("never puts a space in an id, and keeps different values apart", () => {
    const a = tabDomId("r1", "tab", "by url");
    const b = tabDomId("r1", "tab", "by_url");
    expect(a).not.toMatch(/\s/);
    expect(a).not.toBe(b);
    expect(tabDomId("r1", "panel", "url")).toBe("r1-panel-url");
  });
});

/** `createElement` with the children as arguments: its types want a required
 *  `children` prop to be in the props object as well. */
const h = createElement as (
  type: unknown, props: Record<string, unknown> | null, ...children: unknown[]
) => ReactElement;

const render = (value: string) =>
  renderToStaticMarkup(
    h(Tabs, { value },
      h(TabsList, null,
        h(TabsTrigger, { value: "url" }, "URL"),
        h(TabsTrigger, { value: "browse" }, "Browse"),
      ),
      h(TabsContent, { value: "url" }, "one"),
      h(TabsContent, { value: "browse" }, "two"),
    ),
  );

/** The opening tag of the element whose text is `text`. */
const tagOf = (html: string, text: string) => {
  const m = new RegExp(`<[a-z]+ [^>]*>(?=${text}<)`).exec(html);
  if (!m) throw new Error(`no element with text ${text} in ${html}`);
  return m[0];
};
const attr = (tag: string, name: string) => new RegExp(` ${name}="([^"]*)"`).exec(tag)?.[1];

describe("Tabs markup", () => {
  it("gives the selected tab the one stop in the Tab order", () => {
    const html = render("browse");
    expect(attr(tagOf(html, "URL"), "tabindex")).toBe("-1");
    expect(attr(tagOf(html, "Browse"), "tabindex")).toBe("0");
    expect(attr(tagOf(html, "URL"), "aria-selected")).toBe("false");
    expect(attr(tagOf(html, "Browse"), "aria-selected")).toBe("true");
  });

  it("ties the selected tab and its panel to each other", () => {
    const html = render("url");
    const tab = tagOf(html, "URL");
    const panel = tagOf(html, "one");
    expect(attr(panel, "role")).toBe("tabpanel");
    expect(attr(tab, "aria-controls")).toBe(attr(panel, "id"));
    expect(attr(panel, "aria-labelledby")).toBe(attr(tab, "id"));
    expect(attr(tab, "id")).toBeTruthy();
  });

  it("does not point an unselected tab at a panel that is not rendered", () => {
    const html = render("url");
    expect(attr(tagOf(html, "Browse"), "aria-controls")).toBeUndefined();
    expect(html).not.toContain(">two<");
  });

  it("marks the list as a horizontal tablist", () => {
    const html = render("url");
    expect(html).toContain('role="tablist"');
    expect(html).toContain('aria-orientation="horizontal"');
  });
});
