"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { KeyRoundIcon, MoreHorizontalIcon, PlusIcon, ServerIcon } from "lucide-react";

import { llmApi, type LLMConfig, type TestConnectionResult } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { useConfirm } from "@/components/ui/confirm-dialog";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { StatusPill } from "@/components/ui/status";

import { LITELLM, PROVIDERS, keyTail } from "./providers";
import { SecretField } from "./secret-field";
import { TestResultPanel, type TestOutcome } from "./test-result-panel";

/** What the key dialog is for: one of the six hosted providers, or the proxy. */
type Target = { kind: "provider"; id: string } | { kind: "proxy" } | { kind: "choose" };

export function ProvidersTab({
  config, isAdmin, onSaved,
}: { config: LLMConfig; isAdmin: boolean; onSaved: () => void }) {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  const { confirm, dialog: confirmDialog } = useConfirm();
  const [target, setTarget] = useState<Target | null>(null);
  const [savedModels, setSavedModels] = useState<string[] | null>(null);

  const statusOf = (p: string) => config.provider_keys.find((k) => k.provider === p);
  const proxy = config.litellm;

  // The live model count for a saved proxy: the same list the model
  // dropdowns are fed from.
  const models = useQuery({
    queryKey: ["provider-models", LITELLM, proxy?.connected ?? false, proxy?.fingerprint ?? ""],
    queryFn: () => llmApi.providerModels(token!, LITELLM),
    enabled: !!token && Boolean(proxy?.connected) && savedModels === null,
    staleTime: 5 * 60_000,
  });
  const modelCount = savedModels !== null
    ? savedModels.length
    : models.data ? models.data.generation.length + models.data.embedding.length : null;

  const test = useMutation({
    mutationFn: (provider: string) =>
      llmApi.testConnection(token!, { provider, api_key: "use-saved" }),
    onSuccess: (r) => r.ok
      ? toast.success(
        t("settings.llm.connected", { detail: r.detail })
        + (r.models_available ? t("settings.llm.modelsCount", { count: r.models_available }) : ""))
      : toast.error(r.detail),
    onError: (e) => toast.error(t("settings.llm.testFailed", { message: (e as Error).message })),
  });

  const remove = useMutation({
    mutationFn: () => llmApi.deleteLiteLLM(token!),
    onSuccess: () => {
      toast.success(t("llm.litellm.removed"));
      setSavedModels(null);
      void qc.invalidateQueries({ queryKey: ["provider-models", LITELLM] });
      void qc.invalidateQueries({ queryKey: ["litellm-prices"] });
      onSaved();
    },
    onError: (e) => toast.error(t("settings.llm.error", { message: (e as Error).message })),
  });

  const connectedHosted = PROVIDERS.filter((p) => statusOf(p.id)?.connected);
  const missingHosted = PROVIDERS.filter((p) => !statusOf(p.id)?.connected);
  const proxyConnected = Boolean(proxy?.connected);
  const nothingConnected = connectedHosted.length === 0 && !proxyConnected;
  const viaGateway = Boolean(config.gateway_enabled);

  const askRemoveProxy = async () => {
    const ok = await confirm({
      title: t("settings.llm.hub.removeProxyTitle"),
      description: t("llm.litellm.removeConfirm"),
      confirmLabel: t("llm.litellm.remove"),
      danger: true,
    });
    if (ok) remove.mutate();
  };

  const rowMenu = (name: string, items: React.ReactNode) => (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label={t("settings.llm.hub.rowActions", { provider: name })}>
          <MoreHorizontalIcon />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">{items}</DropdownMenuContent>
    </DropdownMenu>
  );

  return (
    <div className="space-y-4" data-tour="llm-provider-keys">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <h2 className="text-lg font-semibold tracking-tight">{t("settings.llm.hub.providers.title")}</h2>
          <p className="max-w-2xl text-sm text-[var(--color-muted-foreground)]">
            {t("settings.llm.providerKeysDescription")}
          </p>
        </div>
        {isAdmin && !nothingConnected && (
          <Button onClick={() => setTarget({ kind: "choose" })}>
            <PlusIcon /> {t("settings.llm.hub.providers.add")}
          </Button>
        )}
      </div>

      {viaGateway && (
        <Callout tone="info">
          <div className="flex items-start gap-2">
            <ServerIcon aria-hidden className="mt-0.5 size-4 shrink-0" />
            <div>
              <div className="font-medium">{t("settings.llm.modeGateway")}</div>
              <div>{t("settings.llm.modeGatewayHint")}</div>
            </div>
          </div>
        </Callout>
      )}

      {nothingConnected ? (
        <div className="rounded-lg border border-dashed border-[var(--color-border-strong)]">
          <EmptyState
            icon={KeyRoundIcon}
            title={t("settings.llm.hub.providers.emptyTitle")}
            description={t("settings.llm.hub.providers.emptyBody")}
            action={isAdmin ? (
              <Button onClick={() => setTarget({ kind: "choose" })}>
                <PlusIcon /> {t("settings.llm.hub.providers.add")}
              </Button>
            ) : undefined}
          />
        </div>
      ) : (
        <ul className="divide-y divide-[var(--color-border)] rounded-lg border border-[var(--color-border)] bg-[var(--color-card)]">
          {connectedHosted.map((p) => {
            const st = statusOf(p.id)!;
            return (
              <li key={p.id} className="flex items-center gap-3 px-4 py-3">
                <div className="min-w-0 flex-1 space-y-0.5">
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="text-sm font-medium">{p.name}</span>
                    <StatusPill status="success" icon label={t("settings.llm.hub.providers.connected")} />
                  </div>
                  <div className="text-xs text-[var(--color-muted-foreground)]">
                    {st.source === "env"
                      ? t("settings.llm.hub.providers.fromServer")
                      : t("settings.llm.hub.keyEnds", { tail: keyTail(st.masked) })}
                  </div>
                </div>
                {isAdmin && rowMenu(p.name, (
                  <>
                    <DropdownMenuItem disabled={test.isPending} onSelect={() => test.mutate(p.id)}>
                      {t("settings.llm.hub.providers.test")}
                    </DropdownMenuItem>
                    <DropdownMenuItem onSelect={() => setTarget({ kind: "provider", id: p.id })}>
                      {t("settings.llm.hub.providers.replaceKey")}
                    </DropdownMenuItem>
                  </>
                ))}
              </li>
            );
          })}
          {proxyConnected && (
            <li className="flex items-center gap-3 px-4 py-3">
              <div className="min-w-0 flex-1 space-y-0.5">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="text-sm font-medium">{t("llm.litellm.rowName")}</span>
                  <StatusPill status="success" icon label={t("settings.llm.hub.providers.connected")} />
                </div>
                <div className="break-all text-xs text-[var(--color-muted-foreground)]">
                  {[
                    proxy?.host,
                    t("settings.llm.hub.keyEnds", { tail: keyTail(proxy?.masked) }),
                    modelCount !== null ? t("llm.litellm.modelsAvailable", { count: modelCount }) : null,
                  ].filter(Boolean).join(" · ")}
                </div>
                {models.data?.detail && savedModels === null && (
                  <div className="text-2xs text-[var(--color-warning)]">{models.data.detail}</div>
                )}
              </div>
              {isAdmin && rowMenu(t("llm.litellm.rowName"), (
                <>
                  <DropdownMenuItem onSelect={() => setTarget({ kind: "proxy" })}>
                    {t("settings.llm.hub.providers.replaceProxy")}
                  </DropdownMenuItem>
                  <DropdownMenuItem disabled={remove.isPending} onSelect={() => void askRemoveProxy()}>
                    {t("llm.litellm.remove")}
                  </DropdownMenuItem>
                </>
              ))}
            </li>
          )}
        </ul>
      )}

      {!nothingConnected && (missingHosted.length > 0 || !proxyConnected) && (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-[var(--color-muted-foreground)]">
          <span>{t("settings.llm.hub.providers.notAdded")}</span>
          {missingHosted.map((p) => (
            isAdmin ? (
              <Button
                key={p.id} variant="outline" size="xs"
                // The visible word is the provider; what pressing it does is
                // in the sentence before, which a list of buttons loses.
                aria-label={t("settings.llm.hub.dialog.addNamedTitle", { provider: p.name })}
                onClick={() => setTarget({ kind: "provider", id: p.id })}
              >
                {p.name}
              </Button>
            ) : <span key={p.id}>{p.name}</span>
          ))}
          {!proxyConnected && (isAdmin ? (
            <Button
              variant="outline" size="xs"
              aria-label={t("settings.llm.hub.dialog.addNamedTitle", { provider: t("llm.litellm.rowName") })}
              onClick={() => setTarget({ kind: "proxy" })}
            >
              {t("llm.litellm.rowName")}
            </Button>
          ) : <span>{t("llm.litellm.rowName")}</span>)}
        </div>
      )}

      {!isAdmin && (
        <p className="text-xs text-[var(--color-muted-foreground)]">{t("llm.litellm.adminOnly")}</p>
      )}

      {isAdmin && target && target.kind !== "proxy" && (
        <KeyDialog
          key={target.kind === "provider" ? target.id : "choose"}
          config={config}
          fixed={target.kind === "provider" ? target.id : null}
          onClose={() => setTarget(null)}
          onSaved={onSaved}
        />
      )}
      {isAdmin && target?.kind === "proxy" && (
        <ProxyDialog
          config={config}
          onClose={() => setTarget(null)}
          onSaved={(m) => { setSavedModels(m); onSaved(); }}
        />
      )}
      {confirmDialog}
    </div>
  );
}

