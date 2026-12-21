"use client";

/**
 * The sections of the open scope: a list beside the form from 1280px up, a
 * select above it below that (and on a phone). Each section shows how many
 * values the scope sets there, in a neutral pill, and a dot when it holds
 * unsaved changes.
 *
 * The entries are buttons, not links: the page's SaveBar asks before any link
 * that changes the URL is followed, and moving between sections of one scope
 * loses nothing (the draft is kept), so it must not ask.
 */

import { useT } from "@/lib/i18n";
import type { SectionId } from "@/lib/review-settings-routes";
import { cn } from "@/lib/utils";
import { Select } from "@/components/ui/select";
import { SECTION_ICON } from "@/components/review-settings/section-icons";

export function SectionNav({
  sections, section, counts, changed, onSelect, repo,
}: {
  sections: readonly SectionId[];
  section: SectionId;
  /** Values the open scope sets, per section. */
  counts: Map<SectionId, number>;
  /** Unsaved changes, per section. */
  changed: Map<SectionId, number>;
  onSelect: (s: SectionId) => void;
  repo: boolean;
}) {
  const t = useT();
  const countLabel = (n: number) => (repo
    ? t("reviewSettings.nav.overriddenCount", { count: n })
    : t("reviewSettings.nav.setCount", { count: n }));
  return (
    <>
      <div className="xl:hidden">
        <label htmlFor="review-settings-section" className="sr-only">
          {t("reviewSettings.layout.sectionLabel")}
        </label>
        <Select
          id="review-settings-section"
          className="w-full"
          value={section}
          onChange={(v) => onSelect(v as SectionId)}
          options={sections.map((s) => {
            const n = counts.get(s) ?? 0;
            return {
              value: s,
              label: t(`reviewSettings.nav.name.${s}`),
              hint: n > 0 ? String(n) : undefined,
            };
          })}
        />
      </div>
      <nav aria-label={t("reviewSettings.layout.sectionLabel")} className="hidden xl:block">
        <ul className="space-y-0.5">
          {sections.map((s) => {
            const Icon = SECTION_ICON[s];
            const current = s === section;
            const n = counts.get(s) ?? 0;
            const dirty = changed.get(s) ?? 0;
            return (
              <li key={s}>
                <button
                  type="button"
                  data-section={s}
                  aria-current={current ? "page" : undefined}
                  onClick={() => onSelect(s)}
                  className={cn(
                    "flex min-h-9 w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]",
                    current
                      ? "bg-[var(--color-selected)] font-medium text-[var(--color-selected-foreground)]"
                      : "text-[var(--color-muted-foreground)] hover:bg-[var(--color-accent)] hover:text-[var(--color-foreground)]",
                  )}
                >
                  <Icon className="size-4 shrink-0" aria-hidden />
                  <span className="min-w-0 flex-1 truncate">{t(`reviewSettings.nav.name.${s}`)}</span>
                  {dirty > 0 && (
                    <span className="size-1.5 shrink-0 rounded-full bg-[var(--color-primary)]">
                      <span className="sr-only">{t("reviewSettings.save.unsavedShort")}</span>
                    </span>
                  )}
                  {n > 0 && (
                    <span className="min-w-5 shrink-0 rounded-full border border-[var(--color-border)] px-1.5 text-center text-2xs font-medium tabular-nums text-[var(--color-muted-foreground)]">
                      <span aria-hidden>{n}</span>
                      <span className="sr-only">{countLabel(n)}</span>
                    </span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      </nav>
    </>
  );
}
