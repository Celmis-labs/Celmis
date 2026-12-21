"use client";

/**
 * The Guides: what the product can do and where each thing is, one card per
 * capability — a title, two sentences, one link. They sit at the foot of Setup
 * (`/onboarding`, folded away) and fill the standing `/capabilities` page.
 *
 * Groups follow the seven destinations (Code, Ask, Review, Factory,
 * Operations, Settings). `GUIDE_GROUPS` is the one list of cards, shared by
 * Setup and /capabilities. Copy is `onboarding.guide.{card}.title / .text /
 * .cta`. (The assistant's own "what I can do" message is
 * `automation.capabilities.*`, written from its verb catalogue, not from here.)
 */

import Link from "next/link";
import { useState } from "react";
import { ArrowRightIcon } from "lucide-react";

import { useT } from "@/lib/i18n";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { SegmentedControl } from "@/components/ui/segmented-control";

/** "start" is the set someone needs to get a first result; "more" is what only
 *  matters once the basics run — policies, access rules, budgets, ops. */
export type GuideLevel = "start" | "more";
export type GuideCardDef = {
  key: string;
  href: string;
  level: GuideLevel;
  /** Only an owner or admin of the workspace can do what the card describes:
   *  hidden from everybody else rather than leading to a refusal. */
  manage?: boolean;
};
export type GuideGroupDef = {
  key: "code" | "ask" | "review" | "factory" | "operations" | "settings";
  cards: GuideCardDef[];
};

export const GUIDE_GROUPS: GuideGroupDef[] = [
  {
    key: "code",
    cards: [
      { key: "search", href: "/search", level: "start" },
      { key: "deps", href: "/dependencies", level: "start" },
      { key: "intel", href: "/admin/intel", level: "more" },
    ],
  },
  {
    key: "ask",
    cards: [
      { key: "projects", href: "/projects", level: "start" },
      { key: "chats", href: "/chats", level: "start" },
    ],
  },
  {
    key: "review",
    cards: [
      { key: "auto", href: "/review-settings", level: "start" },
      { key: "manual", href: "/reviews", level: "start" },
      { key: "policies", href: "/admin/review-rules", level: "more", manage: true },
      { key: "agents", href: "/review-settings", level: "more", manage: true },
      { key: "compliance", href: "/admin/compliance", level: "more", manage: true },
    ],
  },
  {
    key: "factory",
    cards: [{ key: "claude", href: "/claude", level: "start" }],
  },
  {
    key: "operations",
    cards: [
      { key: "alerts", href: "/alerts", level: "more" },
      { key: "jobs", href: "/admin/jobs", level: "more" },
      { key: "budget", href: "/admin/usage", level: "more", manage: true },
    ],
  },
  {
    key: "settings",
    cards: [
      { key: "invites", href: "/admin/workspaces", level: "start", manage: true },
      { key: "engine", href: "/settings/llm", level: "more", manage: true },
      { key: "access", href: "/admin/access", level: "more", manage: true },
      { key: "notifications", href: "/admin/notifications", level: "more" },
      { key: "usage", href: "/settings", level: "start" },
    ],
  },
];

/** The cards a person is shown: the level filter, and nothing they cannot
 *  open. `canManage` undefined (still loading) shows everything, so a card
 *  does not flash away. */
export function visibleGuideGroups(
  groups: GuideGroupDef[],
  level: GuideLevel | "all",
  canManage: boolean | undefined,
): GuideGroupDef[] {
  return groups
    .map((g) => ({
      ...g,
      cards: g.cards.filter(
        (c) => (level === "all" || c.level === "start") && (!c.manage || canManage !== false),
      ),
    }))
    .filter((g) => g.cards.length > 0);
}

/** A title, two sentences and one link: the link is the action. */
function GuideCard({ card }: { card: GuideCardDef }) {
  const t = useT();
  return (
    <article className="flex min-w-0 flex-col gap-2 rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] p-4 shadow-[var(--shadow-xs)]">
      <h4 className="text-sm font-semibold leading-5">{t(`onboarding.guide.${card.key}.title`)}</h4>
      <p className="flex-1 text-sm leading-relaxed text-[var(--color-muted-foreground)]">
        {t(`onboarding.guide.${card.key}.text`)}
      </p>
      <Link
        href={card.href}
        className="-mx-1 inline-flex min-h-11 items-center gap-1 self-start rounded-md px-1 text-sm font-medium text-[var(--color-primary)] underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] sm:min-h-8"
      >
        {t(`onboarding.guide.${card.key}.cta`)}
        <ArrowRightIcon aria-hidden className="size-3.5" />
      </Link>
    </article>
  );
}

export function ScenarioCards({ heading = true }: { heading?: boolean }) {
  const t = useT();
  const canManage = useCanManageWorkspace();
  // Nineteen cards at once is a wall. Someone setting the product up for the
  // first time needs a handful and is slowed down by the rest.
  const [level, setLevel] = useState<"start" | "all">("start");
  const groups = visibleGuideGroups(GUIDE_GROUPS, level, canManage);
  return (
    <div className="space-y-6">
      {heading && (
        <div>
          <h2 className="text-lg font-semibold tracking-tight">{t("onboarding.guides.title")}</h2>
          <p className="text-sm text-[var(--color-muted-foreground)]">{t("onboarding.guides.subtitle")}</p>
        </div>
      )}
      <SegmentedControl
        tone="neutral"
        value={level}
        onValueChange={setLevel}
        label={t("onboarding.guides.filter")}
        segments={[
          { value: "start", label: t("onboarding.guides.start") },
          { value: "all", label: t("onboarding.guides.everything") },
        ]}
      />
      {groups.map((g) => (
        <section key={g.key} aria-labelledby={`guide-group-${g.key}`} className="space-y-3">
          <h3
            id={`guide-group-${g.key}`}
            className="font-mono text-2xs font-medium uppercase tracking-wider text-[var(--color-muted-foreground)]"
          >
            {t(`onboarding.guides.group.${g.key}`)}
          </h3>
          <div className="grid gap-3 sm:grid-cols-2">
            {g.cards.map((c) => <GuideCard key={c.key} card={c} />)}
          </div>
        </section>
      ))}
    </div>
  );
}
