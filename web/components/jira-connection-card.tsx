"use client";

/**
 * The Jira connection: the site, the Atlassian account and an API token, saved
 * only after the server verified them against the site (PUT /api/connections/
 * jira). The token can be copied server-side from the Bitbucket connection, so
 * it never travels through the browser twice. Below the form, an admin can
 * preview a task the way a review reads it — the curated fields and the exact
 * text handed to the model.
 */

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import {
  EyeIcon, ExternalLinkIcon, KeyRoundIcon, RefreshCwIcon, TrashIcon,
} from "lucide-react";

import {
  api, type ConnectionStatus, type ConnectionVerifyResult, type TaskPreview,
} from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { useReturnFocus } from "@/lib/return-focus";
import { useToken } from "@/lib/use-token";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Checkbox } from "@/components/ui/checkbox";
import { useConfirm } from "@/components/ui/confirm-dialog";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";
import { Field, FULL_SCREEN_ON_PHONE } from "@/app/(app)/connections/_components/field";
import { ProviderRow, RowMenu } from "@/app/(app)/connections/_components/provider-row";
import { SidePanel } from "@/app/(app)/connections/_components/side-panel";
import { useRowState } from "@/app/(app)/connections/_components/use-connection-check";
import { ErrorDetails, verifyErrorSentence } from "@/app/(app)/connections/_components/verify-error";

const KEY_RE = /^[A-Z][A-Z0-9_]{1,9}-\d{1,9}$/;

