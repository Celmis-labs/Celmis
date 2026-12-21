"use client";

import { PageHeader, PageShell } from "@/components/page-shell";
import { useUiVersion } from "@/components/ui-version";
import { FormSection, FormSections } from "@/components/ui/form-section";
import { useT } from "@/lib/i18n";
import { PushSetting } from "./_components/push-setting";

/**
 * Settings > Personal > Notifications to me. Receives the browser-push card
 * that was the first block of Account. Per-event choices and e-mail are not
 * part of this: the product has workspace channels, not personal ones.
 */
export default function NotificationsPage() {
  const t = useT();
  const { v2 } = useUiVersion();
  return (
    <PageShell>
      <PageHeader
        variant="current"
        title={t("settings.notifications.title")}
        description={t("settings.notifications.subtitle")}
        backHref={v2 ? undefined : "/settings"}
        backLabel={t("nav.account")}
      />
      <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] p-4 sm:p-6">
        <FormSections>
          <FormSection
            title={t("settings.notifications.sectionTitle")}
            help={t("settings.notifications.sectionHelp")}
          >
            <PushSetting />
          </FormSection>
        </FormSections>
      </div>
    </PageShell>
  );
}
