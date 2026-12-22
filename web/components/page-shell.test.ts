import { createElement, type ComponentType, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import type { UseQueryResult } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { MAX_SECONDARY_ACTIONS, PageHeader } from "@/components/page-shell";
import { QueryState } from "@/components/ui/query-state";

const html = (el: ReactElement) => renderToStaticMarkup(el);
const span = (text: string) => createElement("span", null, text);

describe("PageHeader, legacy look (the default)", () => {
  it("keeps the icon, the badge, the description and the actions", () => {
    const out = html(createElement(PageHeader, {
      title: "Repos", description: "All of them", icon: span("ICON"), badge: span("BADGE"), actions: span("ACT"),
    }));
    expect(out).toContain("ICON");
    expect(out).toContain("BADGE");
    expect(out).toContain("All of them");
    expect(out).toContain("ACT");
    expect(out).toContain("text-2xl font-semibold");
    expect(out).not.toContain('data-header="current"');
  });

  it("ignores the props of the new look", () => {
    const out = html(createElement(PageHeader, { title: "Repos", backHref: "/r", identifier: "ID-1", primary: span("NEW") }));
    expect(out).not.toContain("ID-1");
    expect(out).not.toContain("NEW");
  });
});

describe("PageHeader, current look", () => {
  const current = (props: Record<string, unknown>) =>
    html(createElement(PageHeader, { variant: "current", title: "billing", ...props } as never));

  it("has no icon and no badge", () => {
    const out = current({ icon: span("ICON"), badge: span("BADGE") });
    expect(out).not.toContain("ICON");
    expect(out).not.toContain("BADGE");
    expect(out).toContain('data-header="current"');
  });

  it("shows a back link and the identifier in the mono face", () => {
    const out = current({ backHref: "/repositories", backLabel: "Repositories", identifier: "acme/billing" });
    expect(out).toContain('href="/repositories"');
    expect(out).toContain("Repositories");
    expect(out).toMatch(/font-mono[^>]*>acme\/billing/);
  });

  it("makes the back link a 24px target at least", () => {
    const out = current({ backHref: "/repositories", backLabel: "Repositories" });
    expect(out).toMatch(/<a [^>]*class="[^"]*min-h-6[^"]*"[^>]*href="\/repositories"|<a [^>]*href="\/repositories"[^>]*class="[^"]*min-h-6/);
  });

  it("puts the status pill after the title", () => {
    const out = current({ status: span("STATUS") });
    expect(out.indexOf("billing")).toBeLessThan(out.indexOf("STATUS"));
  });

  it("hides the description below 768px (but not from a screen reader), allows two lines to 1279px, one from 1280px", () => {
    const out = current({ description: "One line" });
    expect(out).toMatch(/class="max-md:sr-only [^"]*md:line-clamp-2 xl:block xl:truncate[^"]*"[^>]*>One line/);
    expect(out).toContain('title="One line"');
  });

  it("shows at most two secondary actions, then the primary", () => {
    expect(MAX_SECONDARY_ACTIONS).toBe(2);
    const out = current({ secondary: [span("S1"), span("S2"), span("S3")], primary: span("PRIMARY") });
    expect(out).toContain("S1");
    expect(out).toContain("S2");
    expect(out).not.toContain("S3");
    expect(out.indexOf("S2")).toBeLessThan(out.indexOf("PRIMARY"));
  });

  it("gives the overflow button a name, and none without items", () => {
    expect(current({ overflow: [{ key: "a", label: "Rename" }] })).toContain('aria-label="More actions"');
    expect(current({ overflow: [] })).not.toContain("More actions");
  });

  it("shows a title skeleton while loading, with the title hidden", () => {
    const out = current({ loading: true, status: span("STATUS") });
    expect(out).toContain('aria-busy="true"');
    expect(out).toContain("Loading page");
    expect(out).toContain("animate-shimmer");
    expect(out).not.toContain(">billing<");
    expect(out).not.toContain("STATUS");
  });

  it("renders the tabs under the title block", () => {
    const out = current({ tabs: span("TABS") });
    expect(out.indexOf("billing")).toBeLessThan(out.indexOf("TABS"));
  });
});

describe("QueryState", () => {
  const failed = (error: unknown) =>
    ({ isError: true, error, isPending: false, data: undefined, refetch: () => {}, isFetching: false }) as unknown as UseQueryResult<string[]>;
  // A render prop named `children`, passed by spread: the lint rule is about JSX-style children.
  const render_prop = { children: () => span("DATA") };
  const render = (query: UseQueryResult<string[]>, props: Record<string, unknown> = {}) =>
    html(createElement(QueryState<string[]> as ComponentType<Record<string, unknown>>, { query, ...props, ...render_prop }));

  it("keeps the raw message in a Callout by default", () => {
    const out = render(failed(new Error("Internal Server Error")));
    expect(out).toContain("Failed to load: Internal Server Error");
    expect(out).not.toContain('data-state="error"');
    expect(out).toContain('role="alert"');
  });

  it("shows ErrorState instead when asked", () => {
    const out = render(failed(Object.assign(new Error("boom"), { status: 500 })), { humanErrors: true });
    expect(out).toContain('data-state="error"');
    expect(out).toContain("The server had a problem");
    expect(out).not.toContain("Failed to load");
  });
});
