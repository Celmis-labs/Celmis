"use client";

/**
 * Models: the engine that runs a review, the model every review agent starts
 * from (with its fallback and base reasoning), and each agent's own model,
 * output ceiling and reasoning. Workspace scope only: this is the workspace
 * LLM configuration. A repository overrides single agents in Categories.
 *
 * They lived on Models and providers (/settings/llm) as one card each, with a
 * Save of their own. Here they are part of the page's one draft and its one
 * SaveBar; the calls a save makes are the same (see review-models.ts). The
 * anchors other pages link to (#review-fallback, #review-agents,
 * #review-reasoning) land on the controls below.
 */

import Link from "next/link";
import { useEffect, useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import {
  REVIEW_AGENTS, claudeApi, llmApi,
  type AgentLLMOverride, type LLMConfig, type ReviewAgent,
} from "@/lib/api";
import { useT } from "@/lib/i18n";
import { MODELS_ANCHORS } from "@/lib/review-settings-routes";
import { useToken } from "@/lib/use-token";
import {
  AgentLLMRow, BaseReasoning, DEFAULT_AGENT_MAX_OUTPUT, agentDraftFrom, agentMaxOutLimit,
  storedReasoning,
} from "@/components/agent-llm-controls";
import { LocalSetupGuidePanel } from "@/components/local-setup-guide";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { ErrorState } from "@/components/ui/error-state";
import { fieldIds } from "@/components/ui/field-logic";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useSettings } from "@/components/review-settings/context";
import { Group, SectionFrame, SettingRow } from "@/components/review-settings/field";
import { sameValue } from "@/components/review-settings/model";
import {
  SELF_HOSTED, isSelfHosted, reviewModelString, type ReviewLLMDraft,
} from "@/components/review-settings/review-models";
import { LITELLM, PROVIDERS } from "@/app/(app)/settings/llm/_components/providers";
import {
  TestResultPanel, type TestOutcome,
} from "@/app/(app)/settings/llm/_components/test-result-panel";

export function ModelsSection() {
  const t = useT();
  const { draft, llmConfig, llmLoad } = useSettings();
  const rl = draft.reviewLLM;
  return (
    <SectionFrame
      id="models"
      title={t("reviewSettings.nav.name.models")}
      description={t("reviewSettings.models.desc")}
    >
      {llmConfig && rl ? (
        <ModelsForm config={llmConfig} rl={rl} />
      ) : llmLoad.error ? (
        <div className="min-w-0 max-w-[45rem]">
          <ErrorState error={llmLoad.error} onRetry={llmLoad.retry} retrying={llmLoad.retrying} />
        </div>
      ) : (
        <div role="status" aria-busy="true" className="min-w-0 max-w-[45rem] space-y-3">
          <span className="sr-only">{t("common.loading")}</span>
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
        </div>
      )}
    </SectionFrame>
  );
}

