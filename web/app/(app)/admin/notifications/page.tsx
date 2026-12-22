"use client";

/**
 * /admin/notifications — channels, and the routes that feed them.
 *
 * Channels (Slack / Discord / Google Chat / generic webhook) are shared
 * transports. A route (a binding, in the API) says "when EVENT happens on REPO,
 * send to CHANNEL if severity ≥ X". A channel with no route delivers nothing,
 * so its row says so.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  BellIcon, LockIcon, PlusIcon, SendIcon, Trash2Icon, XIcon,
} from "lucide-react";

import { notificationsApi, type NotificationChannel, type ChannelBinding } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { QueryState } from "@/components/ui/query-state";
import { StatusPill } from "@/components/ui/status";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useT } from "@/lib/i18n";
import { useReturnFocus } from "@/lib/return-focus";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { RowMenu } from "@/app/(app)/connections/_components/provider-row";

import { ChannelDialog, type ChannelDialogMode } from "./_components/channel-dialog";
import { actionFailure, OWNER_OR_ADMIN_KEY } from "./_components/save-failure";

// Exactly the events something emits. compliance_failed, deprecation_used
// and apply_fix_applied used to be here and were emitted by nothing: the
// binding appeared in the table, read as configured, and was silent for
// ever — and silence is indistinguishable from nothing having gone wrong.
// tests/notifications/test_a_binding_can_only_name_an_event_that_happens.py
// fails if this list and the notify() call sites drift in either direction.
const EVENT_OPTIONS = [
  { v: "*", label: "any event" },
  { v: "review_complete", label: "review_complete" },
  { v: "breaking_change", label: "breaking_change" },
  { v: "agent_turn_done", label: "agent_turn_done" },
  { v: "alert_received", label: "alert_received" },
  { v: "review_model_blocked", label: "review_model_blocked" },
];

/** Webhook URLs carry embedded secrets — show origin + tail only. */
function maskWebhookUrl(url: string): string {
  try {
    return `${new URL(url).origin}/…${url.slice(-4)}`;
  } catch {
    return url.length > 12 ? `${url.slice(0, 8)}…${url.slice(-4)}` : url;
  }
}

const KIND_KEY: Record<NotificationChannel["kind"], string> = {
  slack: "admin.notifications.kindSlack",
  discord: "admin.notifications.kindDiscord",
  google_chat: "admin.notifications.kindGoogleChat",
  webhook: "admin.notifications.kindWebhook",
};

