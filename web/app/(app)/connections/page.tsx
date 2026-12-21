"use client";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import {
  CheckCircle2Icon, ExternalLinkIcon, RefreshCwIcon, ShieldOffIcon, TrashIcon, XCircleIcon,
} from "lucide-react";
import { api, type ConnectionStatus, type ConnectionVerifyResult } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { formatDateTime } from "@/lib/format";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { JiraConnectionCard } from "@/components/jira-connection-card";
import { TokenScopes, missingLabels } from "@/components/token-scopes";

type Provider = "github" | "gitlab" | "bitbucket";

// `name`, `color` and `tokenUrl` are literal (brand / technical) values.
// `scopes` and `steps` hold i18n keys resolved through t() at render time.
// LLM provider keys are managed in /settings/llm — only git providers here.
const PROVIDER_INFO: Record<Provider, {
  name: string;
  color: string;
  tokenUrl: string;
  scopes: string;
  steps: string[];
  // Several ways to make the token, each with its own title and steps
  // (GitLab: a legacy token or a fine-grained one). Shown instead of `steps`.
  variants?: { title: string; steps: string[] }[];
}> = {
  github: {
    name: "GitHub",
    color: "bg-[var(--color-provider-github)] text-[var(--color-provider-foreground)]",
    tokenUrl: "https://github.com/settings/tokens?type=beta",
    scopes: "connections.github.scopes",
    steps: [
      "connections.github.step1",
      "connections.github.step2",
      "connections.github.step3",
      "connections.github.step4",
      "connections.github.step5",
    ],
  },
  gitlab: {
    name: "GitLab",
    color: "bg-[var(--color-provider-gitlab)] text-[var(--color-provider-foreground)]",
    tokenUrl: "https://gitlab.com/-/user_settings/personal_access_tokens",
    scopes: "connections.gitlab.scopes",
    steps: [],
    variants: [
      {
        title: "connections.gitlab.legacyTitle",
        steps: [
          "connections.gitlab.step1",
          "connections.gitlab.step2",
          "connections.gitlab.step3",
          "connections.gitlab.step4",
        ],
      },
      {
        title: "connections.gitlab.fineTitle",
        steps: [
          "connections.gitlab.fine1",
          "connections.gitlab.fine2",
          "connections.gitlab.fine3",
          "connections.gitlab.fine4",
          "connections.gitlab.fine5",
          "connections.gitlab.fine6",
        ],
      },
    ],
  },
  bitbucket: {
    name: "Bitbucket",
    color: "bg-[var(--color-provider-bitbucket)] text-[var(--color-provider-foreground)]",
    tokenUrl: "https://id.atlassian.com/manage-profile/security/api-tokens",
    scopes: "connections.bitbucket.scopes",
    steps: [
      "connections.bitbucket.step1",
      "connections.bitbucket.step2",
      "connections.bitbucket.step3",
      "connections.bitbucket.step4",
      "connections.bitbucket.step5",
    ],
  },
};

