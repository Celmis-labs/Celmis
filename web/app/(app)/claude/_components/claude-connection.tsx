// Page-local: no shared component for this yet.
"use client";

/**
 * The Claude account connection, kept working in place.
 *
 * It is a SOURCE block of this page: the workspace key is going to Models and
 * providers and the personal token to the Account page, and until those pages
 * have it this section stays here, below the list, with a link to where it is
 * going. Behaviour is unchanged: personal and workspace slots, the terms
 * acknowledgement for a subscription token, disconnect, the help dialog.
 */

import Link from "next/link";
import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";
import { PlusIcon } from "lucide-react";

import { claudeApi, ApiError, SUBSCRIPTION_TERMS_CODE, type ClaudeConnectionStatus } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { FormDialog } from "@/components/ui/form-dialog";
import { HelpButton } from "@/components/ui/help-button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { StatusPill } from "@/components/ui/status";

import {
  connectFormState, DEFAULT_CONNECT_SCOPE, type ConnectScope,
} from "./claude-connection-logic";

export function ClaudeConnection({
  status, onChanged, open, onOpenChange,
}: {
  status?: ClaudeConnectionStatus;
  onChanged: () => void;
  /** The connect dialog, controlled by the page so its empty state can open it. */
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useT();
  const token = useToken();
  const [helpOpen, setHelpOpen] = useState(false);
  const [scope, setScope] = useState<ConnectScope>(DEFAULT_CONNECT_SCOPE);
  const [oat, setOat] = useState("");
  const [acknowledged, setAcknowledged] = useState(false);
  // Set when the server refused for want of the acknowledgement, so the
  // checkbox appears even if the prefix test below ever disagrees with the
  // server's `credential_kind`.
  const [serverAsked, setServerAsked] = useState(false);
  // A subscription token goes to the personal slot only past a named risk
  // (src/api/routers/claude_code.py SUBSCRIPTION_TERMS), and never to the
  // shared slot; a key needs none. See claude-connection-logic.ts.
  const { needsAck, workspaceRefusesToken, canSave } = connectFormState({
    scope, token: oat, acknowledged, serverAsked,
  });
  // An acknowledgement is for the token on screen; a new token, scope or
  // dialog asks again.
  const resetAck = () => { setAcknowledged(false); setServerAsked(false); };
  const changeOat = (v: string) => { setOat(v); resetAck(); };
  // A dialog opened again starts over: no token, no acknowledgement, and the
  // default scope rather than the one picked last time.
  const resetForm = () => { setOat(""); setScope(DEFAULT_CONNECT_SCOPE); resetAck(); };
  const changeOpen = (v: boolean) => { onOpenChange(v); if (!v) resetForm(); };

  const connect = useMutation({
    mutationFn: () => claudeApi.connect(token!, oat.trim(), scope, acknowledged),
    onSuccess: () => {
      toast.success(t("claude.connected"));
      onOpenChange(false);
      resetForm();
      onChanged();
    },
    onError: (e) => {
      const detail = e instanceof ApiError && e.status === 422
        ? (e.body as { detail?: { code?: string } } | null)?.detail : undefined;
      if (detail?.code === SUBSCRIPTION_TERMS_CODE) {
        setServerAsked(true);
        return;
      }
      toast.error((e as Error).message);
    },
  });
  const disconnect = useMutation({
    mutationFn: (s: "personal" | "workspace") => claudeApi.disconnect(token!, s),
    onSuccess: onChanged,
    onError: (e) => toast.error((e as Error).message),
  });

  return (
    <section
      data-tour="claude-connect"
      aria-labelledby="claude-account-title"
      className="space-y-4 rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] p-4 sm:p-5"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <h2 id="claude-account-title" className="flex items-center gap-2 text-base font-semibold tracking-tight">
            {t("claude.connectionTitle")}
            <HelpButton onClick={() => setHelpOpen(true)} aria-label={t("claude.helpTitle")} />
          </h2>
          <p className="text-sm text-[var(--color-muted-foreground)]">{t("claude.connectionDesc")}</p>
        </div>
        <Button type="button" variant="outline" size="sm" className="shrink-0" onClick={() => onOpenChange(true)}>
          <PlusIcon aria-hidden /> {t("claude.connectButton")}
        </Button>
      </div>

      <div className="divide-y divide-[var(--color-border)]">
        <ConnectionRow
          label={t("claude.personalToken")}
          connected={Boolean(status?.personal)}
          onDisconnect={() => disconnect.mutate("personal")}
        />
        {status?.personal_kind === "oauth" && (
          <div className="py-3">
            <Callout tone="warning" variant="soft">{t("claude.subscriptionStoredWarning")}</Callout>
          </div>
        )}
        <ConnectionRow
          label={t("claude.workspaceToken")}
          hint={status?.workspace_saved_by ? t("claude.savedBy", { email: status.workspace_saved_by }) : undefined}
          connected={Boolean(status?.workspace)}
          onDisconnect={() => disconnect.mutate("workspace")}
        />
      </div>

      {/* The block is moving: say where. */}
      <p className="text-sm text-[var(--color-muted-foreground)]">
        {t("claude.connection.moving")}{" "}
        <Link href="/settings/llm" className="font-medium text-[var(--color-primary)] underline underline-offset-2">
          {t("claude.connection.movingLink")}
        </Link>
      </p>

      <Dialog open={helpOpen} onOpenChange={setHelpOpen}>
        <DialogContent className="max-h-[85vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{t("claude.helpTitle")}</DialogTitle>
            <DialogDescription>{t("claude.helpIntro")}</DialogDescription>
          </DialogHeader>
          <div className="space-y-4 text-sm">
            {(["helpReq", "helpStep1", "helpStep2", "helpStep3", "helpSecurity", "helpUse"] as const).map((k) => (
              <div key={k}>
                <div className="mb-1 font-medium">{t(`claude.${k}`)}</div>
                <p className="text-dense text-[var(--color-muted-foreground)]">{t(`claude.${k}Body`)}</p>
              </div>
            ))}
          </div>
        </DialogContent>
      </Dialog>

      <FormDialog
        open={open}
        onOpenChange={changeOpen}
        title={t("claude.connectTitle")}
        description={t("claude.connectHowTo")}
        submitLabel={t("claude.saveToken")}
        submitting={connect.isPending}
        submitDisabled={!canSave}
        onSubmit={() => connect.mutate()}
      >
        <Field label={t("claude.connection.scope")}>
          {(p) => (
            <Select
              id={p.id}
              value={scope}
              onChange={(v) => { setScope(v as ConnectScope); resetAck(); }}
              className="w-full"
              options={[
                { value: "personal", label: t("claude.scopePersonal") },
                { value: "workspace", label: t("claude.scopeWorkspace") },
              ]}
            />
          )}
        </Field>
        {/* Once a subscription token is pasted for the shared slot the same
            words move under the field, as the reason Save is off. */}
        {scope === "workspace" && !workspaceRefusesToken && (
          <Callout tone="warning" variant="soft">{t("claude.workspaceWarning")}</Callout>
        )}
        <Field
          label={t("claude.connection.key")}
          error={workspaceRefusesToken ? t("claude.workspaceWarning") : undefined}
        >
          {(p) => (
            <Input
              {...p}
              type="password"
              autoComplete="off"
              placeholder="sk-ant-api…"
              value={oat}
              onChange={(e) => changeOat(e.target.value)}
            />
          )}
        </Field>
        {needsAck && (
          <Callout tone="warning" variant="soft">
            <p>{t("claude.subscriptionTermsWarning")}</p>
            <label className="mt-2 flex items-start gap-2">
              <Checkbox
                checked={acknowledged}
                onChange={(e) => setAcknowledged(e.target.checked)}
              />
              <span>{t("claude.subscriptionTermsAccept")}</span>
            </label>
          </Callout>
        )}
      </FormDialog>
    </section>
  );
}

function ConnectionRow({
  label, hint, connected, onDisconnect,
}: {
  label: string; hint?: string; connected: boolean; onDisconnect: () => void;
}) {
  const t = useT();
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 py-3">
      <div className="min-w-0">
        <div className="text-sm font-medium">{label}</div>
        {hint && <div className="text-dense text-[var(--color-muted-foreground)]">{hint}</div>}
      </div>
      <div className="flex items-center gap-2">
        <StatusPill
          status={connected ? "success" : "skipped"}
          label={connected ? t("claude.connection.on") : t("claude.connection.off")}
          icon
        />
        {connected && (
          <Button variant="ghost" size="sm" aria-label={`${t("claude.disconnect")}: ${label}`} onClick={onDisconnect}>
            {t("claude.disconnect")}
          </Button>
        )}
      </div>
    </div>
  );
}