export function JiraConnectionCard({
  current,
  bitbucket,
  onUpdated,
}: {
  current: ConnectionStatus | undefined;
  /** The Bitbucket connection, to offer reusing its email and token. */
  bitbucket: ConnectionStatus | undefined;
  onUpdated: () => void;
}) {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const connected = Boolean(current?.connected);
  const { check, state } = useRowState("jira", current);
  const [open, setOpen] = useState(false);
  const focus = useReturnFocus(open);
  const [previewOpen, setPreviewOpen] = useState(false);
  // A failed Verify is shown on the row, not toasted; this says it aloud.
  const [said, setSaid] = useState("");
  const siteUrl = String(current?.metadata?.jira_base_url ?? "");

  const remove = useMutation({
    mutationFn: async () => api<void>("/api/connections/jira", { method: "DELETE", token }),
    onSuccess: () => {
      toast.success(t("connections.disconnectedToast", { name: "Jira" }));
      onUpdated();
    },
  });

  const verify = useMutation({
    mutationFn: async () =>
      api<ConnectionVerifyResult>("/api/connections/jira/verify", { method: "POST", token }),
    onMutate: () => setSaid(""),
    onSuccess: (res) => {
      qc.setQueryData(["connection-check", "jira", current?.updated_at ?? null], res);
      if (!res.ok) setSaid(verifyErrorSentence(t, "Jira", res.error));
      // A failure is not toasted: the row says it, once, next to the provider.
      if (res.ok) {
        toast.success(t("connections.tokenStillWorks", {
          name: "Jira", status: res.username ?? t("connections.ok"),
        }));
      }
    },
  });

  const detail = !connected ? (
    t("connections.jira.rowDesc")
  ) : state.failed ? (
    <>
      {state.error}
      <ErrorDetails raw={state.raw} />
    </>
  ) : (
    <>
      {t("connections.savedAsShort", {
        account: (current?.metadata?.username as string | undefined) || "—",
        updated: formatDateTime(current?.updated_at),
      })}
      {siteUrl && <span className="font-mono"> · {siteUrl}</span>}
    </>
  );

  return (
    <>
      <ProviderRow
        tour="connection-provider:jira"
        mark="J"
        markClassName="bg-[var(--color-provider-jira)] text-[var(--color-provider-foreground)]"
        name="Jira"
        status={state.status}
        statusLabel={state.label}
        detail={detail}
        announce={said}
        action={
          <>
            {!connected && (
              <Button
                variant="outline"
                aria-label={`${t("connections.connect")}: Jira`}
                onClick={() => setOpen(true)}
              >
                {t("connections.connect")}
              </Button>
            )}
            {connected && state.failed && (
              <Button
                variant="outline"
                aria-label={`${t("connections.replaceToken")}: Jira`}
                onClick={() => setOpen(true)}
              >
                {t("connections.replaceToken")}
              </Button>
            )}
            {connected && (
              <RowMenu
                label={t("connections.menuLabel", { name: "Jira" })}
                items={[
                  {
                    label: t("connections.jira.previewAction"),
                    icon: <EyeIcon />,
                    onSelect: () => setPreviewOpen(true),
                  },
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
                        title: t("connections.disconnectConfirm", { name: "Jira" }),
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
      <JiraDialog
        current={current}
        bitbucket={bitbucket}
        open={open}
        onOpenChange={setOpen}
        onCloseAutoFocus={focus.onCloseAutoFocus}
        onSaved={() => {
          onUpdated();
          setOpen(false);
        }}
      />
      <SidePanel
        open={previewOpen}
        onOpenChange={setPreviewOpen}
        title={t("connections.jira.previewTitle")}
        description={t("connections.jira.previewHint")}
      >
        <TaskPreviewPanel />
      </SidePanel>
      {dialog}
    </>
  );
}

function JiraDialog({
  current,
  bitbucket,
  open,
  onOpenChange,
  onCloseAutoFocus,
  onSaved,
}: {
  current: ConnectionStatus | undefined;
  bitbucket: ConnectionStatus | undefined;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Gives focus back to what opened the dialog. */
  onCloseAutoFocus: (event: Event) => void;
  onSaved: () => void;
}) {
  const token = useToken();
  const t = useT();
  const connected = Boolean(current?.connected);
  const [formError, setFormError] = useState<string | null>(null);
  const [siteError, setSiteError] = useState<string | null>(null);
  const [reuse, setReuse] = useState(false);
  const canReuse = Boolean(bitbucket?.connected && bitbucket.metadata?.atlassian_email);
  const siteUrl = String(current?.metadata?.jira_base_url ?? "");

  const upsert = useMutation({
    mutationFn: async (form: { token: string; email: string; base_url: string; reuse: boolean }) =>
      api<ConnectionVerifyResult>("/api/connections/jira", {
        method: "PUT",
        token,
        json: {
          provider: "jira",
          token: form.reuse ? "" : form.token,
          email: form.reuse ? undefined : form.email,
          base_url: form.base_url,
          reuse_bitbucket: form.reuse,
        },
      }),
    onSuccess: (res) => {
      setFormError(res.ok ? null : (res.error ?? ""));
      if (res.ok) {
        toast.success(
          res.username
            ? t("connections.connectedAs", { name: "Jira", username: res.username })
            : t("connections.connectedToast", { name: "Jira" }),
        );
        onSaved();
      }
    },
    onError: (err: Error) => setFormError(err.message),
  });

  const onSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    const baseUrl = String(fd.get("base_url") || "").trim();
    // The server decides (https, an Atlassian Cloud site or an allowed host);
    // this only catches the obvious slip before a token is sent anywhere.
    if (!/^https:\/\/[^/?#\s]+/i.test(baseUrl)) {
      setSiteError(t("connections.jira.siteInvalid"));
      return;
    }
    setSiteError(null);
    const tok = String(fd.get("token") || "").trim();
    const email = String(fd.get("email") || "").trim();
    if (!reuse && (!tok || !email)) return;
    setFormError(null);
    upsert.mutate({ token: tok, email, base_url: baseUrl, reuse });
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className={cn("sm:max-w-lg", FULL_SCREEN_ON_PHONE)}
        onCloseAutoFocus={onCloseAutoFocus}
      >
        <DialogHeader className="pr-8">
          <DialogTitle>
            {connected
              ? t("connections.replaceTitle", { name: "Jira" })
              : t("connections.connectTitle", { name: "Jira" })}
          </DialogTitle>
          <DialogDescription>{t("connections.jira.desc")}</DialogDescription>
        </DialogHeader>

        <Callout tone="info">{t("connections.jira.llmNotice")}</Callout>

        <form id="jira-connect-form" method="post" onSubmit={onSubmit} className="grid gap-4">
          <Field
            id="jira-url"
            label={t("connections.jira.siteLabel")}
            hint={t("connections.jira.siteHelp")}
            error={siteError}
          >
            <Input
              id="jira-url"
              name="base_url"
              type="url"
              inputMode="url"
              placeholder="https://your-company.atlassian.net"
              defaultValue={siteUrl}
              autoComplete="off"
              aria-describedby={siteError ? "jira-url-hint jira-url-error" : "jira-url-hint"}
              aria-invalid={siteError ? true : undefined}
              required
            />
          </Field>
          {canReuse && (
            <label className="flex min-h-9 items-start gap-2 text-sm">
              <Checkbox
                className="mt-0.5"
                checked={reuse}
                onChange={(e) => setReuse(e.target.checked)}
              />
              <span>
                {t("connections.jira.reuse")}
                <span className="block text-xs text-[var(--color-muted-foreground)]">
                  {t("connections.jira.reuseHelp")}
                </span>
              </span>
            </label>
          )}
          {!reuse && (
            <>
              <Field id="jira-email" label={t("connections.jira.emailLabel")}>
                <Input
                  id="jira-email"
                  name="email"
                  type="email"
                  placeholder={t("connections.emailPlaceholder")}
                  defaultValue={(current?.metadata?.atlassian_email as string) || ""}
                  autoComplete="off"
                  required
                />
              </Field>
              <Field
                id="jira-token"
                label={t("connections.jira.tokenLabel")}
                hint={t("connections.jira.tokenHelp")}
                error={formError === null ? null : verifyErrorSentence(t, "Jira", formError)}
              >
                <Input
                  id="jira-token"
                  name="token"
                  type="password"
                  placeholder={connected ? t("connections.replaceTokenPlaceholder") : "ATATT…"}
                  autoComplete="off"
                  aria-describedby={formError === null ? "jira-token-hint" : "jira-token-hint jira-token-error"}
                  aria-invalid={formError !== null ? true : undefined}
                  required
                />
              </Field>
            </>
          )}
          {reuse && formError && (
            <p role="alert" className="text-sm text-[var(--color-destructive)]">
              {verifyErrorSentence(t, "Jira", formError)}
            </p>
          )}
          {formError && <ErrorDetails raw={formError} />}
        </form>

        <a
          href="https://id.atlassian.com/manage-profile/security/api-tokens"
          target="_blank"
          rel="noreferrer"
          className="inline-flex min-h-9 items-center gap-1 self-start rounded text-sm text-[var(--color-primary)] hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
        >
          {t("connections.openTokenPage")} <ExternalLinkIcon className="size-3.5" aria-hidden />
        </a>

        <DialogFooter>
          <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" form="jira-connect-form" loading={upsert.isPending}>
            {upsert.isPending ? t("connections.verifying") : t("connections.verifyAndSave")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** One task, as a review would read it. Read fresh — the cache is bypassed. */
function TaskPreviewPanel() {
  const token = useToken();
  const t = useT();
  const [key, setKey] = useState("");
  const [error, setError] = useState<string | null>(null);
  const preview = useMutation({
    mutationFn: async (issueKey: string) =>
      api<TaskPreview>(`/api/task-context/issue/${encodeURIComponent(issueKey)}`, { token }),
    onSuccess: () => setError(null),
    onError: (err: Error) => setError(err.message),
  });
  const data = preview.data;
  return (
    <section className="space-y-3">
      <form
        className="flex items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          const k = key.trim().toUpperCase();
          if (!KEY_RE.test(k)) {
            setError(t("connections.jira.keyInvalid"));
            return;
          }
          setError(null);
          preview.mutate(k);
        }}
      >
        <div className="grow">
          <Label htmlFor="jira-preview-key">{t("connections.jira.previewKey")}</Label>
          <Input
            id="jira-preview-key"
            value={key}
            placeholder="PROJ-6066"
            className="max-w-xs font-mono uppercase"
            spellCheck={false}
            autoComplete="off"
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? "jira-preview-error" : undefined}
            onChange={(e) => setKey(e.target.value)}
          />
        </div>
        <Button type="submit" variant="outline" disabled={preview.isPending}>
          {preview.isPending ? t("connections.jira.previewing") : t("connections.jira.previewButton")}
        </Button>
      </form>
      {error && <p id="jira-preview-error" role="alert" className="text-sm text-[var(--color-destructive)]">{error}</p>}
      {/* The task arrives below the form without moving focus: say which. */}
      <p role="status" className="sr-only">{data ? `${data.key} ${data.summary}` : ""}</p>
      {data && (
        <div className="space-y-3 text-sm">
          <div>
            <a href={data.url} target="_blank" rel="noreferrer" className="font-mono text-[var(--color-primary)] hover:underline">
              {data.key}
            </a>{" "}
            <span className="font-medium">{data.summary}</span>
            <p className="text-xs text-[var(--color-muted-foreground)]">
              {[data.issue_type, data.status, data.priority].filter(Boolean).join(" · ")}
            </p>
          </div>
          <div>
            <h4 className="text-xs font-semibold uppercase tracking-wide text-[var(--color-muted-foreground)]">
              {t("connections.jira.criteria")}
              {data.criteria.length > 0 && data.criteria_source !== "none" && (
                <span className="ml-1 font-normal normal-case">
                  ({t(`connections.jira.criteriaFrom.${data.criteria_source}`)})
                </span>
              )}
            </h4>
            {data.criteria.length === 0 ? (
              <p className="text-xs text-[var(--color-muted-foreground)]">{t("connections.jira.criteriaNone")}</p>
            ) : (
              <ul className="mt-1 space-y-1">
                {data.criteria.map((c) => (
                  <li key={c.id} className="flex gap-2">
                    <span className="font-mono text-xs text-[var(--color-muted-foreground)]">{c.id}</span>
                    <span>{c.text}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
          {data.truncated && (
            <p className="text-xs text-[var(--color-muted-foreground)]">{t("connections.jira.truncated")}</p>
          )}
          <details>
            <summary className="cursor-pointer text-xs font-medium">{t("connections.jira.sentToModel")}</summary>
            {/* Focusable, so a keyboard can scroll it. */}
            <pre
              tabIndex={0}
              role="region"
              aria-label={t("connections.jira.sentToModel")}
              className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap rounded-md bg-[var(--color-secondary)] p-3 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
            >
              {data.llm_text}
            </pre>
          </details>
        </div>
      )}
    </section>
  );
}