function ModelsForm({ config, rl }: { config: LLMConfig; rl: ReviewLLMDraft }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const { draft, original, patch, rebase, canEdit, goTo, llm } = useSettings();
  const engineId = useId();
  const providerId = useId();
  const modelId = useId();
  const fallbackId = useId();
  const baseUrlId = useId();
  const keyId = useId();

  const set = (p: Partial<ReviewLLMDraft>) => patch({ reviewLLM: { ...rl, ...p } });
  const saved = original.reviewLLM;
  const claudeEngine = rl.engine === "claude_code";
  const isLocal = isSelfHosted(rl);
  const isLitellm = rl.provider === LITELLM;
  const selfHostedLabel = t("settings.llm.selfHostedOption");
  const providerOptions = [
    ...PROVIDERS.map((p) => ({ value: p.id as string, label: p.name })),
    { value: LITELLM, label: t("llm.litellm.option") },
    { value: SELF_HOSTED, label: selfHostedLabel },
  ];

  // A link to #review-fallback / #review-agents / #review-reasoning arrives
  // before this form has data; once it is on screen, scroll to the control.
  useEffect(() => {
    const go = () => {
      const id = window.location.hash.slice(1);
      if ((MODELS_ANCHORS as readonly string[]).includes(id)) {
        document.getElementById(id)?.scrollIntoView();
      }
    };
    go();
    window.addEventListener("hashchange", go);
    return () => window.removeEventListener("hashchange", go);
  }, []);

  // ── models of the chosen provider ──
  const keyConnected = config.provider_keys.find((k) => k.provider === rl.provider)?.connected;
  const models = useQuery({
    // keyConnected is part of the key so saving a provider key refetches the
    // list; the proxy's fingerprint too, or a re-saved proxy shows old aliases.
    queryKey: isLitellm
      ? ["provider-models", rl.provider, keyConnected, config.litellm?.fingerprint ?? ""]
      : ["provider-models", rl.provider, keyConnected],
    queryFn: () => llmApi.providerModels(token!, rl.provider),
    // A self-hosted server's model names are in no catalogue.
    enabled: !!token && !!rl.provider && !isLocal,
    staleTime: 5 * 60_000,
  });
  const options = models.data?.generation ?? [];
  const modelOptions = [
    ...(rl.model && !options.includes(rl.model)
      ? [{ value: rl.model, label: t("settings.llm.currentModel", { model: rl.model }) }] : []),
    ...options.map((m) => ({ value: m, label: m })),
  ];

  // ── a self-hosted server: test what is typed ──
  const localKeyStatus = config.provider_keys.find((k) => k.provider === SELF_HOSTED);
  const [localTest, setLocalTest] = useState<TestOutcome | null>(null);
  const testLocal = useMutation({
    mutationFn: () => llmApi.testConnection(token!, {
      provider: SELF_HOSTED,
      // A typed key wins; else the saved one; else none: keyless is normal.
      ...(rl.localKey.trim()
        ? { api_key: rl.localKey.trim() }
        : localKeyStatus?.connected ? { api_key: "use-saved" } : {}),
      base_url: rl.baseUrl.trim(),
      model: rl.model.trim() || null,
      // The endpoint knows "chat" and "embeddings"; the literal "review" is a 422.
      surface: "chat",
    }),
    onSuccess: (r) => setLocalTest({ result: r }),
    onError: (e) => setLocalTest({ error: (e as Error).message }),
  });

  // Reviews never run on a subscription token; say so to whoever has one connected.
  const claudeConn = useQuery({
    queryKey: ["claude-connection"],
    queryFn: () => claudeApi.connection(token!),
    enabled: Boolean(token) && claudeEngine,
  });
  const subscriptionConnected = claudeConn.data?.personal_kind === "oauth";

  // ── "Apply to all agents": the base level becomes the one every agent runs
  // with; agents holding their own value would still beat it, so those are
  // reset to inherit in the same save. It saves at once, as it always did. ──
  const overridingReasoning = REVIEW_AGENTS.filter(
    (a) => storedReasoning(config.agents?.[a]) != null);
  const applyAll = useMutation({
    mutationFn: async () => {
      const agents: Partial<Record<ReviewAgent, AgentLLMOverride>> = {};
      REVIEW_AGENTS.forEach((a) => {
        const rest: AgentLLMOverride = config.agents?.[a] ?? {};
        const entry: AgentLLMOverride = {};
        if (rest.model) entry.model = rest.model;
        if (rest.max_output_tokens != null) entry.max_output_tokens = rest.max_output_tokens;
        if (rest.temperature != null) entry.temperature = rest.temperature;
        if (Object.keys(entry).length > 0) agents[a] = entry;
      });
      const reasoning = rl.baseReasoning.trim();
      await llmApi.saveConfig(token!, { review_reasoning: reasoning, agents });
      return reasoning;
    },
    onSuccess: (reasoning) => {
      // What was just saved is now the page's baseline: otherwise the Save
      // bar keeps counting it, Discard brings back the old level, and a later
      // Save re-sends the per-agent reasoning this call cleared.
      rebase((d) => ({
        ...d,
        reviewLLM: d.reviewLLM ? { ...d.reviewLLM, baseReasoning: reasoning } : d.reviewLLM,
        agentLLM: Object.fromEntries(Object.entries(d.agentLLM).map(
          ([name, a]) => [name, (REVIEW_AGENTS as readonly string[]).includes(name) ? { ...a, reasoning: "" } : a])),
      }));
      toast.success(t("settings.llm.base.applied"));
      void qc.invalidateQueries({ queryKey: ["llm-config"] });
    },
    onError: (e) => toast.error(t("settings.llm.error", { message: (e as Error).message })),
  });
  // The server judges the level against the SAVED model, and the agents block
  // it rewrites is the saved one: not while either is edited here.
  const canApply = !!saved && rl.model === saved.model && rl.provider === saved.provider
    && sameValue(draft.agentLLM, original.agentLLM);

  const agentsEditable = canEdit && !claudeEngine;

  // The fallback picked is the review model itself. SettingRow's Field draws
  // the hint as `${fallbackId}-hint`; the error below is tied to the box with
  // it, as on the old Models and providers page.
  const fallbackSame = !!rl.fallbackModel.trim() && rl.fallbackModel.trim() === rl.model.trim();
  const fallbackIds = fieldIds(fallbackId, { hint: true, error: fallbackSame });

  // Reasoning boxes that are read-only because the model's capabilities could
  // not be looked up: their saved value is kept unchanged on Save. A lookup
  // still in flight is left out (it answers in a moment).
  const preservingReasoning = llm.names.filter((a) => {
    const c = llm.caps[a];
    return !!c && c.caps === null && !c.loading
      && storedReasoning(llm.stored[a] as AgentLLMOverride | undefined) != null;
  });

  return (
    <div className="space-y-8">
      <Group
        title={t("settings.llm.reviewTitle")}
        description={claudeEngine ? t("settings.llm.engineClaudeHint") : t("settings.llm.engineApiHint")}
      >
        <SettingRow
          label={t("settings.llm.engineLabel")}
          htmlFor={engineId}
          control={(
            <Select
              id={engineId}
              className="w-full @md:w-80"
              value={rl.engine}
              disabled={!canEdit}
              onChange={(v) => set({ engine: v })}
              options={[
                { value: "api", label: t("settings.llm.engineApi") },
                { value: "claude_code", label: t("settings.llm.engineClaude") },
              ]}
            />
          )}
          extra={claudeEngine && subscriptionConnected ? (
            <Callout tone="warning" className="mt-3">{t("settings.llm.engineClaudeTermsWarning")}</Callout>
          ) : undefined}
        />
        <SettingRow
          label={t("settings.llm.languageLabel")}
          description={t("reviewSettings.models.languageNote")}
          control={(
            <Button type="button" variant="outline" size="sm" onClick={() => goTo("general")}>
              {t("reviewSettings.models.openGeneral")}
            </Button>
          )}
        />
      </Group>

      {!claudeEngine && (
        <Group
          title={t("reviewSettings.models.modelGroup")}
          description={t("settings.llm.reviewDescription")}
          tour="llm-review-card"
        >
          <SettingRow
            label={t("settings.llm.providerLabel")}
            htmlFor={providerId}
            control={(
              <Select
                id={providerId}
                className="w-full @md:w-80"
                options={providerOptions}
                value={rl.provider}
                disabled={!canEdit}
                onChange={(v) => set({ provider: v, model: "" })}
              />
            )}
          />
          <SettingRow
            label={t("settings.llm.modelLabel")}
            htmlFor={modelId}
            control={isLocal ? (
              // Free text: the names a local server serves exist nowhere but on it.
              <Input
                id={modelId}
                className="w-full @md:w-80"
                value={rl.model}
                disabled={!canEdit}
                placeholder={t("settings.llm.selfHostedModelPlaceholder")}
                onChange={(e) => set({ model: e.target.value })}
              />
            ) : (
              <Select
                id={modelId}
                className="w-full @md:w-80"
                value={rl.model}
                disabled={!canEdit || modelOptions.length === 0}
                onChange={(v) => set({ model: v })}
                placeholder={options.length
                  ? t("settings.llm.selectModel")
                  : (models.isLoading ? t("settings.llm.loadingModels") : t("settings.llm.noModels"))}
                options={modelOptions}
              />
            )}
            extra={!isLocal && !keyConnected ? (
              <p className="mt-2 text-xs text-[var(--color-muted-foreground)]">
                {isLitellm ? t("llm.litellm.notConfigured") : (
                  <Link href="/settings/llm" className="underline underline-offset-2">
                    {t("settings.llm.hub.addKeyOnProviders")}
                  </Link>
                )}
              </p>
            ) : undefined}
          />
          {isLocal && (
            <div className="space-y-3 px-4 py-4">
              <div className="grid gap-3 @md:grid-cols-2">
                <div>
                  <label htmlFor={baseUrlId} className="text-sm font-medium">
                    {t("settings.llm.selfHostedBaseUrlLabel")}
                  </label>
                  <Input
                    id={baseUrlId}
                    className="mt-1.5"
                    placeholder="http://host.docker.internal:11434/v1"
                    value={rl.baseUrl}
                    disabled={!canEdit}
                    onChange={(e) => set({ baseUrl: e.target.value })}
                  />
                </div>
                <div>
                  <label htmlFor={keyId} className="text-sm font-medium">
                    {t("settings.llm.selfHostedKeyLabel")}
                  </label>
                  <Input
                    id={keyId}
                    className="mt-1.5"
                    type="password"
                    autoComplete="off"
                    aria-describedby={`${keyId}-hint`}
                    value={rl.localKey}
                    disabled={!canEdit}
                    placeholder={localKeyStatus?.connected
                      ? t("settings.llm.savedMasked", { masked: localKeyStatus.masked }) : ""}
                    onChange={(e) => set({ localKey: e.target.value })}
                  />
                  <p id={`${keyId}-hint`} className="mt-1 text-xs text-[var(--color-muted-foreground)]">
                    {t("settings.llm.selfHostedKeyHint")}
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="button" size="sm" variant="outline"
                  disabled={!canEdit || !rl.baseUrl.trim()}
                  loading={testLocal.isPending}
                  onClick={() => testLocal.mutate()}
                >
                  {t("settings.llm.testConnection")}
                </Button>
              </div>
              <TestResultPanel outcome={localTest} />
            </div>
          )}
          {/* Under the review model, because it modifies that exact choice: when
              the primary is overloaded, a failing agent makes one more attempt on
              this model instead of dying. The hint states the trade in full —
              liveness for comparability — because a fallback that kicks in
              silently means two runs of one PR were judged by different models.
              `id`: a run whose agent was taken over by the fallback links here. */}
          <div id="review-fallback" className="scroll-mt-20">
            <SettingRow
              label={t("settings.llm.fallbackModelLabel")}
              description={t("settings.llm.fallbackModelHint")}
              htmlFor={fallbackId}
              control={isLocal ? (
                <Input
                  id={fallbackId}
                  className="w-full @md:w-80"
                  value={rl.fallbackModel}
                  disabled={!canEdit}
                  placeholder={t("settings.llm.selfHostedModelPlaceholder")}
                  aria-describedby={fallbackIds.describedBy}
                  aria-invalid={fallbackSame || undefined}
                  onChange={(e) => set({ fallbackModel: e.target.value })}
                />
              ) : (
                <Select
                  id={fallbackId}
                  className="w-full @md:w-80"
                  value={rl.fallbackModel}
                  disabled={!canEdit}
                  onChange={(v) => set({ fallbackModel: v })}
                  options={[
                    { value: "", label: t("settings.llm.fallbackNone") },
                    ...(rl.fallbackModel && rl.fallbackModel !== rl.model && !options.includes(rl.fallbackModel)
                      ? [{ value: rl.fallbackModel, label: t("settings.llm.currentModel", { model: rl.fallbackModel }) }]
                      : []),
                    // The primary is left out: picking it is the one pointless
                    // choice, and the backend refuses it too.
                    ...options.filter((m) => m !== rl.model).map((m) => ({ value: m, label: m })),
                  ]}
                />
              )}
              extra={fallbackSame ? (
                <p id={fallbackIds.error} role="alert" className="mt-2 text-xs text-[var(--color-destructive)]">
                  {t("settings.llm.fallbackSameAsPrimary")}
                </p>
              ) : undefined}
            />
          </div>
          {!isLocal && (
            <div className="px-4 py-4">
              <BaseReasoning
                model={reviewModelString(rl)}
                value={rl.baseReasoning}
                onChange={(v) => set({ baseReasoning: v })}
                disabled={!canEdit}
                overriding={overridingReasoning}
                canApply={canApply}
                applying={applyAll.isPending}
                onApply={() => applyAll.mutate()}
              />
            </div>
          )}
          <div className="px-4 py-4">
            <LocalSetupGuidePanel hint={t("settings.llm.selfHostedHint", { option: selfHostedLabel })} />
          </div>
        </Group>
      )}

      {/* Under the review model, because everything here refines it: each agent
          either inherits that model or replaces it for itself. A repository
          can override these again, in its own Categories. */}
      <div id="review-agents" data-tour="llm-review-agents" className="scroll-mt-20">
        <Group
          title={t("settings.llm.agents.title")}
          description={t("reviewSettings.models.agentsHint")}
        >
          <div className="space-y-3 px-4 py-4">
            <Callout tone="info">
              {t("settings.llm.agents.budgetNote", { tokens: DEFAULT_AGENT_MAX_OUTPUT })}
            </Callout>
            {claudeEngine && (
              <Callout tone="warning">{t("settings.llm.agents.claudeEngineNote")}</Callout>
            )}
            {agentsEditable && preservingReasoning.length > 0 && (
              <Callout tone="info">
                {t("settings.llm.agents.reasoningPreservedNote", { agents: preservingReasoning.join(", ") })}
              </Callout>
            )}
          </div>
          {llm.names.map((agent) => (
            <AgentRow key={agent} agent={agent} editable={agentsEditable} />
          ))}
        </Group>
      </div>

      <p className="max-w-[70ch] text-sm text-[var(--color-muted-foreground)]">
        {t("reviewSettings.models.keysNote")}{" "}
        <Link href="/settings/llm" className="underline underline-offset-2">
          {t("reviewSettings.models.keysLink")}
        </Link>.
      </p>
    </div>
  );
}

function AgentRow({ agent, editable }: { agent: string; editable: boolean }) {
  const { draft, patch, llm } = useSettings();
  const caps = llm.caps[agent] ?? { caps: null, loading: false, failed: false };
  return (
    <div className="px-4 py-4">
      <AgentLLMRow
        agent={agent}
        inheritsFrom="profile"
        draft={draft.agentLLM[agent] ?? agentDraftFrom(null)}
        stored={(llm.stored[agent] as never) ?? null}
        effective={llm.inherited?.[agent] ?? null}
        inheritedPending={!llm.ready}
        model={llm.models[agent] ?? ""}
        caps={caps.caps}
        loading={caps.loading}
        failed={caps.failed}
        limit={agentMaxOutLimit(caps.caps)}
        error={llm.maxOutErrors[agent] ?? null}
        disabled={!editable || !llm.ready}
        onChange={(p) => patch({
          agentLLM: {
            ...draft.agentLLM,
            [agent]: { ...(draft.agentLLM[agent] ?? agentDraftFrom(null)), ...p },
          },
        })}
      />
    </div>
  );
}
