"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import {
  ExternalLinkIcon, KeyRoundIcon, RefreshCwIcon, TrashIcon,
} from "lucide-react";

import { api, type ConnectionStatus, type ConnectionVerifyResult } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { formatDateTime } from "@/lib/format";
import { useReturnFocus } from "@/lib/return-focus";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { useConfirm } from "@/components/ui/confirm-dialog";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { useWebhookSetups } from "@/components/webhook-setup";
import { missingLabels } from "@/components/token-scopes";
import { cn } from "@/lib/utils";

import { Disclosure, Field, FULL_SCREEN_ON_PHONE } from "./field";
import { ProviderRow, RowMenu } from "./provider-row";
import { ScopesDisclosure } from "./scopes-disclosure";
import { useRowState } from "./use-connection-check";
import { ErrorDetails, verifyErrorSentence } from "./verify-error";

export type CodeHost = "github" | "gitlab" | "bitbucket";

// `name`, `color` and `tokenUrl` are literal (brand / technical) values.
// `scopes` and `steps` hold i18n keys resolved through t() at render time.
// LLM provider keys are managed in /settings/llm — only git providers here.
const PROVIDER_INFO: Record<CodeHost, {
  name: string;
  color: string;
  tokenUrl: string;
  /** What a token looks like, so the field is not the same for every host. */
  placeholder: string;
  steps: string[];
  // Several ways to make the token, each with its own title and steps
  // (GitLab: a legacy token or a fine-grained one). Shown instead of `steps`.
  variants?: { title: string; steps: string[] }[];
}> = {
  github: {
    name: "GitHub",
    color: "bg-[var(--color-provider-github)] text-[var(--color-provider-foreground)]",
    tokenUrl: "https://github.com/settings/tokens?type=beta",
    placeholder: "github_pat_…",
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
    placeholder: "glpat-…",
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
    placeholder: "ATATT…",
    steps: [
      "connections.bitbucket.step1",
      "connections.bitbucket.step2",
      "connections.bitbucket.step3",
      "connections.bitbucket.step4",
      "connections.bitbucket.step5",
    ],
  },
};