export default function ConnectionsPage() {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  // Owner / admin of the active workspace only (`require_workspace_admin` on
  // every save, verify and delete): anybody else is told so instead of being
  // handed forms whose every button is a 403. `undefined` = still loading.
  const canManage = useCanManageWorkspace();
  const conns = useQuery({
    queryKey: ["connections"],
    queryFn: () => api<ConnectionStatus[]>("/api/connections", { token }),
    enabled: !!token && canManage === true,
  });

  const byProvider = (p: Provider | "jira"): ConnectionStatus | undefined =>
    conns.data?.find((c) => c.provider === p);

  const gitProviders: Provider[] = ["github", "gitlab", "bitbucket"];

  // Membership still loading (or failed to load): draw no provider as "not
  // connected" — the connections query is off, so that would be a wrong answer.
  if (canManage === undefined) {
    return (
      <PageShell width="wide">
        <PageHeader
          title={t("connections.title")}
          description={t("connections.intro")}
          tabs={<SectionTabs set="settings" />}
        />
        <Skeleton className="h-40 w-full" />
      </PageShell>
    );
  }

  if (canManage === false) {
    return (
      <PageShell width="wide">
        <PageHeader
          title={t("connections.title")}
          description={t("connections.intro")}
          tabs={<SectionTabs set="settings" />}
        />
        <Card>
          <CardContent>
            <EmptyState
              icon={ShieldOffIcon}
              title={t("connections.forbiddenTitle")}
              description={t("connections.forbiddenDesc")}
            />
          </CardContent>
        </Card>
      </PageShell>
    );
  }

  return (
    <PageShell width="wide">
      <PageHeader
        tour="page-connections"
        title={t("connections.title")}
        description={t("connections.intro")}
        tabs={<SectionTabs set="settings" />}
      />

      <div>
        <h2 className="text-sm font-semibold text-[var(--color-muted-foreground)] uppercase tracking-wide mb-3">
          {t("connections.gitProviders")}
        </h2>
        <div className="grid gap-4">
          {gitProviders.map((p) => (
            <ProviderCard
              key={p}
              provider={p}
              current={byProvider(p)}
              onUpdated={() => qc.invalidateQueries({ queryKey: ["connections"] })}
            />
          ))}
        </div>
      </div>

      <div>
        <h2 className="text-sm font-semibold text-[var(--color-muted-foreground)] uppercase tracking-wide mb-3">
          {t("connections.trackers")}
        </h2>
        <JiraConnectionCard
          current={byProvider("jira")}
          bitbucket={byProvider("bitbucket")}
          onUpdated={() => qc.invalidateQueries({ queryKey: ["connections"] })}
        />
      </div>

      {/* LLM provider keys live in /settings/llm — workspace-shared and
          admin-managed, so they don't belong next to personal git tokens. */}
      <p className="text-xs text-[var(--color-muted-foreground)]">
        {t("connections.llmMoved")}{" "}
        <Link href="/settings/llm" className="font-medium text-[var(--color-primary)] underline">
          {t("connections.llmMovedLink")}
        </Link>
      </p>
    </PageShell>
  );
}