export default function NotificationsPage() {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  // Every write here (channel, route, test, delete) is require_workspace_admin;
  // reading the channels is open to every member. So anybody else sees the
  // list and none of the controls that would answer 403. `undefined` while
  // the membership loads: no control is drawn until it is known.
  const canManage = useCanManageWorkspace();
  const canWrite = canManage === true;
  const [dialog, setDialog] = useState<ChannelDialogMode | null>(null);
  // When the dialog that saved the first channel closes, the empty state's
  // New channel button is gone; the header's takes its place.
  const newChannelRef = useRef<HTMLButtonElement>(null);
  const focusFallback = useCallback(() => newChannelRef.current, []);
  const focus = useReturnFocus(dialog !== null, focusFallback);

  const channels = useQuery({
    queryKey: ["notif", "channels"],
    queryFn: () => notificationsApi.listChannels(token!),
    enabled: !!token,
  });
  const bindings = useQuery({
    queryKey: ["notif", "bindings"],
    queryFn: () => notificationsApi.listBindings(token!),
    enabled: !!token,
  });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["notif", "channels"] });
    qc.invalidateQueries({ queryKey: ["notif", "bindings"] });
  };

  const routesOf = (id: string) => (bindings.data ?? []).filter((b) => b.channel_id === id);

  // A deleted channel takes its row, and the menu that had focus, with it:
  // once the list has come back, focus goes to New channel (the header's, or
  // the empty state's when that was the last channel).
  const focusAfterDelete = useRef(false);
  const channelCount = channels.data?.length;
  useEffect(() => {
    if (!focusAfterDelete.current) return;
    focusAfterDelete.current = false;
    const active = document.activeElement;
    if (active && active !== document.body) return;
    (newChannelRef.current
      ?? document.querySelector<HTMLElement>('[data-tour="notifications-channel"]'))?.focus();
  }, [channelCount]);

  return (
    <PageShell width="wide">
      <PageHeader
        tour="page-notifications"
        variant="current"
        title={t("admin.notifications.pageTitle")}
        description={t("admin.notifications.pageIntro")}
        tabs={<SectionTabs set="monitoring" />}
        primary={
          // With no channels the empty state carries the one New channel button.
          canWrite && (channels.data?.length ?? 0) > 0 ? (
            <Button ref={newChannelRef} data-tour="notifications-channel" onClick={() => setDialog({ kind: "new" })}>
              <PlusIcon />
              {t("admin.notifications.newChannel")}
            </Button>
          ) : undefined
        }
      />

      {canManage === false && (
        <Callout tone="info">
          <div className="flex items-center gap-2">
            <LockIcon aria-hidden className="size-3.5 shrink-0" />
            {t(OWNER_OR_ADMIN_KEY)}
          </div>
        </Callout>
      )}

      {/* The wrapper always renders, so the tour finds the routes even on an empty page. */}
      <div data-tour="notifications-binding">
      <QueryState
        query={channels}
        empty={{
          icon: BellIcon,
          title: t("admin.notifications.noChannels"),
          // "Add a channel" only for who can add one; the others get what channels do.
          description: t(canWrite ? "admin.notifications.emptyDesc" : "admin.notifications.emptyDescReadOnly"),
          action: canWrite ? (
            <Button data-tour="notifications-channel" onClick={() => setDialog({ kind: "new" })}>
              <PlusIcon />
              {t("admin.notifications.newChannel")}
            </Button>
          ) : undefined,
        }}
      >
        {(list) => (
          <div
            className="overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]"
          >
            <Table aria-label={t("admin.notifications.pageTitle")} className="max-md:block">
              <THead className="max-md:hidden">
                <TR>
                  <TH className="w-[28%] px-4">{t("admin.notifications.colChannel")}</TH>
                  <TH className="w-[14%]">{t("admin.notifications.colKind")}</TH>
                  <TH>{t("admin.notifications.colSends")}</TH>
                  <TH className="w-12">
                    <span className="sr-only">{t("admin.notifications.colActions")}</span>
                  </TH>
                </TR>
              </THead>
              <TBody className="max-md:block">
                {list.map((c) => (
                  <ChannelRow
                    key={c.id}
                    c={c}
                    canWrite={canWrite}
                    routes={routesOf(c.id)}
                    routesReady={bindings.isSuccess}
                    routesFailed={bindings.isError}
                    onRetryRoutes={() => bindings.refetch()}
                    onAddRoute={(trigger) => {
                      focus.remember(trigger);
                      setDialog({ kind: "route", channel: c });
                    }}
                    onChanged={refresh}
                    onDeleted={() => { focusAfterDelete.current = true; refresh(); }}
                  />
                ))}
              </TBody>
            </Table>
          </div>
        )}
      </QueryState>
      </div>

      {canWrite && (
        <ChannelDialog
          mode={dialog}
          events={EVENT_OPTIONS}
          onOpenChange={(open) => { if (!open) setDialog(null); }}
          onCloseAutoFocus={focus.onCloseAutoFocus}
          onChanged={refresh}
        />
      )}
    </PageShell>
  );
}

