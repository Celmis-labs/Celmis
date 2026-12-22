"use client";

/**
 * /claude/check — Check a 1C file.
 *
 * It used to be a tab of Sessions (and of Chats). It is neither a session nor
 * a chat, so it has its own view, reached from the Sessions header's overflow
 * menu. The check itself is the same component the Chats page still mounts.
 */

import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { OnecCheckTab } from "@/components/onec-check/onec-check-tab";
import { useT } from "@/lib/i18n";

export default function CheckOneCFilePage() {
  const t = useT();
  return (
    <PageShell width="standard">
      <PageHeader
        variant="current"
        backHref="/claude"
        backLabel={t("claude.pageTitle")}
        title={t("claude.menu.check1c")}
        description={t("onecCheck.description")}
        tabs={<SectionTabs set="agent" />}
      />
      <OnecCheckTab page />
    </PageShell>
  );
}