export function CodeHostRow({
  provider,
  current,
  primary,
  onUpdated,
  onSetUpWebhook,
}: {
  provider: CodeHost;
  current: ConnectionStatus | undefined;
  /** This row's Connect is the page's one accent-filled button. */
  primary: boolean;
  onUpdated: () => void;
  onSetUpWebhook: (provider: CodeHost) => void;
}) {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const info = PROVIDER_INFO[provider];
  const connected = Boolean(current?.connected);
  const { check, state } = useRowState(provider, current);
  const [open, setOpen] = useState(false);
  const focus = useReturnFocus(open);
  // A failed Verify is shown on the row, not toasted; this says it aloud.
  const [said, setSaid] = useState("");
  const webhooks = useWebhookSetups();
  const webhook = (webhooks.data ?? []).find((w) => w.provider === provider);

  const gitlabUrl =
    provider === "gitlab" ? String(current?.metadata?.gitlab_base_url ?? "") : "";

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
    onMutate: () => setSaid(""),
    onSuccess: (res) => {
      qc.setQueryData(["connection-check", provider, current?.updated_at ?? null], res);
      if (!res.ok) setSaid(verifyErrorSentence(t, info.name, res.error));
      if (res.ok && res.missing_scopes?.length) {
        toast.warning(
          t("connections.scopesMissingToast", {
            name: info.name,
            scopes: missingLabels(res.missing_scopes),
          }),
        );
        return;
      }
      // A failure is not toasted: the row says it, once, next to the provider.
      if (res.ok) {
        toast.success(
          t("connections.tokenStillWorks", {
            name: info.name,
            status: res.username ?? t("connections.ok"),
          }),
        );
      }
    },
  });

  const account =
    (current?.metadata?.username as string | undefined) || current?.account_label || "—";
  const detail = !connected ? (
    t(`connections.hostDesc.${provider}`)
  ) : state.failed ? (
    <>
      {state.error}
      <ErrorDetails raw={state.raw} />
    </>
  ) : (
    <>
      {t("connections.savedAsShort", { account, updated: formatDateTime(current?.updated_at) })}
      {gitlabUrl && <span className="font-mono"> · {gitlabUrl}</span>}
    </>
  );

  const webhookLine = connected && webhooks.isError ? (
    <span className="inline-flex flex-wrap items-center gap-x-2">
      {t("connections.webhookFailed")}
      <Button variant="link" size="xs" onClick={() => webhooks.refetch()}>
        {t("common.retry")}
      </Button>
    </span>
  ) : connected && webhook ? (
    <span className="inline-flex flex-wrap items-center gap-x-2">
      {webhook.configured ? t("connections.webhookSet") : t("connections.webhookNotSet")}
      <Button
        variant="link"
        size="xs"
        onClick={() => onSetUpWebhook(provider)}
        aria-label={`${webhook.configured ? t("connections.webhookManage") : t("connections.webhookSetUp")}: ${info.name}`}
      >
        {webhook.configured ? t("connections.webhookManage") : t("connections.webhookSetUp")} ›
      </Button>
    </span>
  ) : undefined;

  return (
    <>
      <ProviderRow
        tour={`connection-provider:${provider}`}
        mark={info.name.slice(0, 1)}
        markClassName={info.color}
        name={info.name}
        status={state.status}
        statusLabel={state.label}
        detail={detail}
        extra={webhookLine}
        announce={said}
        action={
          <>
            {!connected && (
              <Button
                variant={primary ? "default" : "outline"}
                // Three rows each have a Connect: the name says which.
                aria-label={`${t("connections.connect")}: ${info.name}`}
                onClick={() => setOpen(true)}
              >
                {t("connections.connect")}
              </Button>
            )}
            {connected && state.failed && (
              <Button
                variant="outline"
                aria-label={`${t("connections.replaceToken")}: ${info.name}`}
                onClick={() => setOpen(true)}
              >
                {t("connections.replaceToken")}
              </Button>
            )}
            {connected && (
              <RowMenu
                label={t("connections.menuLabel", { name: info.name })}
                items={[
                  {
                    label: verify.isPending || check.isFetching
                      ? t("connections.verifying")
                      : t("connections.verify"),
                    icon: <RefreshCwIcon />,
                    disabled: verify.isPending,
                    onSelect: () => verify.mutate(),
                  },
                  {
                    label: t("connections.replaceToken"),
                    icon: <KeyRoundIcon />,
                    onSelect: (trigger) => {
                      focus.remember(trigger);
                      setOpen(true);
                    },
                  },
                  {
                    label: t("connections.remove"),
                    icon: <TrashIcon />,
                    danger: true,
                    onSelect: async () => {
                      const ok = await confirm({
                        title: t("connections.disconnectConfirm", { name: info.name }),
                        confirmLabel: t("common.remove"),
                        danger: true,
                      });
                      if (ok) remove.mutate();
                    },
                  },
                ]}
              />
            )}
          </>
        }
      />
      <ConnectDialog
        provider={provider}
        current={current}
        open={open}
        onOpenChange={setOpen}
        onCloseAutoFocus={focus.onCloseAutoFocus}
        checked={check.data}
        // The refetch changes updated_at, which gives the row's check a new key and a fresh verify.
        onSaved={() => onUpdated()}
      />
      {dialog}
    </>
  );
}