function ProviderCard({
  provider,
  current,
  onUpdated,
}: {
  provider: Provider;
  current: ConnectionStatus | undefined;
  onUpdated: () => void;
}) {
  const token = useToken();
  const t = useT();
  const { confirm, dialog } = useConfirm();
  const info = PROVIDER_INFO[provider];
  const [showInstructions, setShowInstructions] = useState(false);
  // An error the server returned for the last save, shown under the form —
  // a toast disappears before anyone has read "resolves to a private address".
  const [formError, setFormError] = useState<string | null>(null);
  const connected = Boolean(current?.connected);
  // What the last save / verify found; before either, what the saved
  // connection recorded (keys only).
  const [lastResult, setLastResult] = useState<ConnectionVerifyResult | null>(null);
  const meta = current?.metadata ?? {};
  const asKeys = (v: unknown): string[] => (Array.isArray(v) ? v.map(String) : []);
  const scopeKind = lastResult?.token_kind ?? (meta.token_kind as string | undefined);
  const scopeMissing = lastResult
    ? { required: lastResult.missing_scopes, optional: lastResult.missing_optional_scopes }
    : { required: asKeys(meta.missing_scopes), optional: asKeys(meta.missing_optional_scopes) };
  const scopesChecked = lastResult
    ? lastResult.scopes_checked
    : typeof meta.scopes_checked === "boolean" ? meta.scopes_checked : undefined;
  // Self-hosted GitLab: the saved instance root ("" = gitlab.com).
  const gitlabUrl =
    provider === "gitlab" ? String(current?.metadata?.gitlab_base_url ?? "") : "";
  const tokenUrl = gitlabUrl
    ? `${gitlabUrl}/-/user_settings/personal_access_tokens`
    : info.tokenUrl;

  const upsert = useMutation({
    mutationFn: async (form: {
      token: string;
      email?: string;
      workspace?: string;
      base_url?: string;
    }) =>
      api<ConnectionVerifyResult>(`/api/connections/${provider}`, {
        method: "PUT",
        token,
        json: { provider, ...form },
      }),
    onSuccess: (res) => {
      setFormError(res.ok ? null : (res.error ?? t("connections.verificationFailed")));
      if (res.ok) setLastResult(res);
      if (res.ok && res.missing_scopes?.length) {
        toast.warning(
          t("connections.scopesMissingToast", {
            name: info.name,
            scopes: missingLabels(res.missing_scopes),
          }),
        );
        onUpdated();
      } else if (res.ok) {
        toast.success(
          res.username
            ? t("connections.connectedAs", { name: info.name, username: res.username })
            : t("connections.connectedToast", { name: info.name }),
        );
        onUpdated();
      } else {
        toast.error(
          t("connections.providerError", {
            name: info.name,
            error: res.error ?? t("connections.verificationFailed"),
          }),
        );
      }
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const remove = useMutation({
    mutationFn: async () =>
      api<void>(`/api/connections/${provider}`, { method: "DELETE", token }),
    onSuccess: () => {
      toast.success(t("connections.disconnectedToast", { name: info.name }));
      onUpdated();
    },
  });

  const verify = useMutation({
    mutationFn: async () =>
      api<ConnectionVerifyResult>(`/api/connections/${provider}/verify`, {
        method: "POST",
        token,
      }),
    onSuccess: (res) => {
      if (res.ok) setLastResult(res);
      if (res.ok && res.missing_scopes?.length) {
        toast.warning(
          t("connections.scopesMissingToast", {
            name: info.name,
            scopes: missingLabels(res.missing_scopes),
          }),
        );
        return;
      }
      return res.ok
        ? toast.success(
            t("connections.tokenStillWorks", {
              name: info.name,
              status: res.username ?? t("connections.ok"),
            }),
          )
        : toast.error(
            t("connections.providerError", {
              name: info.name,
              error: res.error ?? t("connections.verifyFailed"),
            }),
          );
    },
  });

  const onSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const tok = String(fd.get("token") || "").trim();
    if (!tok) return;
    const baseUrl = provider === "gitlab" ? String(fd.get("base_url") || "").trim() : "";
    // The server decides (https, public address, no project path); this only
    // catches the obvious slip before a token is sent anywhere.
    if (baseUrl && !/^https?:\/\/[^/?#\s]+/i.test(baseUrl)) {
      setFormError(t("connections.gitlab.urlInvalid"));
      return;
    }
    setFormError(null);
    upsert.mutate({
      token: tok,
      email: provider === "bitbucket" ? String(fd.get("email") || "").trim() : undefined,
      workspace: provider === "bitbucket" ? String(fd.get("workspace") || "").trim() : undefined,
      base_url: provider === "gitlab" ? baseUrl : undefined,
    });
  };

  return (
    <Card data-tour={`connection-provider:${provider}`}>
      <CardHeader className="flex-row items-start gap-4">
        <div className={`flex h-10 w-10 items-center justify-center rounded-lg ${info.color} font-bold`}>
          {info.name.slice(0, 1)}
        </div>
        <div className="flex-1">
          <CardTitle className="flex items-center gap-2">
            {info.name}
            {connected ? (
              <Badge variant="success" className="gap-1">
                <CheckCircle2Icon className="h-3 w-3" /> {t("connections.connected")}
              </Badge>
            ) : (
              <Badge variant="outline" className="gap-1">
                <XCircleIcon className="h-3 w-3" /> {t("connections.notConnected")}
              </Badge>
            )}
          </CardTitle>
          <CardDescription>
            {connected
              ? t("connections.savedAs", {
                  account:
                    (current?.metadata?.username as string | undefined) ||
                    current?.account_label ||
                    "—",
                  updated: formatDateTime(current?.updated_at),
                })
              : t("connections.requiredScope", { scopes: t(info.scopes) })}
            {connected && gitlabUrl && (
              <span className="block font-mono text-xs">
                {t("connections.gitlab.instance", { url: gitlabUrl })}
              </span>
            )}
          </CardDescription>
          <div className="mt-3">
            <TokenScopes
              provider={provider}
              kind={scopeKind}
              missing={scopeMissing}
              scopesChecked={scopesChecked}
            />
          </div>
        </div>
        {connected && (
          <div className="flex items-center gap-2">
            <Button variant="ghost" size="sm" onClick={() => verify.mutate()} disabled={verify.isPending}>
              <RefreshCwIcon className="h-3 w-3" />
              {verify.isPending ? t("connections.verifying") : t("connections.verify")}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={async () => {
                const ok = await confirm({
                  title: t("connections.disconnectConfirm", { name: info.name }),
                  confirmLabel: t("common.remove"),
                  danger: true,
                });
                if (ok) remove.mutate();
              }}
            >
              <TrashIcon className="h-3 w-3" />
              {t("connections.remove")}
            </Button>
          </div>
        )}
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex items-center justify-between">
          <Button
            type="button"
            variant="link"
            size="sm"
            className="px-0"
            onClick={() => setShowInstructions((s) => !s)}
          >
            {showInstructions ? t("connections.hideInstructions") : t("connections.showInstructions")}
          </Button>
          <a
            href={tokenUrl}
            target="_blank"
            rel="noreferrer"
            className="text-sm text-[var(--color-primary)] hover:underline inline-flex items-center gap-1"
          >
            {t("connections.openTokenPage")} <ExternalLinkIcon className="h-3 w-3" />
          </a>
        </div>

        {showInstructions && (
          <div className="text-sm space-y-2 text-[var(--color-muted-foreground)] bg-[var(--color-secondary)] rounded-md p-4">
            {(info.variants ?? [{ title: "", steps: info.steps }]).map((v) => (
              <div key={v.title || "steps"} className="space-y-1">
                {v.title && (
                  <p className="font-medium text-[var(--color-foreground)]">{t(v.title)}</p>
                )}
                <ol className="list-decimal pl-5 space-y-1">
                  {v.steps.map((s) => (
                    <li key={s}>{t(s)}</li>
                  ))}
                </ol>
              </div>
            ))}
            {provider === "github" && (
              <p className="pt-1 border-t border-[var(--color-border)]">
                {t("connections.github.classic")}
              </p>
            )}
            {provider === "gitlab" && (
              <p className="pt-1 border-t border-[var(--color-border)]">
                {t("connections.gitlab.selfHosted")}
              </p>
            )}
          </div>
        )}

        <form method="post" onSubmit={onSubmit} className="grid gap-3">
          {provider === "bitbucket" && (
            <div className="grid grid-cols-2 gap-3">
              <div>
                <Label htmlFor={`${provider}-email`}>{t("connections.atlassianEmail")}</Label>
                <Input
                  id={`${provider}-email`}
                  name="email"
                  type="email"
                  placeholder={t("connections.emailPlaceholder")}
                  defaultValue={(current?.metadata?.atlassian_email as string) || ""}
                  required
                />
              </div>
              <div>
                <Label htmlFor={`${provider}-ws`}>{t("connections.workspaceSlug")}</Label>
                <Input
                  id={`${provider}-ws`}
                  name="workspace"
                  type="text"
                  placeholder={t("connections.workspacePlaceholder")}
                  defaultValue={(current?.metadata?.bitbucket_workspace as string) || ""}
                  required
                />
              </div>
            </div>
          )}
          {provider === "gitlab" && (
            <div>
              <Label htmlFor="gitlab-url">{t("connections.gitlab.urlLabel")}</Label>
              <Input
                id="gitlab-url"
                name="base_url"
                type="url"
                inputMode="url"
                placeholder="https://gitlab.com"
                defaultValue={gitlabUrl}
                autoComplete="off"
                aria-describedby="gitlab-url-help"
                aria-invalid={formError ? true : undefined}
              />
              <p id="gitlab-url-help" className="text-xs text-[var(--color-muted-foreground)] mt-1">
                {t("connections.gitlab.urlHelp")}
              </p>
            </div>
          )}
          <div>
            <Label htmlFor={`${provider}-token`}>{t("connections.tokenLabel")}</Label>
            <Input
              id={`${provider}-token`}
              name="token"
              type="password"
              placeholder={connected ? t("connections.replaceTokenPlaceholder") : "ghp_… / glpat_… / ATATT…"}
              autoComplete="off"
              required
            />
          </div>
          {formError && (
            <p role="alert" className="text-sm text-[var(--color-destructive)]">
              {formError}
            </p>
          )}
          <div className="flex justify-end">
            <Button type="submit" disabled={upsert.isPending}>
              {upsert.isPending
                ? t("connections.verifying")
                : connected
                  ? t("connections.replaceToken")
                  : t("connections.saveAndVerify")}
            </Button>
          </div>
        </form>
      </CardContent>
      {dialog}
    </Card>
  );
}
