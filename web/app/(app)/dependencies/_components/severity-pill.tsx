// Page-local: no shared component for this yet.
"use client";

import { SeverityBadge } from "@/components/ui/status";
import { useT } from "@/lib/i18n";
import { sevToPill, type SevWord } from "./model";

/** Severity as a pill with a word and a shape, never a red numeral. A row
 *  with no severity shows a dash that screen readers read as "none". */
export function SeverityPill({ sev }: { sev: SevWord }) {
  const t = useT();
  const pill = sevToPill(sev);
  if (!pill) {
    return (
      <span className="text-[var(--color-muted-foreground)]">
        <span aria-hidden>—</span>
        <span className="sr-only">{t("deps.sev.none")}</span>
      </span>
    );
  }
  return <SeverityBadge severity={pill} label={t(`deps.sev.${sev}`)} />;
}
