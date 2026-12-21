"use client";

import { PlusIcon, RotateCwIcon } from "lucide-react";

import { PageHeader, PageShell } from "@/components/page-shell";
import { Button } from "@/components/ui/button";
import { Callout, type CalloutTone } from "@/components/ui/callout";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { LockedState } from "@/components/ui/locked-state";
import { NotFoundState } from "@/components/ui/not-found-state";
import { StatusPill } from "@/components/ui/status";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useT } from "@/lib/i18n";

/**
 * Every shared component of this group in each of its states, on fixed
 * sample data, for the screenshot tests (`e2e/visual/routes.ts`). Not linked
 * from the navigation. Sample data only: this page makes no request, and the
 * states that depend on time (the 429 countdown) are forced by a prop so they
 * look the same on every capture.
 */

const noop = () => {};

/** An error the way `api()` throws it: an Error with a `status`. */
function failure(status: number | null, message: string, extra: Record<string, unknown> = {}): Error {
  return Object.assign(status === null ? new TypeError(message) : new Error(message), status === null ? {} : { status }, extra);
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <h2 className="text-sm font-semibold text-[var(--color-foreground)]">{title}</h2>
      <div className="space-y-4">{children}</div>
    </section>
  );
}

function Sample({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <figure className="min-w-0 space-y-1.5">
      <figcaption className="text-xs text-[var(--color-muted-foreground)]">{label}</figcaption>
      <div className="min-w-0 rounded-lg border border-[var(--color-border)] bg-[var(--color-background)] p-4">{children}</div>
    </figure>
  );
}

