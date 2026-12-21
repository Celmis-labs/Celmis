/**
 * The pages the palette offers: every tab of every section, for the person
 * who is looking — the same routes the sidebar and the tab rows lead to, and
 * no route they would hide.
 *
 * The pages themselves are not listed here. They are read from `SECTION_TABS`
 * (components/section-tabs.tsx), the one list of which route belongs to which
 * section, so a page added there is searchable the same day.
 *
 * WHAT IS REPEATED, AND WHY. A section's own name and its own gate (the
 * Administration section is for global admins, Usage & cost for whoever pays)
 * live in `NAV_SECTIONS` in components/app-shell.tsx, which is not exported;
 * `PALETTE_SECTIONS` below repeats those few fields per section.
 * `pages.test.ts` reads app-shell.tsx and fails when the two disagree, so the
 * copy cannot drift quietly. Exporting `NAV_SECTIONS` would remove the copy.
 *
 * The filter (`mayOpen`) repeats the rule `SectionTabs` and the sidebar apply
 * inline. Like theirs, it only decides what to draw: the API refuses what a
 * person may not read whatever is listed here.
 */

import { SECTION_TABS, type SectionKey, type TabDef } from "@/components/section-tabs";

/** What is known about the person and the installation. Each field is the
 *  value the tab row computes for the same purpose. */
export type PaletteAccess = {
  /** Global admin (`session.isAdmin`). */
  isAdmin: boolean;
  /** The env master account (`session.isSuperadmin`). */
  isSuperadmin: boolean;
  /** May read review analytics AND the feature is not reported off. */
  canAnalytics: boolean;
  /** Owner, admin or editor of the active workspace. */
  canEditor: boolean;
  /** Owner or admin of the active workspace. */
  canManage: boolean;
  /** True only when /api/capabilities explicitly reports the feature off. */
  featureOff: (feature: string) => boolean;
};

/** The flags a section or a tab can carry. */
export type Gate = Pick<
  TabDef,
  "adminOnly" | "superadminOnly" | "analyticsOnly" | "editorOnly" | "workspaceAdminOnly"
  | "requiresFeature"
>;

/** May this person be shown something behind `gate`? Every flag has to pass. */
export function mayOpen(gate: Gate, access: PaletteAccess): boolean {
  return (!gate.adminOnly || access.isAdmin)
    && (!gate.superadminOnly || access.isSuperadmin)
    && (!gate.analyticsOnly || access.canAnalytics)
    && (!gate.editorOnly || access.canEditor)
    && (!gate.workspaceAdminOnly || access.canManage)
    && (!gate.requiresFeature || !access.featureOff(gate.requiresFeature));
}

export type PaletteSection = Gate & { key: SectionKey; labelKey: string };

/** The sections in sidebar order, each with the name and the gate the sidebar
 *  gives it. Held to `NAV_SECTIONS` by pages.test.ts. */
export const PALETTE_SECTIONS: readonly PaletteSection[] = [
  { key: "dashboard", labelKey: "nav.dashboard" },
  { key: "sources", labelKey: "nav.repositories" },
  { key: "review", labelKey: "nav.codeReview" },
  { key: "qa", labelKey: "nav.qa" },
  { key: "agent", labelKey: "nav.agent" },
  { key: "monitoring", labelKey: "nav.monitoring" },
  { key: "usage", labelKey: "nav.usage", workspaceAdminOnly: true },
  { key: "team", labelKey: "nav.team" },
  { key: "codebase", labelKey: "nav.codebase", requiresFeature: "codebase" },
  { key: "settings", labelKey: "nav.settings" },
  { key: "admin", labelKey: "nav.adminSection", adminOnly: true },
];

/** Same widening as in section-tabs.tsx: a union of readonly tuples has no
 *  callable `.filter`. */
const TAB_SETS: Record<SectionKey, readonly TabDef[]> = SECTION_TABS;

export type PageEntry = {
  href: string;
  /** Message key of the page's own name (the tab's label). */
  labelKey: string;
  /** Message key of the section it sits in (the sidebar's label). */
  sectionLabelKey: string;
  /** The page the sidebar entry itself opens: the section's first tab this
   *  person may see. Shown before anything is typed. */
  landing: boolean;
};

/** Every page this person may open, in sidebar order, then tab order. A
 *  section they may not see contributes nothing, whatever its tabs say. */
export function pageEntries(
  access: PaletteAccess,
  sections: readonly PaletteSection[] = PALETTE_SECTIONS,
  tabs: Record<string, readonly TabDef[]> = TAB_SETS,
): PageEntry[] {
  const seen = new Set<string>();
  const out: PageEntry[] = [];
  for (const section of sections) {
    if (!mayOpen(section, access)) continue;
    let first = true;
    for (const tab of tabs[section.key] ?? []) {
      if (!mayOpen(tab, access) || seen.has(tab.href)) continue;
      seen.add(tab.href);
      out.push({
        href: tab.href, labelKey: tab.labelKey, sectionLabelKey: section.labelKey, landing: first,
      });
      first = false;
    }
  }
  return out;
}
