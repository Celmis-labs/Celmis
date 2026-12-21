"use client";

/**
 * What the factory pages say when there is nothing to show yet — pages, not
 * stubs (design §7.2a): the first thing a person on a trial sees.
 *
 *   FactoryGate   reads the status document and decides which of the states
 *                 below stands in for the page, or lets the page through with
 *                 the banner a lapsed licence or an exhausted trial needs
 *   NoLicence     what the factory does, the stages, what a trial covers, and
 *                 the installation id a trial key is issued for
 *   NoAccess      who can give access
 */

import Link from "next/link";
import {
  ArrowRightIcon, FactoryIcon, KeyRoundIcon, LockKeyholeIcon,
} from "lucide-react";
import { useSession } from "next-auth/react";

import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDate } from "@/lib/format";
import {
  STAGES, factoryMode, trialExhausted, useFactoryStatus, type FactoryStatusDoc,
} from "@/lib/factory";
import { useT } from "@/lib/i18n";

/** What a trial key covers, said on the page that offers one. The key itself
 *  carries the real limits (shown once it is in force); these are the numbers
 *  the product promises. */
const TRIAL_TASKS = 2;
const TRIAL_DAYS = 14;

export function FactoryGate({
  children,
}: {
  children: (status: FactoryStatusDoc) => React.ReactNode;
}) {
  const t = useT();
  const status = useFactoryStatus();

  if (status.isPending) {
    return (
      <PageShell width="wide">
        <Skeleton className="h-24" />
      </PageShell>
    );
  }
  if (status.isError || !status.data) {
    return (
      <Shell>
        <Callout tone="danger">{t("factory.statusFailed")}</Callout>
      </Shell>
    );
  }
  const s = status.data;
  const mode = factoryMode(s);
  if (mode === "no_licence") return <NoLicence status={s} />;
  if (mode === "no_access") return <NoAccess status={s} />;
  return <>{children(s)}</>;
}

/** The header every factory page shares: the product name and its tab row. */
export function Shell({
  children,
  actions,
}: {
  children: React.ReactNode;
  actions?: React.ReactNode;
}) {
  const t = useT();
  return (
    <PageShell width="wide">
      <PageHeader
        icon={<FactoryIcon className="h-6 w-6" />}
        // A product name: the same in every language.
        title={t("factory.title")}
        description={t("factory.subtitle")}
        actions={actions}
        tabs={<SectionTabs set="factory" />}
      />
      {children}
    </PageShell>
  );
}

/** The banner above a page whose licence is over or whose trial is used up. */
export function LicenceBanner({ status }: { status: FactoryStatusDoc }) {
  const t = useT();
  if (factoryMode(status) === "ended") {
    return (
      <Callout tone="warning">
        <span className="font-medium">{t("factory.ended.title")}</span>{" "}
        {t("factory.ended.body", { date: formatDate(status.expires_at) })}{" "}
        <PasteKeyLink />
      </Callout>
    );
  }
  if (trialExhausted(status)) {
    return (
      <Callout tone="warning">
        <span className="font-medium">{t("factory.exhausted.title")}</span>{" "}
        {t("factory.exhausted.body", {
          used: status.tasks_used,
          date: formatDate(status.expires_at),
        })}{" "}
        <PasteKeyLink />
      </Callout>
    );
  }
  return null;
}

/** "Paste a key": the licence card is a global-admin page, so everyone else
 *  is told whom to ask instead of being sent to a page that refuses them. */
export function PasteKeyLink({ asButton = false }: { asButton?: boolean }) {
  const t = useT();
  const { data: session } = useSession();
  if (!session?.isAdmin) {
    return asButton ? null : <span>{t("factory.askAdmin")}</span>;
  }
  return asButton ? (
    <Link href="/admin/health" className={buttonVariants()}>
      <KeyRoundIcon aria-hidden className="size-4" />
      {t("factory.pasteKey")}
    </Link>
  ) : (
    <Link href="/admin/health" className="font-medium underline underline-offset-2">
      {t("factory.pasteKey")}
    </Link>
  );
}

