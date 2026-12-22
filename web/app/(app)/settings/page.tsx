"use client";
import { useState } from "react";
import Link from "next/link";
import { signOut, useSession } from "next-auth/react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowRightIcon } from "lucide-react";
import { toast } from "sonner";

import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { FormSection, FormSections } from "@/components/ui/form-section";
import { KeyValueList, type KeyValueItem } from "@/components/ui/key-value";
import { Skeleton } from "@/components/ui/skeleton";
import { api, authApi, spendApi, workspacesApi, type UserOut } from "@/lib/api";
import { forgetAgentSession } from "@/lib/agent-session";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { cn } from "@/lib/utils";
import { accountMethodKey, usageSummaryValues } from "./_components/account-logic";

/** The window the one-line usage summary covers. */
const USAGE_DAYS = 30;

/**
 * Settings > Personal > Account. Who you are signed in as, how, and the way
 * out. Nothing here is saved in bulk, so there is no SaveBar. The push card
 * moved to Notifications to me, the usage dashboard to one line that links to
 * Usage and cost, and "Danger zone" to a section that is named for what it
 * does.
 */
export default function SettingsPage() {
  const t = useT();
  const { data } = useSession();
  const token = useToken();

  // Spend is for the workspace owner/admin only (the API refuses the rest).
  const canManage = useCanManageWorkspace();
  const usage = useQuery({
    queryKey: ["spend", "summary", USAGE_DAYS],
    queryFn: () => spendApi.summary(token!, USAGE_DAYS),
    enabled: !!token && canManage === true,
    staleTime: 60_000,
  });

  // The sign-in method is not in the session. A failed read only hides what it
  // would have said: the page does not depend on it.
  const me = useQuery({
    queryKey: ["auth-me"],
    queryFn: () => api<UserOut>("/api/auth/me", { token }),
    enabled: !!token,
    staleTime: 60_000,
  });
  const workspaces = useQuery({
    queryKey: ["workspaces-me"],
    queryFn: () => workspacesApi.me(token!),
    enabled: !!token,
  });

  const email = data?.user?.email ?? "";
  const managed = me.data?.has_oidc === true;
  const method = me.data ? accountMethodKey(me.data) : null;

  const profile: KeyValueItem[] = [
    { key: t("settings.name"), value: data?.user?.name || "—" },
    { key: t("settings.account.email"), value: email || "—" },
  ];
  if (method) profile.push({ key: t("settings.account.signedInWith"), value: t(method) });
  profile.push({
    key: t("settings.role"),
    value: data?.isAdmin ? t("settings.roleAdmin") : t("settings.roleUser"),
  });
  if (workspaces.data) {
    const names = workspaces.data.workspaces.map((w) => w.name).filter(Boolean);
    profile.push({
      key: t("settings.account.workspaces"),
      value: names.length > 0 ? `${names.length} · ${names.join(", ")}` : "—",
    });
  }

  return (
    <PageShell>
      <PageHeader
        variant="current"
        title={t("settings.accountTitle")}
        description={t("settings.account.subtitle")}
        tabs={<SectionTabs set="settings" />}
      />

      <div className="rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] p-4 sm:p-6">
        <FormSections>
          <FormSection title={t("settings.account.profileTitle")} help={t("settings.account.profileHelp")}>
            {data ? (
              <KeyValueList items={profile} />
            ) : (
              <div role="status" aria-busy="true" className="space-y-2">
                <span className="sr-only">{t("common.loading")}</span>
                <Skeleton className="h-4 w-2/3" />
                <Skeleton className="h-4 w-1/2" />
              </div>
            )}
            {managed && <Callout tone="info">{t("settings.account.managed")}</Callout>}
          </FormSection>

          {/* A change form was not found in the product: the reset flow is the
              way, so the section links to it. People who sign in through an
              identity provider have no password here. */}
          {me.data?.has_password === true && (
            <FormSection title={t("settings.account.passwordTitle")} help={t("settings.account.passwordHelp")}>
              <div>
                <Link href="/forgot-password" className={cn(buttonVariants({ variant: "outline" }))}>
                  {t("settings.account.passwordAction")}
                </Link>
              </div>
            </FormSection>
          )}

          {/* The personal Claude connection lives on the Sessions page for now:
              its component is local to that page. */}
          <FormSection title={t("settings.account.claudeTitle")} help={t("settings.account.claudeHelp")}>
            <div>
              <Link href="/claude" className={cn(buttonVariants({ variant: "outline" }))}>
                {t("settings.account.claudeLink")}
              </Link>
            </div>
          </FormSection>

          <FormSection title={t("settings.account.relatedTitle")} help={t("settings.account.relatedHelp")}>
            <ul className="space-y-1">
              <RelatedLink href="/settings/appearance" label={t("settings.appearance.title")} />
              <RelatedLink href="/settings/notifications" label={t("settings.notifications.title")} />
              {canManage === true && usage.data && (
                <li className="pt-2 text-sm text-[var(--color-muted-foreground)]">
                  {t("settings.account.usageLine", usageSummaryValues(usage.data, USAGE_DAYS))}{" "}
                  <Link className="whitespace-nowrap text-[var(--color-foreground)] underline underline-offset-2" href="/admin/usage">
                    {t("nav.usage")}
                  </Link>
                </li>
              )}
            </ul>
          </FormSection>

          <DeleteAccountSection email={email} name={data?.user?.name ?? ""} />
        </FormSections>
      </div>
    </PageShell>
  );
}

