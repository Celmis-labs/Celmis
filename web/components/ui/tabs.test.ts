import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { countPanel, tabControls, tabDomId, tabKeyTarget, tabStop } from "@/components/ui/tabs-keys";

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

describe("tabStop", () => {
  it("is the selected tab when there is one", () => {
    expect(tabStop(["url", "browse"], "browse")).toBe("browse");
  });

  it("is the first tab when the value matches none, and only that one", () => {
    expect(tabStop(["url", "browse"], "archive")).toBe("url");
    expect(tabStop(["url", "browse"], "")).toBe("url");
  });

  it("moves to the selected tab once one is selected, so the first gives the stop back", () => {
    // The bug this pins: the first tab was given tabIndex 0 by hand and kept
    // it after another was selected, so two tabs were in the Tab order.
    const tabs = ["url", "browse"];
    const before = tabStop(tabs, "none");
    const after = tabStop(tabs, "browse");
    expect(before).toBe("url");
    expect(after).toBe("browse");
    expect(tabs.filter((v) => v === after)).toHaveLength(1);
  });

  it("is the selected value while the tabs are not known yet (the server render)", () => {
    expect(tabStop([], "url")).toBe("url");
  });
});

describe("tabControls", () => {
  const one = countPanel(new Map(), "url", 1);

  it("points a tab at its panel when that panel is mounted", () => {
    expect(tabControls("r1", "url", one)).toBe(tabDomId("r1", "panel", "url"));
  });

  it("points nowhere when no panel for the tab is mounted", () => {
    expect(tabControls("r1", "url", new Map())).toBeUndefined();
    expect(tabControls("r1", "browse", one)).toBeUndefined();
  });

  it("points every tab at its own panel, not only the selected one", () => {
    // The panels of the tabs not shown are in the document, hidden: each tab
    // names its own (the finding was a row where only the first tab did).
    const both = countPanel(one, "browse", 1);
    expect(tabControls("r1", "url", both)).toBe(tabDomId("r1", "panel", "url"));
    expect(tabControls("r1", "browse", both)).toBe(tabDomId("r1", "panel", "browse"));
    expect(tabControls("r1", "url", both)).not.toBe(tabControls("r1", "browse", both));
  });

  it("counts panels, so one of two with the same value unmounting keeps the other", () => {
    const two = countPanel(one, "url", 1);
    const back = countPanel(two, "url", -1);
    expect(tabControls("r1", "url", back)).toBe(tabDomId("r1", "panel", "url"));
    expect(tabControls("r1", "url", countPanel(back, "url", -1))).toBeUndefined();
  });

  it("does not change the map it was given", () => {
    const before = new Map([["url", 1]]);
    countPanel(before, "url", 1);
    expect(before.get("url")).toBe(1);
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

  it("labels the panel by its tab, under the id the tab will point at", () => {
    const html = render("url");
    const tab = tagOf(html, "URL");
    const panel = tagOf(html, "one");
    expect(attr(panel, "role")).toBe("tabpanel");
    expect(attr(panel, "aria-labelledby")).toBe(attr(tab, "id"));
    expect(attr(tab, "id")).toBeTruthy();
    // `aria-controls` is set once the panel has mounted and said so (an
    // effect, which a server render does not run); the id it will carry:
    expect(tabControls("", "url", countPanel(new Map(), "url", 1)))
      .toBe(tabDomId("", "panel", "url"));
    expect(attr(panel, "id")?.endsWith(tabDomId("", "panel", "url"))).toBe(true);
  });

  it("points no tab at a panel when the page renders no panels at all", () => {
    // The claude and chats pages use the tab row as a switch and draw their
    // own content: an aria-controls there named an id that did not exist.
    const html = renderToStaticMarkup(
      h(Tabs, { value: "url" },
        h(TabsList, null,
          h(TabsTrigger, { value: "url" }, "URL"),
          h(TabsTrigger, { value: "browse" }, "Browse"),
        ),
      ),
    );
    expect(attr(tagOf(html, "URL"), "aria-controls")).toBeUndefined();
    expect(html).not.toContain("aria-controls");
  });

  it("does not point an unselected tab at a panel that is not rendered", () => {
    const html = render("url");
    expect(attr(tagOf(html, "Browse"), "aria-controls")).toBeUndefined();
    expect(html).not.toContain(">two<");
  });

  it("keeps every tab's panel in the document, hidden and empty unless it is shown", () => {
    const html = render("url");
    const panels = html.match(/<div [^>]*role="tabpanel"[^>]*>/g) ?? [];
    expect(panels).toHaveLength(2);
    const browse = panels.find((p) => attr(p, "id")?.endsWith(tabDomId("", "panel", "browse")));
    expect(browse).toBeDefined();
    expect(browse).toContain(" hidden");
    expect(attr(browse!, "aria-labelledby")).toBe(attr(tagOf(html, "Browse"), "id"));
    // Its content is drawn only when it is the one shown.
    expect(html).not.toContain(">two<");
    expect(render("browse")).toContain(">two<");
  });

  it("marks the list as a horizontal tablist", () => {
    const html = render("url");
    expect(html).toContain('role="tablist"');
    expect(html).toContain('aria-orientation="horizontal"');
  });
});