function NoLicence({ status }: { status: FactoryStatusDoc }) {
  const t = useT();
  return (
    <Shell>
      <Card>
        <CardContent className="space-y-8 py-8">
          <div className="mx-auto max-w-2xl space-y-3 text-center">
            <span className="mx-auto grid size-12 place-items-center rounded-xl border border-[var(--color-border)] bg-[var(--color-muted)] text-[var(--color-muted-foreground)]">
              <FactoryIcon aria-hidden className="size-6" />
            </span>
            <h2 className="text-lg font-semibold">{t("factory.none.title")}</h2>
            <p className="text-sm leading-relaxed text-[var(--color-muted-foreground)]">
              {t("factory.none.lead")}
            </p>
          </div>

          <ol className="mx-auto grid max-w-3xl gap-3 sm:grid-cols-3">
            {(["one", "two", "three"] as const).map((n, i) => (
              <li
                key={n}
                className="rounded-lg border border-[var(--color-border)] p-4 text-sm leading-relaxed"
              >
                <div className="mb-1 text-xs font-medium text-[var(--color-muted-foreground)]">
                  {i + 1}
                </div>
                {t(`factory.none.step.${n}`)}
              </li>
            ))}
          </ol>

          <div className="mx-auto max-w-3xl space-y-2">
            <h3 className="text-center text-xs font-medium uppercase tracking-wide text-[var(--color-muted-foreground)]">
              {t("factory.none.stagesTitle")}
            </h3>
            <ol
              aria-label={t("factory.none.stagesTitle")}
              className="flex flex-wrap items-center justify-center gap-2"
            >
              {STAGES.map((stage, i) => (
                <li key={stage} className="flex items-center gap-2">
                  <span className="rounded-full border border-[var(--color-border)] px-3 py-1 text-xs font-medium">
                    {t(`factory.stage.${stage}`)}
                  </span>
                  {i < STAGES.length - 1 && (
                    <ArrowRightIcon
                      aria-hidden
                      className="size-3.5 text-[var(--color-muted-foreground)]"
                    />
                  )}
                </li>
              ))}
            </ol>
          </div>

          <div className="mx-auto max-w-xl space-y-3 rounded-lg border border-[var(--color-border)] bg-[var(--color-muted)] p-4 text-center">
            <p className="text-sm font-medium">
              {t("factory.none.trial", { tasks: TRIAL_TASKS, days: TRIAL_DAYS })}
            </p>
            {status.installation_id && (
              <div className="space-y-1">
                <p className="text-xs text-[var(--color-muted-foreground)]">
                  {t("factory.none.installationId")}
                </p>
                <code className="block select-all break-all rounded-md bg-[var(--color-card)] px-2 py-1.5 font-mono text-xs">
                  {status.installation_id}
                </code>
              </div>
            )}
            <div className="flex flex-wrap justify-center gap-2 pt-1">
              <PasteKeyLink asButton />
            </div>
            <p className="text-xs text-[var(--color-muted-foreground)]">
              <NoKeyHint />
            </p>
          </div>
        </CardContent>
      </Card>
    </Shell>
  );
}

/** Under the box: an admin pastes the key; anyone else asks one. */
function NoKeyHint() {
  const t = useT();
  const { data: session } = useSession();
  return <>{session?.isAdmin ? t("factory.none.hintAdmin") : t("factory.askAdmin")}</>;
}

function NoAccess({ status }: { status: FactoryStatusDoc }) {
  const t = useT();
  return (
    <Shell>
      <Card>
        <CardContent>
          <EmptyState
            icon={LockKeyholeIcon}
            title={t("factory.noAccess.title")}
            description={t("factory.noAccess.body")}
          >
            {status.grantors.length > 0 ? (
              <div className="space-y-1.5 text-sm">
                <div className="text-xs font-medium text-[var(--color-muted-foreground)]">
                  {t("factory.noAccess.grantors")}
                </div>
                <ul className="space-y-0.5">
                  {status.grantors.map((g) => (
                    <li key={g.id}>
                      <span className="font-medium">{g.name}</span>
                      {g.email && (
                        <>
                          {" "}
                          <a
                            href={`mailto:${g.email}`}
                            className="text-[var(--color-muted-foreground)] underline underline-offset-2"
                          >
                            {g.email}
                          </a>
                        </>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            ) : (
              <p className="text-sm text-[var(--color-muted-foreground)]">
                {t("factory.noAccess.noGrantors")}
              </p>
            )}
          </EmptyState>
        </CardContent>
      </Card>
    </Shell>
  );
}
