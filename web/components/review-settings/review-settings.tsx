"use client";

/**
 * Code review settings — every review setting, both layers, one page.
 *
 * The header holds a scope picker (the workspace defaults, then every
 * repository as owner/name). Beside the form, the sections of that scope;
 * the form is the open section. At the workspace a value is the default; at a
 * repository a value that differs from what it inherits says so under its
 * control, with a way back. One SaveBar for the whole scope, there only
 * while something changed, counting what it is about to save.
 *
 * It replaces three pages that each held a third of this — /admin/
 * review-defaults, /admin/review-policies (+ per repo) and /admin/agents
 * (+ per agent) — which are now redirects (lib/review-settings-routes.ts).
 */

import { useCallback, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import * as m from "motion/react-m";
import { LockIcon, RotateCcwIcon } from "lucide-react";

import {
  REVIEW_AGENTS,
  agentsApi,
  llmApi,
  reviewDefaultsApi,
  reviewPoliciesApi,
  reviewSettingsApi,
  type AgentSettings,
  type ModelCapabilities,
} from "@/lib/api";
import { globError, globLines } from "@/lib/ignore-globs";
import {
  sectionFromParam, sectionsFor, settingsHref, type SectionId,
} from "@/lib/review-settings-routes";
import { useT } from "@/lib/i18n";
import { useCanEditPrompts } from "@/lib/use-analytics-access";
import { useToken } from "@/lib/use-token";
import {
  agentMaxOutError, useAgentCapabilities,
} from "@/components/agent-llm-controls";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { ErrorState } from "@/components/ui/error-state";
import { SaveBar } from "@/components/ui/save-bar";
import { Skeleton, SkeletonRows } from "@/components/ui/skeleton";
import {
  SettingsContext, type AgentLLMState, type SettingsContextValue,
} from "@/components/review-settings/context";
import {
  GUIDELINES_MAX, POLICY_LLM_AGENTS, WORKSPACE_PROMPT_MIN, canonicalOwn, changedSections, defaultsPayload,
  draftFromDefaults, draftFromPolicy, emptyDraft, inheritanceForDefaults, inheritanceForPolicy,
  overriddenBySection, policyPayload, sameValue,
  type Draft, type InheritableKey, type Scope,
} from "@/components/review-settings/model";
import { ScopePicker } from "@/components/review-settings/scope-picker";
import { SectionNav } from "@/components/review-settings/section-nav";
import { DeliverySection } from "@/components/review-settings/section-delivery";
import { ModelsSection } from "@/components/review-settings/section-models";
import {
  reviewLLMCalls, reviewLLMDiff, reviewLLMFrom, reviewLLMProblem,
} from "@/components/review-settings/review-models";
import { GeneralSection } from "@/components/review-settings/section-general";
import { CategoriesSection } from "@/components/review-settings/section-categories";
import { FiltersSection } from "@/components/review-settings/section-filters";
import { PromptsSection } from "@/components/review-settings/section-prompts";
import { SummarySection } from "@/components/review-settings/section-summary";
import { RulesSection } from "@/components/review-settings/section-rules";
import { MessagesSection, messagesBlocked } from "@/components/review-settings/section-messages";
import { LearningSection } from "@/components/review-settings/section-learning";
import { AdvancedSection } from "@/components/review-settings/section-advanced";
import { CommandsSection } from "@/components/review-settings/section-commands";

const SECTION_VIEW: Record<SectionId, () => React.ReactNode> = {
  general: GeneralSection,
  categories: CategoriesSection,
  filters: FiltersSection,
  models: ModelsSection,
  prompts: PromptsSection,
  summary: SummarySection,
  rules: RulesSection,
  messages: MessagesSection,
  commands: CommandsSection,
  learning: LearningSection,
  advanced: AdvancedSection,
  delivery: DeliverySection,
};

type Loaded = { key: string; original: Draft; draft: Draft };

export function ReviewSettings() {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const router = useRouter();
  const params = useSearchParams();
  const { confirm, dialog } = useConfirm();

  const repo = params.get("repo");
  const scope: Scope = useMemo(
    () => (repo ? { kind: "repo", slug: repo } : { kind: "workspace" }),
    [repo],
  );
  const section = sectionFromParam(params.get("section"), !!repo);
  const focusAgent = params.get("agent");
  const role = useCanEditPrompts();
  const canEditPrompts = role === true;

  // ── data ──
  const overview = useQuery({
    queryKey: ["review-settings", "overview"],
    queryFn: () => reviewSettingsApi.overview(token!),
    enabled: !!token,
  });
  // Read at both scopes: the vocabularies (choices, placeholders, languages)
  // and, at a repository, nothing else — the policy carries its inheritance.
  const defaults = useQuery({
    queryKey: ["review-defaults"],
    queryFn: () => reviewDefaultsApi.get(token!),
    enabled: !!token,
  });
  const policy = useQuery({
    queryKey: ["review-policies", "detail", repo],
    queryFn: () => reviewPoliciesApi.get(token!, repo!),
    enabled: !!token && !!repo,
  });
  const wsAgents = useQuery({
    queryKey: ["agents"],
    queryFn: () => agentsApi.list(token!),
    enabled: !!token,
  });
  const llmConfig = useQuery({
    queryKey: ["llm-config"],
    queryFn: () => llmApi.getConfig(token!),
    enabled: !!token,
  });

  const llmNames: string[] = scope.kind === "repo" ? [...POLICY_LLM_AGENTS] : [...REVIEW_AGENTS];

  // ── the draft: rebuilt from the server when the scope or the data changes,
  // never over unsaved typing ──
  const source = scope.kind === "repo" ? policy.data : defaults.data;
  const dataKey = source
    ? `${scope.kind}:${repo ?? ""}|${JSON.stringify(source)}|${
      scope.kind === "workspace"
        ? `${JSON.stringify(wsAgents.data ?? null)}|${JSON.stringify(defaults.data?.agents ?? null)}|${
          JSON.stringify(llmConfig.data ? reviewLLMFrom(llmConfig.data) : null)}`
        : ""}`
    : "";
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const scopeOf = (key: string) => key.split("|")[0];
  const dirtyNow = loaded ? !sameDraft(loaded.draft, loaded.original, scope.kind) : false;
  if (dataKey && loaded?.key !== dataKey
      && (!dirtyNow || scopeOf(loaded?.key ?? "") !== scopeOf(dataKey))) {
    const fresh = scope.kind === "repo"
      ? draftFromPolicy(policy.data!)
      : draftFromDefaults(defaults.data!, wsAgents.data, defaults.data!.agents, llmNames,
        llmConfig.data ? reviewLLMFrom(llmConfig.data) : null);
    setLoaded({ key: dataKey, original: fresh, draft: fresh });
  }
  // The LLM config can arrive after the draft was built and typed into: give
  // the draft its review model part then, without touching anything typed.
  if (loaded && scope.kind === "workspace" && scopeOf(loaded.key) === "workspace:"
      && loaded.draft.reviewLLM === null && llmConfig.data) {
    const fromConfig = reviewLLMFrom(llmConfig.data);
    setLoaded({
      ...loaded,
      original: { ...loaded.original, reviewLLM: fromConfig },
      draft: { ...loaded.draft, reviewLLM: fromConfig },
    });
  }
  const ready = !!loaded && scopeOf(loaded.key) === scopeOf(dataKey);
  const draft = ready ? loaded!.draft : emptyDraft();
  const original = ready ? loaded!.original : emptyDraft();

  const inh = useMemo(() => {
    if (scope.kind === "repo") return policy.data ? inheritanceForPolicy(policy.data) : { values: {}, sources: {} };
    return defaults.data ? inheritanceForDefaults(defaults.data) : { values: {}, sources: {} };
  }, [scope.kind, policy.data, defaults.data]);

  const setDraft = (fn: (d: Draft) => Draft) =>
    setLoaded((prev) => (prev ? { ...prev, draft: fn(prev.draft) } : prev));
  const setOwn = (key: InheritableKey, value: unknown) =>
    setDraft((d) => ({ ...d, own: { ...d.own, [key]: value } }));
  const patch = (p: Partial<Draft>) => setDraft((d) => ({ ...d, ...p }));
  const rebase = (fn: (d: Draft) => Draft) =>
    setLoaded((prev) => (prev ? { ...prev, original: fn(prev.original), draft: fn(prev.draft) } : prev));

  // ── per-agent models, at page level: Save has to refuse a ceiling above
  // what a model takes before the row that knows the ceiling has rendered ──
  const wsLLM = llmConfig.data?.agents as Record<string, AgentSettings> | undefined;
  const models = Object.fromEntries(llmNames.map((a) => [
    a, (draft.agentLLM[a]?.model ?? "").trim() || wsLLM?.[a]?.effective_model || "",
  ]));
  const capsList = useAgentCapabilities(llmNames.map((a) => models[a]));
  const caps = Object.fromEntries(llmNames.map((a, i) => [a, capsList[i]]));
  const capsOnly: Record<string, ModelCapabilities | null> = Object.fromEntries(
    llmNames.map((a, i) => [a, capsList[i]?.caps ?? null]),
  );
  const maxOutErrors = Object.fromEntries(llmNames.map((a, i) => [
    a, draft.agentLLM[a] ? agentMaxOutError(draft.agentLLM[a].maxOut, capsList[i]?.caps ?? null) : null,
  ]));
  const llm: AgentLLMState = {
    names: llmNames,
    models,
    caps,
    maxOutErrors,
    inherited: wsLLM,
    stored: scope.kind === "repo"
      ? (policy.data?.agent_llm_overrides ?? {})
      : (llmConfig.data?.agents ?? {}) as AgentLLMState["stored"],
    ready: !!llmConfig.data && ready,
  };

  // ── who may change what ──
  const canEditDefaults = defaults.data?.can_edit === true;
  const canEdit = scope.kind === "repo" ? canEditPrompts : canEditDefaults;

  // ── what changed, and what blocks a save ──
  const changed = useMemo(
    () => (ready ? changedSections(draft, original, scope.kind) : new Map<SectionId, number>()),
    [ready, draft, original, scope.kind],
  );
  const changeCount = [...changed.values()].reduce((a, b) => a + b, 0);
  const dirty = changeCount > 0;
  const placeholders = defaults.data?.message_placeholders ?? policy.data?.message_placeholders ?? [];
  const blockers: string[] = [];
  if (draft.own.ignore_globs && globError(globLines(String(draft.own.ignore_globs)))) {
    blockers.push(t("reviewSettings.save.blockedGlobs"));
  }
  if (Object.values(maxOutErrors).some((e) => e !== null)) blockers.push(t("settings.llm.agents.saveBlocked"));
  const modelDiff = reviewLLMDiff(original.reviewLLM, draft.reviewLLM, canEditDefaults);
  const modelProblem = reviewLLMProblem(draft.reviewLLM, modelDiff);
  if (modelProblem === "fallback") blockers.push(t("settings.llm.fallbackSameAsPrimary"));
  else if (modelProblem) {
    blockers.push(t("settings.llm.hub.saveBar.incomplete", { title: t("reviewSettings.nav.name.models") }));
  }
  if (messagesBlocked(draft.own, placeholders)) blockers.push(t("reviewSettings.save.blockedMessages"));
  if (Object.entries(draft.workspacePrompts).some(([name, p]) => !p.reset
    && p.text !== wsAgents.data?.find((a) => a.name === name)?.system_prompt
    && p.text.trim().length < WORKSPACE_PROMPT_MIN)) {
    blockers.push(t("reviewSettings.save.blockedPrompt", { min: WORKSPACE_PROMPT_MIN }));
  }
  if (Object.values(draft.agentGuidelines).some((g) => g.trim().length > GUIDELINES_MAX)) {
    blockers.push(t("reviewSettings.save.blockedGuidelines", { max: GUIDELINES_MAX }));
  }

  // ── saving ──
  const invalidate = () => {
    void qc.invalidateQueries({ queryKey: ["review-settings"] });
    void qc.invalidateQueries({ queryKey: ["review-policies"] });
    void qc.invalidateQueries({ queryKey: ["review-defaults"] });
    void qc.invalidateQueries({ queryKey: ["llm-config"] });
    void qc.invalidateQueries({ queryKey: ["agents"] });
  };
  const markClean = () => setLoaded((prev) => {
    if (!prev) return prev;
    // A self-hosted key is saved, never shown again: the box empties.
    const draft = prev.draft.reviewLLM
      ? { ...prev.draft, reviewLLM: { ...prev.draft.reviewLLM, localKey: "" } }
      : prev.draft;
    return { ...prev, draft, original: draft };
  });

  const save = useMutation({
    mutationFn: async () => {
      if (scope.kind === "repo") {
        await reviewPoliciesApi.upsert(token!, scope.slug, policyPayload(draft, policy.data!, capsOnly));
        return;
      }
      // The review engine and model first: the server judges a per-agent
      // reasoning level against the model this save ends up with.
      if (canEditDefaults && draft.reviewLLM && original.reviewLLM) {
        const diff = reviewLLMDiff(original.reviewLLM, draft.reviewLLM);
        for (const call of reviewLLMCalls(original.reviewLLM, draft.reviewLLM, diff)) {
          await llmApi.saveConfig(token!, call);
        }
      }
      const agentsChanged = !sameValue(draft.agentLLM, original.agentLLM);
      const defaultsChanged = agentsChanged || !sameValue(
        canonicalOwn(draft.own, "workspace"), canonicalOwn(original.own, "workspace"));
      if (defaultsChanged && canEditDefaults) {
        await reviewDefaultsApi.save(token!, defaultsPayload(draft,
          agentsChanged && llmConfig.data
            ? { names: llmNames, stored: llmConfig.data.agents ?? {}, caps: capsOnly }
            : null));
      }
      if (canEditPrompts) {
        for (const a of wsAgents.data ?? []) {
          const p = draft.workspacePrompts[a.name];
          if (!p) continue;
          if (p.reset) await agentsApi.resetPrompt(token!, a.name);
          else if (p.text !== a.system_prompt) await agentsApi.overridePrompt(token!, a.name, p.text);
        }
        // Guidelines: what is ADDED to each prompt. Blank removes them.
        for (const a of wsAgents.data ?? []) {
          const next = (draft.agentGuidelines[a.name] ?? "").trim();
          if (next === (a.guidelines ?? "").trim()) continue;
          if (next) await agentsApi.setGuidelines(token!, a.name, next);
          else await agentsApi.resetGuidelines(token!, a.name);
        }
      }
    },
    onSuccess: () => {
      toast.success(t("reviewSettings.save.saved"));
      markClean();
      invalidate();
    },
    onError: (e) => toast.error(t("reviewSettings.save.failed", { message: (e as Error).message })),
  });

  const resetAll = useMutation({
    mutationFn: () => reviewPoliciesApi.reset(token!, (scope as { slug: string }).slug),
    onSuccess: () => {
      toast.success(t("reviewSettings.save.resetDone"));
      setLoaded(null);
      invalidate();
    },
    onError: (e) => toast.error(t("reviewSettings.save.failed", { message: (e as Error).message })),
  });

  const canSave = dirty && blockers.length === 0 && !save.isPending
    && (scope.kind === "repo" ? canEdit : canEditDefaults || canEditPrompts);

  // Cmd/Ctrl+S, and asking before the page is left with unsaved changes, are
  // the SaveBar's. Changing scope inside the page is not a link, so it asks here.
  const onScope = (next: string | null) => {
    if (next === repo) return;
    const go = () => {
      setLoaded(null);
      router.push(settingsHref({ repo: next, section: sectionFromParam(section, !!next) }), { scroll: false });
    };
    if (!dirty) {
      go();
      return;
    }
    void confirm({
      title: t("reviewSettings.save.leaveTitle"),
      description: t("reviewSettings.save.leaveBody", { count: changeCount }),
      confirmLabel: t("reviewSettings.save.discard"),
      danger: true,
    }).then((ok) => {
      if (ok) go();
    });
  };

  const goTo = useCallback((s: SectionId) => {
    router.push(settingsHref({ repo, section: s }), { scroll: false });
  }, [router, repo]);

  const ctx: SettingsContextValue = {
    scope, draft, original, inh, setOwn, patch, rebase, canEdit,
    canEditPrompts,
    meta: {
      choices: defaults.data?.setting_choices ?? policy.data?.setting_choices ?? {},
      placeholders,
      languages: defaults.data?.review_languages ?? policy.data?.review_languages ?? [],
      participationDefaults: defaults.data?.agent_participation_defaults
        ?? policy.data?.agent_participation_defaults ?? {},
      overridableAgents: policy.data?.overridable_agents ?? [],
    },
    defaults: defaults.data,
    policy: policy.data,
    wsAgents: wsAgents.data,
    llm,
    llmConfig: llmConfig.data,
    llmLoad: {
      error: llmConfig.error as Error | null,
      retry: () => void llmConfig.refetch(),
      retrying: llmConfig.isFetching,
    },
    focusAgent,
    goTo,
  };

  const repoSummary = repo ? overview.data?.repositories.find((r) => r.repo_slug === repo) : undefined;
  const unknownRepo = !!repo && !!overview.data && !repoSummary;
  const loadError = (scope.kind === "repo" ? policy.error : defaults.error) as Error | null;
  const View = SECTION_VIEW[section];
  // Delivery holds no review setting: it reads its own data, so it does not
  // wait for (or fail with) the review defaults.
  const standalone = section === "delivery";
  const sections = sectionsFor(!!repo);
  const activeCounts = ready ? overriddenBySection(draft, scope.kind) : new Map<SectionId, number>();
  const overriddenTotal = [...activeCounts.values()].reduce((a, b) => a + b, 0);

  const readOnlyReason = role === undefined || !ready
    ? null
    : scope.kind === "repo"
      ? (canEdit ? null : t("reviewSettings.access.repoReadOnly"))
      : canEditDefaults
        ? null
        : canEditPrompts
          ? t("reviewSettings.access.globalEditor")
          : t("reviewSettings.access.globalReadOnly");

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        title={t("reviewSettings.pageTitle")}
        description={t("reviewSettings.description")}
        actions={<ScopePicker overview={overview.data} scope={scope} onChange={onScope} />}
        // The picker is wide: below lg it goes under the title, so the
        // description beside it is not cut short.
        actionsBeside="lg"
        tabs={<SectionTabs set="review" />}
      />

      <div className="grid gap-6 xl:grid-cols-[13rem_minmax(0,1fr)]">
        <aside className="xl:sticky xl:top-[calc(3.75rem+env(safe-area-inset-top))] xl:self-start">
          <SectionNav
            sections={sections}
            section={section}
            counts={activeCounts}
            changed={changed}
            onSelect={goTo}
            repo={!!repo}
          />
        </aside>

        <div className="@container min-w-0 max-w-[62rem] space-y-6">
          {!standalone && (
          <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
            <div className="min-w-0 text-sm text-[var(--color-muted-foreground)]">
              {!ready ? (
                <Skeleton className="h-4 w-56" />
              ) : scope.kind === "repo" ? (
                <p>
                  {overriddenTotal > 0
                    ? t("reviewSettings.scope.repoOverrides", { count: overriddenTotal })
                    : t("reviewSettings.layout.inheritsAll")}
                </p>
              ) : (
                <p>
                  {t("reviewSettings.scope.globalSummary", {
                    count: overriddenTotal,
                    repos: overview.data?.repositories.length ?? 0,
                  })}
                </p>
              )}
            </div>
            {scope.kind === "repo" && repoSummary?.has_policy && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={!canEdit || resetAll.isPending}
                onClick={async () => {
                  const ok = await confirm({
                    title: t("reviewSettings.save.resetAllTitle", { repo: scope.slug }),
                    description: t("reviewSettings.save.resetAllBody"),
                    confirmLabel: t("reviewSettings.save.resetAll"),
                    danger: true,
                  });
                  if (ok) resetAll.mutate();
                }}
              >
                <RotateCcwIcon className="h-3.5 w-3.5" aria-hidden />
                {t("reviewSettings.save.resetAll")}
              </Button>
            )}
          </div>
          )}

          {!standalone && readOnlyReason && (
            <Callout tone="info" className="flex items-start gap-2">
              <LockIcon className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
              <span>{readOnlyReason}</span>
            </Callout>
          )}
          {unknownRepo && (
            <Callout tone="warning">{t("reviewSettings.scope.unknownRepo", { repo: repo ?? "" })}</Callout>
          )}

          {standalone ? (
            <View />
          ) : loadError && !source ? (
            <ErrorState
              error={loadError}
              onRetry={() => void (scope.kind === "repo" ? policy : defaults).refetch()}
              retrying={(scope.kind === "repo" ? policy : defaults).isFetching}
            />
          ) : !ready ? (
            <SectionSkeleton />
          ) : (
            <SettingsContext.Provider value={ctx}>
              <m.div
                key={`${scope.kind}:${repo ?? ""}:${section}`}
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                transition={{ duration: 0.16, ease: "easeOut" }}
              >
                <View />
              </m.div>
            </SettingsContext.Provider>
          )}

          <SaveBar
            dirty={changeCount}
            saving={save.isPending}
            error={dirty && blockers[0] ? blockers[0] : undefined}
            onSave={() => {
              if (canSave) save.mutate();
              // Save and Cmd/Ctrl+S are live while something is changed; say why a
              // blocked one did nothing instead of ignoring it.
              else if (dirty && blockers[0] && !save.isPending) toast.error(blockers[0]);
            }}
            onDiscard={() => setLoaded((prev) => (prev ? { ...prev, draft: prev.original } : prev))}
          />
        </div>
      </div>
      {dialog}
    </PageShell>
  );
}

function sameDraft(a: Draft, b: Draft, scope: Scope["kind"]): boolean {
  return changedSections(a, b, scope).size === 0;
}

function SectionSkeleton() {
  const t = useT();
  // The blocks are drawn for the eye only; a screen reader hears one
  // "Loading…" while a scope or a section is fetched.
  return (
    <div role="status">
      <span className="sr-only">{t("common.loading")}</span>
      <div className="space-y-6" aria-hidden>
        <div className="space-y-2">
          <Skeleton className="h-6 w-48" />
          <Skeleton className="h-4 w-96 max-w-full" />
        </div>
        {[0, 1].map((g) => (
          <div key={g} className="space-y-2">
            <Skeleton className="h-4 w-32" />
            <div className="rounded-[var(--radius)] border border-[var(--color-border)] px-4">
              <SkeletonRows rows={3} />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
