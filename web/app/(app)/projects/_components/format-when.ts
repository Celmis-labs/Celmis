import { useCallback } from "react";

import { useI18n } from "@/lib/i18n";

/** A date and time in the interface language, "—" when empty or unreadable. */
export function formatWhen(iso: string | null | undefined, locale: string): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  try {
    return d.toLocaleString(locale, { dateStyle: "short", timeStyle: "short" });
  } catch {
    return d.toLocaleString();
  }
}

export function useFormatWhen() {
  const { locale } = useI18n();
  return useCallback((iso: string | null | undefined) => formatWhen(iso, locale), [locale]);
}
