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
 *   BuyModule     the same place once the installation has used its trial:
 *                 the module is offered instead of a second trial
 *   NoAccess      who can give access
 *   NotEnabled    the operator has not turned the factory on (nothing under
 *                 /api/factory is served, so its status answers 404)
 *   TrialStrip    a trial in force: tasks and repositories used, and its end
 *   NotFound      a task or a run that is not there (or not in this workspace)
 */

import Link from "next/link";
import {
  ArrowLeftIcon, ArrowRightIcon, FactoryIcon, KeyRoundIcon, LockKeyholeIcon, PowerOffIcon,
  SearchXIcon,
} from "lucide-react";
import { useSession } from "next-auth/react";

import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api";
import { formatDate } from "@/lib/format";
import {
  FACTORY_PRICING_URL, STAGES, factoryMode, trialExhausted, useFactoryStatus,
  type FactoryStatusDoc,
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
  // Off on this server (CELMIS_FACTORY_ENABLED): no route of it is mounted.
  if (status.error instanceof ApiError && status.error.status === 404) {
    return <NotEnabled />;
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
  if (mode === "buy_module") return <BuyModule />;
  if (mode === "no_access") return <NoAccess status={s} />;
  return <>{children(s)}</>;
}

/** The header every factory page shares: the product name and its tab row. */
export function Shell({
  children,
  actions,
  badge,
}: {
  children: React.ReactNode;
  actions?: React.ReactNode;
  /** Beside the title (the workspace's autonomy level). */
  badge?: React.ReactNode;
}) {
  const t = useT();
  return (
    <PageShell width="wide">
      <PageHeader
        icon={<FactoryIcon className="h-6 w-6" />}
        // A product name: the same in every language.
        title={t("factory.title")}
        description={t("factory.subtitle")}
        badge={badge}
        actions={actions}
        tabs={<SectionTabs set="agent" />}
      />
      {children}
    </PageShell>
  );
}

/** The banner above a page whose licence is over or whose trial is used up. */
export function LicenceBanner({ status }: { status: FactoryStatusDoc }) {
  const t = useT();
  if (factoryMode(status) === "ended" && status.suspended) {
    return (
      <Callout tone="warning">
        <span className="font-medium">{t("factory.suspended.title")}</span>{" "}
        {t("factory.suspended.body")}
      </Callout>
    );
  }
  if (factoryMode(status) === "ended") {
    return (
      <Callout tone="warning">
        <span className="font-medium">{t("factory.ended.title")}</span>{" "}
        {t("factory.ended.body", { date: formatDate(status.expires_at) })}{" "}
        {status.trial_used && <><BuyLink />{" · "}</>}
        <PasteKeyLink />
      </Callout>
    );
  }
  if (status.switched_off) {
    return (
      <Callout tone="warning">
        <span className="font-medium">{t("factory.switchedOff.title")}</span>{" "}
        {t("factory.switchedOff.body", {
          name: status.switched_off.by?.name ?? t("factory.switchedOff.someone"),
          date: formatDate(status.switched_off.at),
        })}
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

/** A trial in force, before it is used up: what is used of it and when it
 *  ends, in one line above the list. Once used up or ended, LicenceBanner
 *  says so instead. */
export function TrialStrip({ status }: { status: FactoryStatusDoc }) {
  const t = useT();
  if (!status.licensed || !status.trial || trialExhausted(status)) return null;
  const tasks = status.limits?.tasks;
  const repos = status.limits?.repos;
  const parts: string[] = [];
  if (typeof tasks === "number") {
    parts.push(t("factory.trial.tasks", { used: status.tasks_used, limit: tasks }));
  }
  if (typeof repos === "number") {
    parts.push(t("factory.trial.repos", { used: status.repos_used ?? 0, limit: repos }));
  }
  if (status.expires_at) parts.push(t("factory.trial.ends", { date: formatDate(status.expires_at) }));
  // Every item carries its dot in its own left padding, and the list is
  // pulled left by that padding inside a box that clips. The first item of
  // each row, the first one included, has its dot in the clipped strip, so a
  // wrapped line never starts with "·" and never ends with one either.
  const items = [
    <span key="label" className="font-medium text-[var(--color-foreground)]">{t("factory.trial.label")}</span>,
    ...parts,
  ];
  return (
    <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-muted)] px-3 py-2 text-xs text-[var(--color-muted-foreground)]">
      <div className="overflow-hidden">
        <ul className="-ml-4 flex flex-wrap items-center gap-y-1">
          {items.map((item, i) => (
            <li key={i} className="relative pl-4">
              <span aria-hidden className="absolute left-0 w-4 text-center">·</span>
              {item}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

/** A task or a run that does not exist in the active workspace: the same page
 *  for both. Retrying cannot help a 404, so the way out is the list. */
export function NotFound({ title, body }: { title: string; body: string }) {
  const t = useT();
  return (
    <PageShell width="wide">
      <PageHeader title={title} tabs={<SectionTabs set="agent" />} />
      <Card>
        <CardContent>
          <EmptyState
            icon={SearchXIcon}
            title={title}
            description={body}
            action={
              <Link href="/factory" className={buttonVariants({ variant: "outline" })}>
                <ArrowLeftIcon aria-hidden className="size-4" />
                {t("factory.backToList")}
              </Link>
            }
          />
        </CardContent>
      </Card>
    </PageShell>
  );
}

/** "Paste a key": the licence card is a global-admin page, so everyone else
 *  is told whom to ask instead of being sent to a page that refuses them. */
export function PasteKeyLink({ asButton = false }: { asButton?: boolean }) {
  const t = useT();
  const { data: session } = useSession();
  if (!session?.isAdmin) {
    return asButton ? null : <span>{t("factory.askAdmin", { path: licencePath(t) })}</span>;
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

/** "Buy the module": the Software Factory on the Celmis site's pricing page. */
function BuyLink({ asButton = false }: { asButton?: boolean }) {
  const t = useT();
  return (
    <a
      href={FACTORY_PRICING_URL}
      target="_blank"
      rel="noopener noreferrer"
      className={asButton ? buttonVariants() : "font-medium underline underline-offset-2"}
    >
      {t("factory.licence.buy")}
    </a>
  );
}

/** Where the key goes, in the words of the navigation: Administration ›
 *  System status › Edition. */
function licencePath(t: ReturnType<typeof useT>): string {
  return [t("nav.adminSection"), t("nav.health"), t("edition.title")].join(" › ");
}

function NoLicence({ status }: { status: FactoryStatusDoc }) {
  const t = useT();
  return (
    <Shell>
      <Card>
        {/* sm:py-8 as well: CardContent's own sm:pt-0 would otherwise win
            from 640px up and put the icon tile on the card's top edge. */}
        <CardContent className="space-y-8 py-8 sm:py-8">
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
              <NoKeyHint status={status} />
            </p>
          </div>
        </CardContent>
      </Card>
    </Shell>
  );
}

/** Under the box: an admin is told where the key goes; anyone else whom to
 *  ask and where that person pastes it. The status document names the
 *  workspace's owners for a member without access (`grantors`); it names no
 *  installation administrators, so none are listed. */
function NoKeyHint({ status }: { status: FactoryStatusDoc }) {
  const t = useT();
  const { data: session } = useSession();
  if (session?.isAdmin) return <>{t("factory.none.hintAdmin", { path: licencePath(t) })}</>;
  return (
    <>
      {t("factory.askAdmin", { path: licencePath(t) })}
      {status.installation_id && <> {t("factory.none.sendId")}</>}
      {status.grantors.length > 0 && (
        <>
          {" "}
          {t("factory.none.owners", { names: status.grantors.map((g) => g.name).join(", ") })}
        </>
      )}
    </>
  );
}

/** No key grants the factory and this installation already used its trial:
 *  a second trial would be refused, so the module is offered instead. */
function BuyModule() {
  const t = useT();
  return (
    <Shell>
      <Card>
        <CardContent>
          <EmptyState
            icon={FactoryIcon}
            title={t("factory.licence.buyTitle")}
            description={t("factory.licence.buyBody")}
            action={<><BuyLink asButton /><PasteKeyLink asButton /></>}
          />
        </CardContent>
      </Card>
    </Shell>
  );
}

function NotEnabled() {
  const t = useT();
  return (
    <Shell>
      <Card>
        <CardContent>
          <EmptyState
            icon={PowerOffIcon}
            title={t("factory.notEnabled.title")}
            description={t("factory.notEnabled.body")}
          />
        </CardContent>
      </Card>
    </Shell>
  );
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