function ChannelRow({
  c,
  canWrite,
  routes,
  routesReady,
  routesFailed,
  onRetryRoutes,
  onAddRoute,
  onChanged,
  onDeleted,
}: {
  c: NotificationChannel;
  /** Owner or admin of the workspace: may add routes, test and delete. */
  canWrite: boolean;
  routes: ChannelBinding[];
  /** The routes have loaded: until then "Nothing yet" would be a guess. */
  routesReady: boolean;
  routesFailed: boolean;
  onRetryRoutes: () => void;
  /** `trigger` is the element focus should return to, when it is not the one clicked. */
  onAddRoute: (trigger: HTMLElement | null) => void;
  onChanged: () => void;
  onDeleted: () => void;
}) {
  const t = useT();
  const token = useToken();
  const { confirm, dialog } = useConfirm();
  const del = useMutation({
    mutationFn: () => notificationsApi.deleteChannel(token!, c.id),
    onSuccess: () => { toast.success(t("admin.notifications.removed")); onDeleted(); },
    onError: (e: Error) => toast.error(actionFailure(e, t)),
  });
  const test = useMutation({
    mutationFn: () => notificationsApi.testChannel(token!, c.id),
    onSuccess: (r) => { if (r.ok) toast.success(t("admin.notifications.testSent")); else toast.error(r.detail); },
    onError: (e: Error) => toast.error(t("admin.notifications.testFailed", { message: actionFailure(e, t) })),
  });
  const delRoute = useMutation({
    mutationFn: (id: string) => notificationsApi.deleteBinding(token!, id),
    onSuccess: () => { focusAfterRoute.current = true; toast.success(t("admin.notifications.removed")); onChanged(); },
    onError: (e: Error) => toast.error(actionFailure(e, t)),
  });

  const severityLabel = (v: string) => {
    const key = `admin.notifications.severity.${v}`;
    const label = t(key);
    return label === key ? v : label;
  };
  const eventLabel = (e: string) =>
    e === "*" ? t("admin.notifications.anyEvent") : t(`admin.notifications.event.${e}`);
  const routeLine = (b: ChannelBinding) => t("admin.notifications.routeLine", {
    event: eventLabel(b.event),
    severity: severityLabel(b.min_severity),
    repo: b.repo_slug ?? t("admin.notifications.allRepositories"),
  });

  // A removed route takes its button with it: focus goes to the row's menu
  // once the routes have come back without it.
  const menuCell = useRef<HTMLDivElement>(null);
  const focusAfterRoute = useRef(false);
  useEffect(() => {
    if (!focusAfterRoute.current) return;
    focusAfterRoute.current = false;
    const active = document.activeElement;
    if (active && active !== document.body) return;
    menuCell.current?.querySelector<HTMLElement>("button")?.focus();
  }, [routes.length]);

  return (
    <TR className="max-md:grid max-md:grid-cols-[minmax(0,1fr)_auto] max-md:items-start max-md:gap-x-2 max-md:gap-y-1 max-md:px-4 max-md:py-3">
      <TD className="min-w-0 px-4 py-3 max-md:p-0">
        <div className="truncate text-sm font-medium">{c.name}</div>
        <div className="truncate font-mono text-xs text-[var(--color-muted-foreground)]">
          {maskWebhookUrl(c.webhook_url)}
        </div>
      </TD>
      <TD className="py-3 max-md:col-span-2 max-md:p-0 max-md:text-xs max-md:text-[var(--color-muted-foreground)]">
        {t(KIND_KEY[c.kind])}
      </TD>
      <TD className="py-3 max-md:col-span-2 max-md:p-0">
        {routesFailed ? (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-[var(--color-muted-foreground)]">
            {t("admin.notifications.routesFailed")}
            <Button variant="link" size="xs" onClick={onRetryRoutes}>
              {t("common.retry")}
            </Button>
          </div>
        ) : !routesReady ? null : routes.length === 0 ? (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <StatusPill status="partial" label={t("admin.notifications.nothingYet")} icon />
            {canWrite && (
              <Button
                variant="link"
                size="xs"
                aria-label={`${t("admin.notifications.addRoute")}: ${c.name}`}
                onClick={() => onAddRoute(null)}
              >
                {t("admin.notifications.addRoute")} ›
              </Button>
            )}
          </div>
        ) : (
          <ul className="space-y-1">
            {routes.map((b) => (
              <li key={b.id} className="flex items-center gap-1 text-sm">
                <span className="min-w-0 break-words">
                  {routeLine(b)}
                  {!b.enabled && (
                    <span className="text-[var(--color-muted-foreground)]">
                      {" "}({t("admin.notifications.routePaused")})
                    </span>
                  )}
                </span>
                {canWrite && (
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    className="shrink-0"
                    // Several routes per row: the name says which one goes.
                    aria-label={`${t("admin.notifications.removeRoute")}: ${routeLine(b)}`}
                    title={t("admin.notifications.removeRoute")}
                    onClick={async () => {
                      const ok = await confirm({
                        title: t("admin.notifications.deleteBindingConfirm"),
                        description: `${c.name} · ${eventLabel(b.event)} · ${severityLabel(b.min_severity)}+`,
                        confirmLabel: t("common.delete"),
                        danger: true,
                      });
                      if (ok) delRoute.mutate(b.id);
                    }}
                  >
                    <XIcon />
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </TD>
      <TD className="py-2 pr-3 text-right max-md:col-start-2 max-md:row-start-1 max-md:p-0">
        <div ref={menuCell} className="contents">
        {canWrite && (
          <RowMenu
            label={t("admin.notifications.menuLabel", { name: c.name })}
            items={[
              {
                label: test.isPending ? t("admin.notifications.testing") : t("admin.notifications.testButton"),
                icon: <SendIcon />,
                disabled: test.isPending,
                onSelect: () => test.mutate(),
              },
              { label: t("admin.notifications.addRoute"), icon: <PlusIcon />, onSelect: onAddRoute },
              {
                label: t("common.delete"),
                icon: <Trash2Icon />,
                danger: true,
                onSelect: async () => {
                  const ok = await confirm({
                    title: t("admin.notifications.deleteChannelConfirm", { name: c.name }),
                    confirmLabel: t("common.delete"),
                    danger: true,
                  });
                  if (ok) del.mutate();
                },
              },
            ]}
          />
        )}
        </div>
        {dialog}
      </TD>
    </TR>
  );
}