// ─── Add / replace a provider key ────────────────────────────────────

function KeyDialog({
  config, fixed, onClose, onSaved,
}: { config: LLMConfig; fixed: string | null; onClose: () => void; onSaved: () => void }) {
  const token = useToken();
  const t = useT();
  const firstFree = PROVIDERS.find((p) => !config.provider_keys.find((k) => k.provider === p.id)?.connected);
  const [providerId, setProviderId] = useState<string>(fixed ?? firstFree?.id ?? PROVIDERS[0].id);
  const [key, setKey] = useState("");
  const [outcome, setOutcome] = useState<TestOutcome | null>(null);
  const provider = PROVIDERS.find((p) => p.id === providerId)!;
  const current = config.provider_keys.find((k) => k.provider === providerId);

  const save = useMutation({
    mutationFn: () => llmApi.saveConfig(token!, { provider_keys: { [providerId]: key.trim() } }),
    onSuccess: () => {
      toast.success(t("settings.llm.keySaved", { provider: providerId }));
      onSaved();
      onClose();
    },
    onError: (e) => setOutcome({ error: t("settings.llm.error", { message: (e as Error).message }) }),
  });
  // Testing sends what was typed, exactly as the old row did; the saved key
  // is only ever referred to as "use-saved" by the row menu.
  const verify = useMutation<TestConnectionResult, Error, "test" | "save">({
    mutationFn: () => llmApi.testConnection(token!, { provider: providerId, api_key: key.trim() }),
    onSuccess: (r, vars) => {
      setOutcome({ result: r });
      if (r.ok && vars === "save") save.mutate();
    },
    onError: (e) => setOutcome({ error: t("settings.llm.testFailed", { message: (e as Error).message }) }),
  });
  const busy = verify.isPending || save.isPending;
  const hasKey = key.trim().length > 0;
  const failed = Boolean(outcome && (outcome.error || (outcome.result && !outcome.result.ok)));

  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose(); }}>
      <DialogContent className="max-sm:h-dvh max-sm:max-h-none max-sm:max-w-none max-sm:rounded-none">
        <DialogHeader>
          <DialogTitle>
            {fixed && current?.connected
              ? t("settings.llm.hub.dialog.replaceTitle", { provider: provider.name })
              : fixed
                ? t("settings.llm.hub.dialog.addNamedTitle", { provider: provider.name })
                : t("settings.llm.hub.providers.add")}
          </DialogTitle>
          <DialogDescription>{t("settings.llm.hub.dialog.body")}</DialogDescription>
        </DialogHeader>

        <div className="flex flex-col gap-4">
          {!fixed && (
            <div className="space-y-1.5">
              <Label htmlFor="key-dialog-provider">{t("settings.llm.providerLabel")}</Label>
              <Select
                id="key-dialog-provider" className="w-full" value={providerId}
                onChange={(v) => { setProviderId(v); setOutcome(null); }}
                options={PROVIDERS.map((p) => ({
                  value: p.id, label: p.name,
                  hint: config.provider_keys.find((k) => k.provider === p.id)?.connected
                    ? t("settings.llm.hub.providers.connected") : undefined,
                }))}
              />
            </div>
          )}
          <SecretField
            label={t("settings.llm.hub.dialog.keyLabel")}
            value={key}
            onChange={(v) => { setKey(v); setOutcome(null); }}
            savedTail={current?.connected && current.source !== "env" ? keyTail(current.masked) : null}
            placeholder={t("settings.llm.pasteKey")}
            disabled={busy}
            hint={(
              <a className="underline" href={provider.tokenUrl} target="_blank" rel="noreferrer">
                {t("settings.llm.hub.dialog.getKey", { provider: provider.name })} ↗
              </a>
            )}
            onSubmit={() => { if (hasKey && !busy) verify.mutate("save"); }}
          />
          <TestResultPanel outcome={outcome} />
        </div>

        <DialogFooter className="max-sm:mt-auto">
          <Button variant="ghost" disabled={busy} onClick={onClose}>{t("common.cancel")}</Button>
          <Button variant="outline" disabled={!hasKey || busy} loading={verify.isPending && verify.variables === "test"}
            onClick={() => verify.mutate("test")}>
            {t("settings.llm.testButton")}
          </Button>
          {failed && hasKey && (
            <Button variant="outline" disabled={busy} loading={save.isPending} onClick={() => save.mutate()}>
              {t("settings.llm.hub.dialog.saveAnyway")}
            </Button>
          )}
          <Button disabled={!hasKey || busy}
            loading={(verify.isPending && verify.variables === "save") || save.isPending}
            onClick={() => verify.mutate("save")}>
            {t("settings.llm.hub.dialog.verifyAndSave")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// ─── The workspace LiteLLM proxy ─────────────────────────────────────

/**
 * URL + virtual key, one credential, only a workspace admin. "Verify and
 * save" sends both halves every time: the backend checks the URL (https,
 * public address), lists the proxy's models with the key, and only then
 * stores the pair, encrypted. The page never gets the key or URL back.
 */
function ProxyDialog({
  config, onClose, onSaved,
}: { config: LLMConfig; onClose: () => void; onSaved: (models: string[]) => void }) {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  const st = config.litellm;
  const [baseUrl, setBaseUrl] = useState("");
  const [key, setKey] = useState("");
  const [error, setError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () => llmApi.saveLiteLLM(token!, { base_url: baseUrl.trim(), api_key: key.trim() }),
    onSuccess: (r) => {
      toast.success(t("llm.litellm.saved"));
      // A new URL or key is a different proxy: its model list and prices
      // replace the cached ones even though "connected" may have stayed true.
      void qc.invalidateQueries({ queryKey: ["provider-models", LITELLM] });
      void qc.invalidateQueries({ queryKey: ["litellm-prices"] });
      onSaved(r.models);
      onClose();
    },
    onError: (e) => setError((e as Error).message),
  });
  const canSave = baseUrl.trim().length > 0 && key.trim().length > 0 && !save.isPending;
  const submit = () => { if (canSave) { setError(null); save.mutate(); } };

  return (
    <Dialog open onOpenChange={(o) => { if (!o && !save.isPending) onClose(); }}>
      <DialogContent className="max-sm:h-dvh max-sm:max-h-none max-sm:max-w-none max-sm:rounded-none">
        <DialogHeader>
          <DialogTitle>{t("llm.litellm.rowName")}</DialogTitle>
          <DialogDescription>{t("llm.litellm.hint")}</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="proxy-url">{t("llm.litellm.baseUrlLabel")}</Label>
            <Input
              id="proxy-url" autoComplete="off" value={baseUrl} disabled={save.isPending}
              placeholder={st?.host ? `https://${st.host}` : "https://litellm.example.com"}
              onChange={(e) => setBaseUrl(e.target.value)}
            />
          </div>
          <SecretField
            label={t("llm.litellm.keyLabel")}
            value={key}
            onChange={setKey}
            savedTail={st?.connected ? keyTail(st.masked) : null}
            placeholder={t("llm.litellm.keyPlaceholder")}
            disabled={save.isPending}
            onSubmit={submit}
          />
          {error && <TestResultPanel outcome={{ error }} />}
        </div>
        <DialogFooter className="max-sm:mt-auto">
          <Button variant="ghost" disabled={save.isPending} onClick={onClose}>{t("common.cancel")}</Button>
          <Button disabled={!canSave} loading={save.isPending} onClick={submit}>
            {save.isPending ? t("llm.litellm.verifying") : t("llm.litellm.verifyAndSave")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
