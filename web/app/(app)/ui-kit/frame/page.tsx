"use client";

import { PageHeader, PageShell } from "@/components/page-shell";
import { useT } from "@/lib/i18n";

/**
 * Every shared component of this group in each of its states, on fixed
 * sample data, for the screenshot tests (`e2e/visual/routes.ts`). Not linked
 * from the navigation. Sample data only: this page makes no request.
 */
export default function UiKitFramePage() {
  const t = useT();
  return (
    <PageShell width="wide">
      <PageHeader title={t("uiKit.frame.title")} description={t("uiKit.frame.description")} />
      <p className="text-sm text-muted-foreground">{t("uiKit.note")}</p>
    </PageShell>
  );
}
