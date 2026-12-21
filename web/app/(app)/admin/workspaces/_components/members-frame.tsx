"use client";

// Page-local: no shared component for "one header and one tab row over several routes" yet.

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { invitesApi, teamsApi, workspacesApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { cn } from "@/lib/utils";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { useUiVersion } from "@/components/ui-version";
import { openInvites } from "./members-model";
import { useActiveWorkspace } from "./use-active-workspace";

export type MembersTab = "members" | "teams" | "invitations";

/**
 * The header and the three tabs of "Members and teams". Each tab keeps the
 * route it always had (`/admin/workspaces`, `/admin/teams`); Invitations is
 * the first of them with `?tab=invitations`. The counts come from the same
 * queries the tabs read, so they are not asked twice.
 */
export function MembersFrame({
  active, primary, children,
}: {
  active: MembersTab;
  /** The one button the current tab exists for. */
  primary?: React.ReactNode;
  children: React.ReactNode;
}) {
  const t = useT();
  const { v2 } = useUiVersion();
  const token = useToken();
  const { ws, canManage } = useActiveWorkspace();
  const members = useQuery({
    queryKey: ["workspaces", ws?.id, "members"],
    queryFn: () => workspacesApi.members(token!, ws!.id),
    enabled: !!token && !!ws,
  });
  const teams = useQuery({
    queryKey: ["teams"],
    queryFn: () => teamsApi.list(token!),
    enabled: !!token,
  });
  const invites = useQuery({
    queryKey: ["invites", ws?.id],
    queryFn: () => invitesApi.list(token!, ws!.slug),
    enabled: !!token && !!ws && canManage,
  });

  const tabs: { id: MembersTab; href: string; label: string; count?: number }[] = [
    { id: "members", href: "/admin/workspaces", label: t("admin.workspaces.tabMembers"), count: members.data?.length },
    { id: "teams", href: "/admin/teams", label: t("admin.workspaces.tabTeams"), count: teams.data?.length },
    ...(canManage
      ? [{
          id: "invitations" as const,
          href: "/admin/workspaces?tab=invitations",
          label: t("admin.workspaces.tabInvitations"),
          count: invites.data ? openInvites(invites.data).length : undefined,
        }]
      : []),
  ];

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        title={t("admin.workspaces.pageTitle")}
        description={t("admin.workspaces.pageDescription")}
        primary={primary}
        tabs={(
          <div className="space-y-3">
            {!v2 && <SectionTabs set="team" />}
            <nav
              aria-label={t("admin.workspaces.tabsLabel")}
              className="flex gap-1 overflow-x-auto border-b border-[var(--color-border)]"
            >
              {tabs.map((tab) => (
                <Link
                  key={tab.id}
                  href={tab.href}
                  aria-current={tab.id === active ? "page" : undefined}
                  className={cn(
                    "-mb-px inline-flex min-h-11 items-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-2 text-sm transition-colors sm:min-h-0",
                    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--color-ring)]",
                    tab.id === active
                      ? "border-[var(--color-primary)] font-medium text-[var(--color-foreground)]"
                      : "border-transparent text-[var(--color-muted-foreground)] hover:border-[var(--color-border)] hover:text-[var(--color-foreground)]",
                  )}
                >
                  {tab.label}
                  {tab.count !== undefined && (
                    <span className="font-mono text-2xs tabular-nums text-[var(--color-subtle-foreground)]">{tab.count}</span>
                  )}
                </Link>
              ))}
            </nav>
          </div>
        )}
      />
      {children}
    </PageShell>
  );
}
