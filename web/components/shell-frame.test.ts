import { isValidElement, type ReactElement, type ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

// The sidebars and bars are client components with hooks; only their identity
// matters here, so they are replaced by named stand-ins before the frame loads.
vi.mock("@/components/app-shell", () => ({
  ClassicSidebar: function ClassicSidebar() { return null; },
  ClassicTopBar: function ClassicTopBar() { return null; },
}));
vi.mock("@/components/app-shell-v2", () => ({
  SidebarV2: function SidebarV2() { return null; },
  TopBarV2: function TopBarV2() { return null; },
}));
vi.mock("@/components/agent-widget", () => ({ AgentWidget: function AgentWidget() { return null; } }));
vi.mock("@/components/access-request", () => ({
  AccessDecisionNotifier: function AccessDecisionNotifier() { return null; },
}));
vi.mock("@/components/license-footer", () => ({ LicenseFooter: function LicenseFooter() { return null; } }));

import { ShellFrame } from "@/components/shell-frame";

type El = ReactElement<{ children?: ReactNode }>;
const PAGE = { page: true } as unknown as ReactNode;

function name(el: El): string {
  return typeof el.type === "string" ? el.type : ((el.type as { name?: string }).name ?? "?");
}

/** Every element in the tree with the path of types and child indexes to it. */
function walk(node: ReactNode, path: string[], out: Array<{ el: El | null; path: string[]; leaf?: ReactNode }>) {
  if (Array.isArray(node)) {
    node.forEach((c, i) => walk(c, [...path.slice(0, -1), `${path[path.length - 1]}[${i}]`], out));
    return;
  }
  if (!isValidElement(node)) {
    if (node === PAGE) out.push({ el: null, path, leaf: node });
    return;
  }
  const el = node as El;
  out.push({ el, path, leaf: undefined });
  const kids = el.props.children;
  if (kids !== undefined) walk(kids, [...path, `${name(el)}>`], out);
}

function tree(v2: boolean) {
  const frame = ShellFrame({ v2, chrome: {} as never, children: PAGE }) as El;
  const out: Array<{ el: El | null; path: string[]; leaf?: ReactNode }> = [];
  walk(frame, [name(frame) + ">"], out);
  return out;
}

const pageAt = (v2: boolean) => tree(v2).find((n) => n.leaf === PAGE)?.path.join("");
const names = (v2: boolean) => tree(v2).flatMap((n) => (n.el ? [name(n.el)] : []));

describe("the frame both navigations share", () => {
  it("puts the page at the same place, under the same components, in both modes", () => {
    expect(pageAt(false)).toBeDefined();
    expect(pageAt(false)).toBe(pageAt(true));
  });

  it("draws the agent widget, the notifier and the footer once, in both modes", () => {
    for (const v2 of [false, true]) {
      const all = names(v2);
      for (const shared of ["AgentWidget", "AccessDecisionNotifier", "LicenseFooter", "main"]) {
        expect(all.filter((n) => n === shared), `${shared}, v2=${v2}`).toHaveLength(1);
      }
    }
  });

  it("changes only the sidebar and the top bar between the modes", () => {
    const classic = names(false);
    const next = names(true);
    expect(classic.filter((n) => !next.includes(n)).sort()).toEqual(["ClassicSidebar", "ClassicTopBar"]);
    expect(next.filter((n) => !classic.includes(n)).sort()).toEqual(["SidebarV2", "TopBarV2"]);
  });
});
