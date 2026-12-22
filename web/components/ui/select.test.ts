import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { Select } from "@/components/ui/select";

const h = createElement as (type: unknown, props: Record<string, unknown> | null, ...children: unknown[]) => ReactElement;
const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** The trigger's accessible name as aria-labelledby builds it: the text of
 *  each referenced element, in order, joined by spaces. */
function labelledName(markup: string, trigger: RegExp = /<button[^>]*>/): string | null {
  const button = markup.match(trigger)?.[0] ?? "";
  const ids = button.match(/aria-labelledby="([^"]+)"/)?.[1];
  if (!ids) return null;
  return ids
    .split(" ")
    .map((id) => markup.match(new RegExp(`id="${esc(id)}"[^>]*>([^<]*)<`))?.[1] ?? `<missing ${id}>`)
    .join(" ");
}

const options = [
  { value: "auth.login", label: "auth.login" },
  { value: "auth.logout", label: "auth.logout" },
];
const select = (props: Record<string, unknown>) =>
  renderToStaticMarkup(h(Select, { value: "auth.login", onChange: () => undefined, options, ...props }));

describe("Select trigger name", () => {
  it("is the value alone when nothing names it, as before", () => {
    const out = select({});
    expect(out).not.toContain("aria-labelledby");
    expect(out).toContain(">auth.login<");
  });

  it("reads the aria-label and then the current value", () => {
    expect(labelledName(select({ "aria-label": "Event" }))).toBe("Event auth.login");
  });

  it("reads a visible label by id and then the current value", () => {
    const out = select({ "aria-labelledby": "ext-label" });
    expect(out).toMatch(/aria-labelledby="ext-label [^"]+"/);
    expect(out).not.toContain(" hidden");
  });

  it("reads the placeholder after the name when no option is chosen", () => {
    expect(labelledName(select({ value: "", placeholder: "Pick one", "aria-label": "Event" }))).toBe("Event Pick one");
  });
});
