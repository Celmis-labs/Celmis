import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { Meter } from "@/components/ui/progress";

const h = createElement as (type: unknown, props: Record<string, unknown> | null, ...children: unknown[]) => ReactElement;
const valueText = (props: Record<string, unknown>) =>
  renderToStaticMarkup(h(Meter, { label: "Monthly budget", unit: "USD", ...props })).match(/aria-valuetext="([^"]*)"/)?.[1];

describe("Meter value text", () => {
  it("reads the share of the limit under it, as before", () => {
    expect(valueText({ value: 20, limit: 50 })).toBe("20 of 50 USD");
    expect(valueText({ value: 45, limit: 50 })).toBe("45 of 50 USD. Nearing the limit");
    expect(valueText({ value: 50, limit: 50 })).toBe("50 of 50 USD. Limit reached");
  });

  it("says a value over the limit is over it, not a share of it", () => {
    expect(valueText({ value: 61.2, limit: 50 })).toBe("61.2 USD, over the 50 USD limit");
    expect(valueText({ value: 3200, limit: 3000, unit: undefined })).toBe("3,200, over the 3,000 limit");
  });

  it("takes the words from format when given", () => {
    expect(valueText({ value: 61.2, limit: 50, format: (v: number, m: number) => `$${v} spent, budget $${m}` }))
      .toBe("$61.2 spent, budget $50");
  });

  it("keeps the visible summary and status line", () => {
    const out = renderToStaticMarkup(h(Meter, { label: "Monthly budget", unit: "USD", value: 61.2, limit: 50 }));
    expect(out).toContain("61.2 of 50 USD");
    expect(out).toContain("Over the limit by 11.2");
  });
});