function ConnectDialog({
  provider,
  current,
  open,
  onOpenChange,
  onCloseAutoFocus,
  checked,
  onSaved,
}: {
  provider: CodeHost;
  current: ConnectionStatus | undefined;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Gives focus back to what opened the dialog. */
  onCloseAutoFocus: (event: Event) => void;
  /** The row's last check of the saved token (from Verify or on load). */
  checked?: ConnectionVerifyResult;
  onSaved: (res: ConnectionVerifyResult) => void;
}) {
  const t = useT();
  const info = PROVIDER_INFO[provider];
  const connected = Boolean(current?.connected);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className={cn("sm:max-w-lg", FULL_SCREEN_ON_PHONE)}
        onCloseAutoFocus={onCloseAutoFocus}
      >
        {/* The body unmounts with the dialog, so a reopened dialog starts clean. */}
        <ConnectForm
          provider={provider}
          current={current}
          checked={checked}
          onOpenChange={onOpenChange}
          onSaved={onSaved}
          title={
            connected
              ? t("connections.replaceTitle", { name: info.name })
              : t("connections.connectTitle", { name: info.name })
          }
        />
      </DialogContent>
    </Dialog>
  );
}

function ConnectForm({
  provider,
  current,
  checked,
  onOpenChange,
  onSaved,
  title,
}: {
  provider: CodeHost;
  current: ConnectionStatus | undefined;
  checked?: ConnectionVerifyResult;
  onOpenChange: (open: boolean) => void;
  onSaved: (res: ConnectionVerifyResult) => void;
  title: string;
}) {
  const token = useToken();
  const t = useT();
  const info = PROVIDER_INFO[provider];
  const connected = Boolean(current?.connected);
  // An error the server returned for the last save, shown under the token —
  // a toast disappears before anyone has read "resolves to a private address".
  // The raw text is kept for "Show details"; the sentence under the field is derived from it.
  const [formError, setFormError] = useState<string | null>(null);
  const [urlError, setUrlError] = useState<string | null>(null);
  // What the last save found; before it, what the saved connection recorded.
  const [lastResult, setLastResult] = useState<ConnectionVerifyResult | null>(null);
  const meta = current?.metadata ?? {};
  const asKeys = (v: unknown): string[] => (Array.isArray(v) ? v.map(String) : []);
  // The newest finding wins: this dialog's save, then the row's Verify, then what was saved.
  const found = lastResult ?? (checked?.ok ? checked : null);
  const scopeKind = found?.token_kind ?? (meta.token_kind as string | undefined);
  const scopeMissing = found
    ? { required: found.missing_scopes, optional: found.missing_optional_scopes }
    : { required: asKeys(meta.missing_scopes), optional: asKeys(meta.missing_optional_scopes) };
  const scopesChecked = found
    ? found.scopes_checked
    : typeof meta.scopes_checked === "boolean" ? meta.scopes_checked : undefined;
  const missingFound = (found?.missing_scopes?.length ?? 0) > 0;
  const missingNow = (lastResult?.missing_scopes?.length ?? 0) > 0;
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
      setFormError(res.ok ? null : (res.error ?? ""));
      if (res.ok) setLastResult(res);
      if (res.ok && res.missing_scopes?.length) {
        toast.warning(
          t("connections.scopesMissingToast", {
            name: info.name,
            scopes: missingLabels(res.missing_scopes),
          }),
        );
        onSaved(res);
      } else if (res.ok) {
        toast.success(
          res.username
            ? t("connections.connectedAs", { name: info.name, username: res.username })
            : t("connections.connectedToast", { name: info.name }),
        );
        onSaved(res);
        onOpenChange(false);
      }
      // A refusal is shown once, under the token field: no toast repeats it.
    },
    onError: (err: Error) => toast.error(err.message),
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
      setUrlError(t("connections.gitlab.urlInvalid"));
      return;
    }
    setUrlError(null);
    setFormError(null);
    upsert.mutate({
      token: tok,
      email: provider === "bitbucket" ? String(fd.get("email") || "").trim() : undefined,
      workspace: provider === "bitbucket" ? String(fd.get("workspace") || "").trim() : undefined,
      base_url: provider === "gitlab" ? baseUrl : undefined,
    });
  };

  const formId = `${provider}-connect-form`;
  return (
    <>
        <DialogHeader className="pr-8">
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{t(`connections.hostDesc.${provider}`)}</DialogDescription>
        </DialogHeader>

        <form id={formId} method="post" onSubmit={onSubmit} className="grid gap-4">
          {provider === "bitbucket" && (
            <>
              <Field id="bitbucket-email" label={t("connections.atlassianEmail")}>
                <Input
                  id="bitbucket-email"
                  name="email"
                  type="email"
                  placeholder={t("connections.emailPlaceholder")}
                  defaultValue={(current?.metadata?.atlassian_email as string) || ""}
                  required
                />
              </Field>
              <Field id="bitbucket-ws" label={t("connections.workspaceSlug")}>
                <Input
                  id="bitbucket-ws"
                  name="workspace"
                  type="text"
                  placeholder={t("connections.workspacePlaceholder")}
                  defaultValue={(current?.metadata?.bitbucket_workspace as string) || ""}
                  required
                />
              </Field>
            </>
          )}
          {provider === "gitlab" && (
            <Field
              id="gitlab-url"
              label={t("connections.gitlab.urlLabel")}
              hint={t("connections.gitlab.urlHelp")}
              error={urlError}
            >
              <Input
                id="gitlab-url"
                name="base_url"
                type="url"
                inputMode="url"
                placeholder="https://gitlab.com"
                defaultValue={gitlabUrl}
                autoComplete="off"
                aria-describedby={urlError ? "gitlab-url-hint gitlab-url-error" : "gitlab-url-hint"}
                aria-invalid={urlError ? true : undefined}
              />
            </Field>
          )}
          <Field id={`${provider}-token`} label={t("connections.tokenLabel")}
            error={formError === null ? null : verifyErrorSentence(t, info.name, formError)}>
            <Input
              id={`${provider}-token`}
              name="token"
              type="password"
              placeholder={connected ? t("connections.replaceTokenPlaceholder") : info.placeholder}
              autoComplete="off"
              aria-describedby={formError === null ? undefined : `${provider}-token-error`}
              aria-invalid={formError !== null ? true : undefined}
              required
            />
          </Field>
          {formError && <ErrorDetails raw={formError} />}
        </form>

        {missingNow && (
          <Callout tone="warning">
            {t("connections.scopesMissingToast", {
              name: info.name,
              scopes: missingLabels(lastResult?.missing_scopes),
            })}
          </Callout>
        )}

        <div className="space-y-2">
          <ScopesDisclosure
            provider={provider}
            kind={scopeKind}
            missing={scopeMissing}
            scopesChecked={scopesChecked}
            open={missingNow || missingFound || (!!formError && (scopeMissing.required?.length ?? 0) > 0)}
          />
          <Disclosure summary={t("connections.howToCreate")}>
            <div className="space-y-3 text-sm text-[var(--color-muted-foreground)]">
              {(info.variants ?? [{ title: "", steps: info.steps }]).map((v) => (
                <div key={v.title || "steps"} className="space-y-1">
                  {v.title && (
                    <p className="font-medium text-[var(--color-foreground)]">{t(v.title)}</p>
                  )}
                  <ol className="list-decimal space-y-1 pl-5">
                    {v.steps.map((s) => (
                      <li key={s}>{t(s)}</li>
                    ))}
                  </ol>
                </div>
              ))}
              {provider === "github" && <p>{t("connections.github.classic")}</p>}
              {provider === "gitlab" && <p>{t("connections.gitlab.selfHosted")}</p>}
            </div>
          </Disclosure>
          <a
            href={tokenUrl}
            target="_blank"
            rel="noreferrer"
            className="inline-flex min-h-9 items-center gap-1 rounded text-sm text-[var(--color-primary)] hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
          >
            {t("connections.openTokenPage")} <ExternalLinkIcon className="size-3.5" aria-hidden />
          </a>
        </div>

        <DialogFooter>
          <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
            {missingNow ? t("connections.close") : t("common.cancel")}
          </Button>
          <Button type="submit" form={formId} loading={upsert.isPending}>
            {upsert.isPending ? t("connections.verifying") : t("connections.verifyAndSave")}
          </Button>
        </DialogFooter>
    </>
  );
}