function RelatedLink({ href, label }: { href: string; label: string }) {
  return (
    <li>
      {/* 44px tall on a phone: these are the only way to the two pages in the classic navigation. */}
      <Link
        href={href}
        className="-mx-2 inline-flex min-h-11 items-center gap-1.5 rounded-md px-2 text-sm font-medium hover:bg-[var(--color-accent)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] sm:min-h-9"
      >
        {label}
        <ArrowRightIcon aria-hidden className="size-3.5 text-[var(--color-muted-foreground)]" />
      </Link>
    </li>
  );
}

function DeleteAccountSection({ email, name }: { email: string; name: string }) {
  const t = useT();
  const token = useToken();
  const [asking, setAsking] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  // What the person types to confirm: their address, or their name if there is none.
  const subject = email || name;
  const del = useMutation({
    mutationFn: () => authApi.deleteAccount(token!),
    onSuccess: () => {
      toast.success(t("settings.deleteAccountDone"));
      forgetAgentSession();
      void signOut({ callbackUrl: "/login" });
    },
    onError: (e) => {
      // The API's own reason (for example, the only owner of a shared workspace).
      setRefusal((e as Error).message);
      toast.error((e as Error).message);
    },
  });

  return (
    <FormSection title={t("settings.deleteAccount")} help={t("settings.deleteAccountDescription")}>
      {refusal && (
        <Callout tone="danger" role="alert">
          {t("settings.account.deleteRefused", { message: refusal })}
        </Callout>
      )}
      <div>
        <Button
          variant="outline"
          disabled={!subject || del.isPending}
          loading={del.isPending}
          onClick={() => { setRefusal(null); setAsking(true); }}
        >
          {del.isPending ? t("settings.deletingAccount") : `${t("settings.deleteAccount")}…`}
        </Button>
      </div>
      <ConfirmDialog
        open={asking}
        options={{
          title: t("settings.deleteAccount"),
          description: t("settings.deleteAccountConfirm"),
          subject,
          typedConfirmation: subject,
          confirmLabel: t("settings.deleteAccountYes"),
          danger: true,
        }}
        onCancel={() => setAsking(false)}
        onConfirm={() => { setAsking(false); del.mutate(); }}
      />
    </FormSection>
  );
}