export default function UiKitFramePage() {
  const t = useT();

  const tabs = (
    <Tabs defaultValue="overview">
      <TabsList>
        <TabsTrigger value="overview">{t("uiKit.frame.sampleTabOverview")}</TabsTrigger>
        <TabsTrigger value="runs">{t("uiKit.frame.sampleTabRuns")}</TabsTrigger>
        <TabsTrigger value="settings">{t("uiKit.frame.sampleTabSettings")}</TabsTrigger>
      </TabsList>
    </Tabs>
  );

  const tones: CalloutTone[] = ["info", "warning", "danger", "success"];
  const calloutText: Record<CalloutTone, string> = {
    info: t("uiKit.frame.calloutInfo"),
    warning: t("uiKit.frame.calloutWarning"),
    danger: t("uiKit.frame.calloutDanger"),
    success: t("uiKit.frame.calloutSuccess"),
  };

  return (
    <PageShell width="wide">
      <PageHeader title={t("uiKit.frame.title")} description={t("uiKit.frame.description")} />
      <p className="text-sm text-muted-foreground">{t("uiKit.note")}</p>

      <Section title={t("uiKit.frame.header")}>
        <Sample label={t("uiKit.frame.headerLegacy")}>
          <PageHeader
            title={t("uiKit.frame.sampleTitle")}
            description={t("uiKit.frame.sampleDescription")}
            actions={<Button size="sm">{t("uiKit.frame.sampleNew")}</Button>}
          />
        </Sample>
        <Sample label={t("uiKit.frame.headerPlain")}>
          <PageHeader
            variant="current"
            title={t("uiKit.frame.sampleTitle")}
            description={t("uiKit.frame.sampleDescription")}
            primary={<Button><PlusIcon aria-hidden />{t("uiKit.frame.sampleNew")}</Button>}
          />
        </Sample>
        <Sample label={t("uiKit.frame.headerObject")}>
          <PageHeader
            variant="current"
            backHref="#"
            backLabel={t("uiKit.frame.sampleBack")}
            identifier="acme/billing-service"
            title={t("uiKit.frame.sampleObject")}
            status={<StatusPill status="success" label={t("uiKit.frame.sampleStatus")} />}
            description={t("uiKit.frame.sampleDescription")}
            secondary={[
              <Button key="a" variant="outline"><RotateCwIcon aria-hidden />{t("uiKit.frame.sampleSecondary")}</Button>,
              <Button key="b" variant="outline">{t("uiKit.frame.sampleSecondary2")}</Button>,
            ]}
            primary={<Button>{t("uiKit.frame.samplePrimary")}</Button>}
            overflow={[
              { key: "rename", label: t("uiKit.frame.sampleMenuRename"), onSelect: noop },
              { key: "disconnect", label: t("uiKit.frame.sampleMenuDisconnect"), onSelect: noop, danger: true },
            ]}
          />
        </Sample>
        <Sample label={t("uiKit.frame.headerTabs")}>
          <PageHeader
            variant="current"
            backHref="#"
            backLabel={t("uiKit.frame.sampleBack")}
            title={t("uiKit.frame.sampleObject")}
            status={<StatusPill status="running" label={t("uiKit.frame.sampleTabRuns")} />}
            primary={<Button>{t("uiKit.frame.samplePrimary")}</Button>}
            overflow={[{ key: "rename", label: t("uiKit.frame.sampleMenuRename"), onSelect: noop }]}
            tabs={tabs}
          />
        </Sample>
        <Sample label={t("uiKit.frame.headerLoading")}>
          <PageHeader
            variant="current"
            loading
            title={t("uiKit.frame.sampleObject")}
            backHref="#"
            backLabel={t("uiKit.frame.sampleBack")}
            tabs={tabs}
          />
        </Sample>
      </Section>

      <Section title={t("uiKit.frame.empty")}>
        <div className="grid gap-4 lg:grid-cols-2">
          <Sample label={t("uiKit.frame.emptyFirst")}>
            <EmptyState
              variant="first-use"
              title={t("uiKit.frame.emptyTitle")}
              description={t("uiKit.frame.emptyDescription")}
              action={<Button><PlusIcon aria-hidden />{t("uiKit.frame.sampleNew")}</Button>}
            />
          </Sample>
          <div className="space-y-4">
            <Sample label={t("uiKit.frame.emptyCompact")}>
              <EmptyState variant="compact" title={t("uiKit.frame.emptyCompactTitle")} onClearFilters={noop} />
            </Sample>
            <Sample label={t("uiKit.frame.emptyDefault")}>
              <EmptyState
                icon={PlusIcon}
                title={t("uiKit.frame.emptyTitle")}
                description={t("uiKit.frame.emptyDescription")}
              />
            </Sample>
          </div>
        </div>
      </Section>

      <Section title={t("uiKit.frame.errors")}>
        <div className="grid gap-4 lg:grid-cols-2">
          <Sample label={t("uiKit.frame.errorUnauthorized")}>
            <ErrorState error={failure(401, "401 Unauthorized")} onRetry={noop} />
          </Sample>
          <Sample label={t("uiKit.frame.errorRate")}>
            <ErrorState error={failure(429, "429 Too Many Requests", { retryAfter: 12 })} onRetry={noop} freezeCountdown />
          </Sample>
          <Sample label={t("uiKit.frame.errorRateGaveUp")}>
            <ErrorState error={failure(429, "429 Too Many Requests", { retryAfter: 600 })} onRetry={noop} />
          </Sample>
          <Sample label={t("uiKit.frame.errorNetwork")}>
            <ErrorState error={failure(null, "Failed to fetch")} onRetry={noop} defaultDetailsOpen />
          </Sample>
          <Sample label={t("uiKit.frame.errorServer")}>
            <ErrorState error={failure(500, t("uiKit.frame.errorBodyServer"))} onRetry={noop} />
          </Sample>
          <Sample label={t("uiKit.frame.errorOther")}>
            <ErrorState error={failure(422, t("uiKit.frame.errorBodyOther"))} onRetry={noop} defaultDetailsOpen />
          </Sample>
          <Sample label={t("uiKit.frame.errorForbidden")}>
            <ErrorState error={failure(403, "403 Forbidden")} locked={{ title: t("uiKit.frame.lockedPageTitle"), role: t("ui.frame.locked.roleGlobalAdmin") }} />
          </Sample>
          <Sample label={t("uiKit.frame.errorNotFound")}>
            <ErrorState error={failure(404, "404 Not Found")} notFound={{ object: t("uiKit.frame.notFoundObjectName"), backLabel: t("uiKit.frame.notFoundBack"), backHref: "#" }} />
          </Sample>
        </div>
      </Section>

      <Section title={t("uiKit.frame.locked")}>
        <div className="grid gap-4 lg:grid-cols-2">
          <Sample label={t("uiKit.frame.lockedRole")}>
            <LockedState
              title={t("uiKit.frame.lockedPageTitle")}
              description={t("uiKit.frame.lockedPageDescription")}
              role={t("ui.frame.locked.roleGlobalAdmin")}
            />
          </Sample>
          <Sample label={t("uiKit.frame.lockedModule")}>
            <LockedState
              variant="module"
              moduleName={t("uiKit.frame.lockedModuleName")}
              description={t("uiKit.frame.lockedModuleDescription")}
            />
          </Sample>
        </div>
      </Section>

      <Section title={t("uiKit.frame.notFound")}>
        <div className="grid gap-4 lg:grid-cols-2">
          <Sample label={t("uiKit.frame.notFoundObject")}>
            <NotFoundState
              object={t("uiKit.frame.notFoundObjectName")}
              backHref="#"
              backLabel={t("uiKit.frame.notFoundBack")}
            />
          </Sample>
          <Sample label={t("uiKit.frame.notFoundGeneric")}>
            <NotFoundState backHref="#" />
          </Sample>
        </div>
      </Section>

      <Section title={t("uiKit.frame.callouts")}>
        <div className="grid gap-4 lg:grid-cols-2">
          <Sample label={t("uiKit.frame.calloutsSoft")}>
            <div className="space-y-3">
              {tones.map((tone) => (
                <Callout
                  key={tone}
                  tone={tone}
                  variant="soft"
                  action={tone === "warning" ? <Button variant="ghost" size="sm">{t("uiKit.frame.calloutAction")}</Button> : undefined}
                >
                  {calloutText[tone]}
                </Callout>
              ))}
            </div>
          </Sample>
          <Sample label={t("uiKit.frame.calloutsClassic")}>
            <div className="space-y-3">
              {tones.map((tone) => (
                <Callout key={tone} tone={tone}>{calloutText[tone]}</Callout>
              ))}
            </div>
          </Sample>
        </div>
      </Section>
    </PageShell>
  );
}
