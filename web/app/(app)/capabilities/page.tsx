"use client";

/**
 * /capabilities — the Guides, kept at their old route until navigation moves
 * them. They now live at the foot of Setup (`/onboarding?guides=open`); this
 * page renders the same content so a bookmark or a link still lands on it,
 * and says where it went.
 */

import Link from "next/link";
import { ArrowRightIcon } from "lucide-react";

import { useT } from "@/lib/i18n";
import { buttonVariants } from "@/components/ui/button";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { ScenarioCards } from "@/components/scenario-cards";

export default function CapabilitiesPage() {
  const t = useT();
  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        // The same name as its tab, palette entry and breadcrumb.
        title={t("capabilities.title")}
        description={t("onboarding.guides.subtitle")}
        tabs={<SectionTabs set="dashboard" />}
        actions={
          <Link href="/onboarding?guides=open" className={buttonVariants({ variant: "outline", size: "sm" })}>
            {t("onboarding.guides.inSetup")} <ArrowRightIcon aria-hidden />
          </Link>
        }
      />
      <div className="max-w-5xl">
        <ScenarioCards heading={false} />
      </div>
    </PageShell>
  );
}
