"use client";

/**
 * /settings/llm — Models and providers.
 *
 *   Providers      keys per vendor, one row each, and the LiteLLM proxy
 *   Model choices  provider + model for every LLM surface (chat, agent,
 *                  review, embeddings), the review agents, the vector store
 *   Prices         what a call to each proxy alias costs
 *   Catalogue      every model Celmis knows, with its price
 *
 * Each surface picks its own provider+model independently; keys are shared.
 * /settings/models and /byok land here.
 */

import Link from "next/link";
import { Suspense, useCallback, useEffect, useId, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSession } from "next-auth/react";
import { toast } from "sonner";
import {
  BrainIcon, DatabaseIcon, GitPullRequestIcon, LockIcon, MessagesSquareIcon, RefreshCwIcon,
  WandIcon, ZapIcon,
} from "lucide-react";

import {
  claudeApi, llmApi, vectorStoreApi, workspacesApi, REVIEW_AGENTS,
  type AgentLLMOverride, type AgentSettings, type LLMConfig, type LLMProfile,
  type LLMSurface, type ReviewAgent,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import {
  AgentLLMRow, BaseReasoning, DEFAULT_AGENT_MAX_OUTPUT, agentDraftFrom, agentEntryToSave,
  agentMaxOutError, agentMaxOutLimit, storedReasoning, useAgentCapabilities,
  type AgentDraft,
} from "@/components/agent-llm-controls";
import { LocalSetupGuidePanel } from "@/components/local-setup-guide";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import {
  Card, CardContent, CardDescription, CardHeader, CardTitle,
} from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

import { CatalogueTab } from "./_components/catalogue-tab";
import {
  changedRows, profileDiff, profileProblem, vectorStoreChanges,
  type ProfileFields, type ProfileScope,
} from "./_components/choices-draft";
import {
  ChoicesFormProvider, useChoicesCard, useChoicesForm, useGoProviders, useSyncedState,
} from "./_components/choices-form";
import { useLeaveGuard } from "./_components/leave-guard";
import { SaveBar } from "./_components/save-bar";
import { PricesTab } from "./_components/prices-tab";
import { LITELLM, PROVIDERS } from "./_components/providers";
import { ProvidersTab } from "./_components/providers-tab";
import { TestResultPanel, type TestOutcome } from "./_components/test-result-panel";

const PROVIDER_OPTIONS = PROVIDERS.map((p) => ({ value: p.id, label: p.name }));

// Embeddings can only go where LiteLLM has an embeddings route. Its
// embedding() dispatch has no anthropic or groq branch at all, and OpenRouter
// serves no embedding models in its catalog — so those three stayed in this
// dropdown only to fail at index time, after the person who picked one had
// left the page. Chat/review/agent keep the full vendor list.
const EMBEDDING_PROVIDER_IDS: string[] = ["google", "openai", "mistral"];
const EMBEDDING_PROVIDER_OPTIONS = PROVIDER_OPTIONS.filter(
  (o) => EMBEDDING_PROVIDER_IDS.includes(o.value),
);

// Self-hosted (OpenAI-compatible) — the same slug the embeddings side already
// uses in src/config.py. Deliberately NOT in PROVIDERS: the keys card demands
// a key and links a vendor console, and a local server has neither.
const SELF_HOSTED = "openai_compatible";
// The keyless-local sentinel ("local-no-key") lives on the BACKEND: the test
// endpoint accepts a missing key for this provider, so the UI simply omits
// the field instead of inventing a placeholder credential.
// Chat, review and the agent planner may point at a self-hosted server (they
// share one LiteLLM path); embeddings are pinned by the operator in the
// server environment — see the info entry on that card.
//
// Its LABEL is `settings.llm.selfHostedOption` and not a literal here. Every
// dictionary already translates that parenthetical inside the instructions
// that tell you to pick this entry — "choose “Self-hosted (kompatibilní s
// OpenAI)”" — so an English option sat under fifteen sentences naming it in
// something else, and the sentence and the option now read the same key.

// The embeddings dropdown's version of the entry above. NOT a saveable
// provider — selecting it reveals the operator instructions (EMBEDDING_* env
// variables) instead, because indexing ships the customer's source code to
// the embedder, so where it runs is decided by whoever controls the server.
const SELF_HOSTED_INFO = "__self_hosted_info__";


// Review output languages — native names, no i18n needed.
const REVIEW_LANGS = [
  { value: "en", label: "English" }, { value: "uk", label: "Українська" },
  { value: "pl", label: "Polski" }, { value: "de", label: "Deutsch" },
  { value: "fr", label: "Français" }, { value: "es", label: "Español" },
  { value: "pt", label: "Português" }, { value: "it", label: "Italiano" },
  { value: "nl", label: "Nederlands" }, { value: "cs", label: "Čeština" },
  { value: "sk", label: "Slovenčina" }, { value: "ro", label: "Română" },
  { value: "hu", label: "Magyar" }, { value: "bg", label: "Български" },
  { value: "el", label: "Ελληνικά" }, { value: "tr", label: "Türkçe" },
  { value: "sv", label: "Svenska" }, { value: "no", label: "Norsk" },
  { value: "da", label: "Dansk" }, { value: "fi", label: "Suomi" },
  { value: "et", label: "Eesti" }, { value: "lv", label: "Latviešu" },
  { value: "lt", label: "Lietuvių" }, { value: "hr", label: "Hrvatski" },
  { value: "sr", label: "Srpski" }, { value: "ka", label: "ქართული" },
  { value: "he", label: "עברית" }, { value: "ar", label: "العربية" },
  { value: "hi", label: "हिन्दी" }, { value: "vi", label: "Tiếng Việt" },
  { value: "th", label: "ไทย" }, { value: "id", label: "Bahasa Indonesia" },
  { value: "ms", label: "Bahasa Melayu" }, { value: "ja", label: "日本語" },
  { value: "ko", label: "한국어" }, { value: "zh-CN", label: "简体中文" },
  { value: "zh-TW", label: "繁體中文" },
];

type TabId = "providers" | "choices" | "prices" | "catalogue";
const TAB_IDS: TabId[] = ["providers", "choices", "prices", "catalogue"];
/** Anchors other pages link to (review runs, the tour): they live in Model choices. */
const CHOICES_ANCHORS = ["review-fallback", "review-agents"];
/** The cards of Model choices, top to bottom: the order they are saved in. */
const CHOICES_CARDS = ["chat", "agent", "review", "agents", "onec_check", "embeddings", "vector"];

/** A dot and a screen-reader word on a tab that holds unsaved changes. */
function UnsavedDot({ count }: { count: number }) {
  const t = useT();
  if (count <= 0) return null;
  return (
    <>
      <span aria-hidden className="ml-1.5 inline-block size-1.5 rounded-full bg-[var(--color-primary)]" />
      <span className="sr-only">{t("settings.llm.hub.tab.unsaved", { count })}</span>
    </>
  );
}

/** Follows ?tab= when the address changes without a reload (the guided tour and
 *  in-app links push a new URL while this page stays mounted). */
function TabFromUrl({ onTab }: { onTab: (tab: TabId) => void }) {
  const q = useSearchParams().get("tab");
  useEffect(() => {
    if (q && TAB_IDS.includes(q as TabId)) onTab(q as TabId);
    // No ?tab: a bare link to an anchor in Model choices (#review-agents) opens
    // that tab; anything else is the default tab.
    else if (CHOICES_ANCHORS.includes(window.location.hash.slice(1))) onTab("choices");
    else onTab("providers");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);
  return null;
}

export default function LLMConfigPage() {
  const token = useToken();
  const qc = useQueryClient();
  const t = useT();
  const { data: session } = useSession();
  const wsMe = useQuery({
    queryKey: ["workspaces-me"],
    queryFn: () => workspacesApi.me(token!),
    enabled: !!token,
  });
  const activeRole = wsMe.data?.workspaces.find((w) => w.id === wsMe.data?.active_id)?.role;
  // Keys are per-workspace now: a user manages the workspace they own/administer
  // (everyone owns their personal workspace) — or if they're a global admin.
  const isAdmin =
    Boolean(session?.isAdmin) || activeRole === "owner" || activeRole === "admin";
  const config = useQuery({
    queryKey: ["llm-config"],
    queryFn: () => llmApi.getConfig(token!),
    enabled: !!token,
  });

  // The tab is part of the address (?tab=prices), so a link or a refresh lands
  // on the same one. Read once, written with replaceState, so the page
  // needs no Suspense boundary and renders the same on the server. An anchor
  // that lives in Model choices (#review-fallback) opens that tab.
  const [tab, setTabState] = useState<TabId>(() => {
    if (typeof window === "undefined") return "providers";
    const q = new URLSearchParams(window.location.search).get("tab") as TabId | null;
    if (q && TAB_IDS.includes(q)) return q;
    return CHOICES_ANCHORS.includes(window.location.hash.slice(1)) ? "choices" : "providers";
  });
  const setTab = (next: string) => {
    if (!TAB_IDS.includes(next as TabId)) return;
    setTabState(next as TabId);
    const url = new URL(window.location.href);
    if (next === "providers") url.searchParams.delete("tab");
    else url.searchParams.set("tab", next);
    url.hash = "";
    window.history.replaceState(null, "", url);
  };
  // An anchor other pages link to (#review-agents) is scrolled to once its tab
  // is on screen. It is read at load and again whenever the hash changes, so a
  // link followed while the page is already open on another tab still lands.
  const pendingAnchor = useRef<string>(
    typeof window === "undefined" ? "" : window.location.hash.slice(1),
  );
  useEffect(() => {
    if (!pendingAnchor.current || tab !== "choices" || !config.data) return;
    const id = pendingAnchor.current;
    pendingAnchor.current = "";
    document.getElementById(id)?.scrollIntoView();
  }, [tab, config.data]);
  useEffect(() => {
    const onHash = () => {
      const id = window.location.hash.slice(1);
      if (!CHOICES_ANCHORS.includes(id)) return;
      pendingAnchor.current = id;
      if (tab === "choices") document.getElementById(id)?.scrollIntoView();
      else setTabState("choices");
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [tab]);

  // Model choices is one form: every card reports its changes here, and the
  // tab stays mounted while another tab is open so a switch loses nothing.
  const [pricesCount, setPricesCount] = useState(0);
  const goProviders = useCallback(() => setTab("providers"), []);
  const form = useChoicesForm(CHOICES_CARDS, goProviders);
  const choicesCount = form.count;
  const unsaved = choicesCount + pricesCount;
  useEffect(() => {
    if (unsaved === 0) return;
    const onLeave = (e: BeforeUnloadEvent) => { e.preventDefault(); };
    window.addEventListener("beforeunload", onLeave);
    return () => window.removeEventListener("beforeunload", onLeave);
  }, [unsaved]);
  // A link inside the app does not unload the page, so beforeunload never
  // fires for it: ask in the page's own dialog instead.
  const router = useRouter();
  const { confirm: confirmLeave, dialog: leaveDialog } = useConfirm();
  useLeaveGuard(
    unsaved > 0,
    () => confirmLeave({
      title: t("settings.llm.hub.leave.title"),
      description: t("settings.llm.hub.leave.body"),
      confirmLabel: t("settings.llm.hub.leave.confirm"),
      danger: true,
    }),
    (to) => router.push(to),
  );
  // On a phone the tab row scrolls sideways; keep the selected tab in view.
  const tabRowRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    tabRowRef.current
      ?.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]')
      ?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [tab, config.data]);
  // ⌘S / Ctrl+S saves Model choices while it is the open tab.
  const formSave = form.save;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (tab === "choices" && (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s" && choicesCount > 0) {
        e.preventDefault();
        void formSave();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [tab, choicesCount, formSave]);

  const onKeysSaved = () => {
    void qc.invalidateQueries({ queryKey: ["llm-config"] });
    void qc.invalidateQueries({ queryKey: ["provider-models"] });
  };

  return (
    <PageShell width="wide">
      <Suspense fallback={null}>
        <TabFromUrl onTab={(next) => setTabState(next)} />
      </Suspense>
      <PageHeader
        variant="current"
        title={t("settings.llm.hub.title")}
        description={t("settings.llm.hub.description")}
        tabs={<SectionTabs set="settings" />}
      />

      {!isAdmin && wsMe.isSuccess && (
        <Callout tone="info">
          <div className="flex items-center gap-2">
            <LockIcon aria-hidden className="size-3.5 shrink-0" />
            {t("settings.llm.hub.lockedLine")}
          </div>
        </Callout>
      )}

      {config.isError && (
        <Callout tone="danger">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{t("common.loadError")}: {(config.error as Error).message}</span>
            <Button size="sm" variant="outline" onClick={() => config.refetch()}>{t("common.retry")}</Button>
          </div>
        </Callout>
      )}
      {config.isLoading && (
        <div role="status" aria-busy="true" className="space-y-3">
          <span className="sr-only">{t("common.loading")}</span>
          <Skeleton className="h-9 w-80 max-w-full" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
        </div>
      )}

      {config.data && (
        <Tabs value={tab} onValueChange={setTab} className="gap-6">
          <div ref={tabRowRef} className="max-w-full overflow-x-auto">
            <TabsList className="min-w-max" aria-label={t("settings.llm.hub.tabsLabel")}>
              <TabsTrigger value="providers">{t("settings.llm.hub.tab.providers")}</TabsTrigger>
              <TabsTrigger value="choices">
                {t("settings.llm.hub.tab.choices")}<UnsavedDot count={choicesCount} />
              </TabsTrigger>
              <TabsTrigger value="prices">
                {t("settings.llm.hub.tab.prices")}<UnsavedDot count={pricesCount} />
              </TabsTrigger>
              <TabsTrigger value="catalogue">{t("settings.llm.hub.tab.catalogue")}</TabsTrigger>
            </TabsList>
          </div>

          <TabsContent value="providers" className="mt-0">
            <ProvidersTab config={config.data} isAdmin={isAdmin} onSaved={onKeysSaved} />
          </TabsContent>

          {/* Kept mounted: the drafts of every card live in this panel, so it
              stays in the document (hidden) while Providers or Prices is open. */}
          <TabsContent value="choices" keepMounted className="mt-0 space-y-4">
          <ChoicesFormProvider value={form.ctx}>
            <p className="max-w-2xl text-sm text-[var(--color-muted-foreground)]">
              {t("settings.llm.hub.choices.intro")}
            </p>
            <ProfileCard isAdmin={isAdmin} surface="chat" icon={<MessagesSquareIcon className="h-4 w-4" />}
              title={t("settings.llm.chatTitle")} description={t("settings.llm.chatDescription")}
              config={config.data} />
            {/* Its own profile rather than borrowing chat's. Borrowing was
                wrong in both directions: a workspace that points chat at a
                strong, expensive model paid that for a JSON classification, and
                one that points chat at something cheap got a planner that
                misreads sentences. */}
            <ProfileCard isAdmin={isAdmin} surface="agent" icon={<WandIcon className="h-4 w-4" />}
              title={t("settings.llm.agentTitle")} description={t("settings.llm.agentDescription")}
              config={config.data} />
            <ProfileCard isAdmin={isAdmin} surface="review" icon={<GitPullRequestIcon className="h-4 w-4" />}
              title={t("settings.llm.reviewTitle")} description={t("settings.llm.reviewDescription")}
              config={config.data} />
            {/* Directly under the review card, because everything on it is a
                refinement of the model chosen there — each agent either inherits
                that model or replaces it for itself. */}
            <ReviewAgentsCard isAdmin={isAdmin} config={config.data} />
            <ProfileCard isAdmin={isAdmin} surface="onec_check" icon={<WandIcon className="h-4 w-4" />}
              title={t("settings.llm.onecCheckTitle")} description={t("settings.llm.onecCheckDescription")}
              config={config.data} />
            <ProfileCard isAdmin={isAdmin} surface="embeddings" icon={<DatabaseIcon className="h-4 w-4" />}
              title={t("settings.llm.embeddingsTitle")}
              description={t("settings.llm.embeddingsDescription")}
              config={config.data} embeddings />
            <VectorStoreCard globalAdmin={Boolean(session?.isAdmin)} />
          </ChoicesFormProvider>
            <SaveBar
              dirty={form.count > 0}
              saving={form.saving}
              canSave={form.canSave}
              count={form.count}
              note={form.note ?? undefined}
              onSave={() => void form.save()}
              onDiscard={form.discard}
            />
          </TabsContent>

          {/* Kept mounted while another tab is open, so price edits that are
              not saved yet survive a tab switch. */}
          <TabsContent value="prices" keepMounted className="mt-0">
            <PricesTab config={config.data} isAdmin={isAdmin} active={tab === "prices"}
              onGoProviders={() => setTab("providers")} onDirtyChange={setPricesCount} />
          </TabsContent>

          <TabsContent value="catalogue" className="mt-0">
            <CatalogueTab isAdmin={isAdmin} />
          </TabsContent>
        </Tabs>
      )}
      {leaveDialog}
    </PageShell>
  );
}

// ─── Vector store (installation-level) ──────────────────────────────

function VectorStoreCard({ globalAdmin }: { globalAdmin: boolean }) {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  const cfg = useQuery({
    queryKey: ["vector-store"],
    queryFn: () => vectorStoreApi.get(token!),
    enabled: !!token,
  });
  const [type, setType] = useState<string>("");
  const [url, setUrl] = useState("");
  const [key, setKey] = useState("");
  const effType = type || cfg.data?.type || "local";
  // The address as of the last save in this visit: the field is not prefilled
  // from the server, so "changed" means changed against what was last sent.
  const [savedUrl, setSavedUrl] = useState("");

  const save = useMutation({
    mutationFn: () => vectorStoreApi.save(token!, { type: effType, url, api_key: key }),
    onSuccess: () => {
      setKey("");
      setSavedUrl(url);
    },
    onSettled: () => { void qc.invalidateQueries({ queryKey: ["vector-store"] }); },
  });
  useChoicesCard("vector", {
    title: t("settings.vs.title"),
    count: globalAdmin ? vectorStoreChanges(cfg.data?.type, savedUrl, { type, url, key }) : 0,
    valid: true,
  }, {
    save: async () => { await save.mutateAsync(); },
    discard: () => { setType(""); setUrl(savedUrl); setKey(""); },
  });
  const uid = useId();
  const test = useMutation({
    mutationFn: () => vectorStoreApi.test(token!, { type: effType, url, api_key: key }),
    onSuccess: (r) => (r.ok ? toast.success(r.detail) : toast.error(r.detail)),
    onError: (e) => toast.error((e as Error).message),
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <DatabaseIcon className="h-4 w-4" /> {t("settings.vs.title")}
        </CardTitle>
        <CardDescription>{t("settings.vs.description")}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {cfg.data && (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <Badge variant="brand">{cfg.data.type}</Badge>
            {cfg.data.url && <code className="text-xs">{cfg.data.url}</code>}
            <span className="text-xs text-[var(--color-muted-foreground)]">
              {t("settings.vs.source", { source: cfg.data.source })}
            </span>
          </div>
        )}
        {globalAdmin ? (
          <>
            <div className="grid gap-3 sm:grid-cols-[1fr_2fr]">
              <Label htmlFor={`${uid}-type`} className="sr-only">{t("settings.vs.title")}</Label>
              <Select id={`${uid}-type`} className="w-full" value={effType} onChange={(v) => setType(v)}
                options={[
                  { value: "local", label: t("settings.vs.local") },
                  { value: "qdrant", label: t("settings.vs.qdrant") },
                  { value: "pinecone", label: t("settings.vs.pinecone") },
                  { value: "weaviate", label: t("settings.vs.weaviate") },
                ]} />
              {effType === "qdrant" ? (
                <Input placeholder="https://xyz.cloud.qdrant.io  /  http://qdrant:6333"
                  aria-label={t("settings.vs.urlLabel")} autoComplete="off"
                  value={url} onChange={(e) => setUrl(e.target.value)} />
              ) : <div className="flex items-center text-xs text-[var(--color-muted-foreground)]">
                    {effType === "local"
                      ? t("settings.vs.localHint")
                      : t("settings.vs.plannedHint")}
                  </div>}
            </div>
            {effType === "qdrant" && (
              <Input type="password" placeholder={t("settings.vs.keyPlaceholder")}
                aria-label={t("settings.vs.keyPlaceholder")} autoComplete="off"
                value={key} onChange={(e) => setKey(e.target.value)} />
            )}
            <div className="flex gap-2">
              <Button size="sm" variant="outline" loading={test.isPending}
                onClick={() => test.mutate()}>{t("settings.llm.testButton")}</Button>
            </div>
            <p className="text-xs text-[var(--color-muted-foreground)]">{t("settings.vs.note")}</p>
          </>
        ) : (
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("settings.vs.adminOnly")}</p>
        )}
      </CardContent>
    </Card>
  );
}


// ─── One profile (chat / review / embeddings) ────────────────────────

/** `data-tour` ids of the surface cards (src/automation/tour.py). */
const PROFILE_CARD_TOUR: Partial<Record<LLMSurface, string>> = {
  chat: "llm-chat-card",
  agent: "llm-agent-card",
  review: "llm-review-card",
  embeddings: "llm-embeddings-card",
};

function ProfileCard({
  surface, icon, title, description, config, embeddings, isAdmin: workspaceAdmin,
}: {
  surface: LLMSurface;
  icon: React.ReactNode; title: string; description: string;
  config: LLMConfig; embeddings?: boolean; isAdmin: boolean;
}) {
  const token = useToken();
  const qc = useQueryClient();
  const t = useT();
  // Embeddings are ONE installation-wide setting (one shared vector
  // collection), stored on the default workspace whichever workspace is
  // active — so who may edit them is the backend's answer
  // (`embeddings_editable` = global admin), not this workspace's role. A
  // workspace owner used to get an enabled card whose save landed in a blob
  // nothing reads; now they get it read-only, with the reason.
  const isAdmin = embeddings ? Boolean(config.embeddings_editable) : workspaceAdmin;
  const prof: LLMProfile = config.profiles[surface];
  // Ids that bind each label to its control (several cards share this code).
  const uid = useId();
  const fid = (name: string) => `${uid}-${name}`;
  // Every field is a draft that follows ITS saved value, so a partial save
  // (the profile went through, the language did not) keeps what is unsaved.
  const [provider, setProvider] = useSyncedState(prof.provider);
  const [model, setModel] = useSyncedState(prof.model);
  const [dims, setDims] = useSyncedState(String(prof.dimensions ?? 3072));
  const [baseUrl, setBaseUrl] = useSyncedState(prof.base_url ?? "");
  const [localKey, setLocalKey] = useState("");
  // Review card only: the model a failing agent retries on once the primary
  // is exhausted. "" = no fallback, which is also the backend's default.
  const [fallbackModel, setFallbackModel] = useSyncedState(config.review_fallback_model ?? "");
  // Review card only: the base reasoning level agents on "inherit" run with.
  const savedReasoning = config.review_reasoning != null ? String(config.review_reasoning) : "";
  const [baseReasoning, setBaseReasoning] = useSyncedState(savedReasoning);
  // The four settings that used to save the moment they changed. They are
  // part of the tab's form now, like everything else on the card.
  const savedEngine = config.review_engine ?? "api";
  const savedLanguage = config.review_language ?? "en";
  const savedDocsLanguage = config.docs_language ?? "uk";
  const savedDocsEngine = config.docs_engine ?? "api";
  const [engine, setEngine] = useSyncedState<string>(savedEngine);
  const [language, setLanguage] = useSyncedState(savedLanguage);
  const [docsLanguage, setDocsLanguage] = useSyncedState(savedDocsLanguage);
  const [docsEngine, setDocsEngine] = useSyncedState(savedDocsEngine);
  const goProviders = useGoProviders();

  // Chat, review and the agent planner share one LiteLLM path
  // (build_llm_client → resolve_profile → api_base), so all three may point
  // at a self-hosted server. Embeddings get the info entry below instead.
  const selfHostedAllowed = surface === "chat" || surface === "review" || surface === "agent";
  const isLocal = selfHostedAllowed && provider === SELF_HOSTED;
  // The embeddings info entry: not a provider, reveals the operator
  // instructions instead of a form — see SELF_HOSTED_INFO.
  const isEmbeddingsInfo = Boolean(embeddings) && provider === SELF_HOSTED_INFO;
  // One label for both entries, because they name one thing to the reader:
  // a model served from a machine you run. Only what picking it leads to
  // differs — a form on three cards, instructions on the fourth.
  const selfHostedLabel = t("settings.llm.selfHostedOption");
  // The LiteLLM proxy. On embeddings it means the INSTALLATION embeddings
  // proxy (the default workspace's row), offered to whoever may edit the
  // shared profile, from any workspace; kept in the list whenever the shared
  // profile already uses it so a read-only viewer still sees what runs.
  const litellmOption = { value: LITELLM, label: t("llm.litellm.option") };
  const litellmOffered = embeddings
    ? Boolean(config.embeddings_editable) || prof.provider === LITELLM
    : true;
  const isLitellm = provider === LITELLM;
  const providerOptions = embeddings
    ? [...EMBEDDING_PROVIDER_OPTIONS,
       ...(litellmOffered ? [litellmOption] : []),
       { value: SELF_HOSTED_INFO, label: selfHostedLabel }]
    : selfHostedAllowed
      ? [...PROVIDER_OPTIONS, litellmOption, { value: SELF_HOSTED, label: selfHostedLabel }]
      : [...PROVIDER_OPTIONS, litellmOption];
  // When the operator pinned embeddings in the server environment, the
  // editable profile below is not what runs — show the pinned one read-only
  // instead of a dropdown whose choice would silently be ignored.
  const eff = embeddings ? config.effective_embeddings ?? null : null;
  const envManaged = Boolean(eff);

  // Shared embeddings on LiteLLM run on the installation proxy, never this
  // workspace's own — so "connected" and the model list come from that row.
  const embProxy = config.embeddings_proxy;
  const sharedLitellm = Boolean(embeddings) && provider === LITELLM;
  const keyConnected = sharedLitellm
    ? Boolean(embProxy?.connected)
    : config.provider_keys.find((k) => k.provider === provider)?.connected;
  const models = useQuery({
    // keyConnected is part of the key so saving a provider key automatically
    // refetches the model list (a keyless fetch caches an empty 200 otherwise).
    // For the LiteLLM proxy the saved key's fingerprint is part of the
    // identity too: re-saving keeps `connected` true and would otherwise show
    // the old proxy's aliases.
    queryKey: sharedLitellm
      ? ["provider-models", provider, "embeddings", keyConnected, embProxy?.fingerprint ?? ""]
      : provider === LITELLM
        ? ["provider-models", provider, keyConnected, config.litellm?.fingerprint ?? ""]
        : ["provider-models", provider, keyConnected],
    queryFn: () => sharedLitellm
      ? llmApi.providerModels(token!, provider, "embeddings")
      : llmApi.providerModels(token!, provider),
    // Local model names are not in any catalog — a vendor /models call would
    // return nothing and its emptiness must not block this provider. The
    // embeddings info entry is not a vendor at all.
    enabled: !!token && !!provider && !isLocal && !isEmbeddingsInfo,
    staleTime: 5 * 60_000,
  });
  const options = embeddings ? (models.data?.embedding ?? []) : (models.data?.generation ?? []);

  const save = useMutation({
    // One call per thing that changed, the same calls the per-card Save and the
    // instant selects made before.
    mutationFn: async () => {
      if (diff.needsProfileCall) {
        // Embeddings go to their own endpoint: it writes the default
        // workspace's blob (the one that is read) from any workspace.
        if (embeddings) {
          await llmApi.saveEmbeddings(token!, {
            provider, model, ...(Number(dims) > 0 ? { dimensions: Number(dims) } : {}),
          });
        } else {
          await llmApi.saveConfig(token!, {
            profiles: { [surface]: {
              provider, model,
              ...(embeddings ? { dimensions: Number(dims) } : {}),
              ...(isLocal ? { base_url: baseUrl.trim() } : {}),
            } },
            // The fallback rides the same save as the review model so the backend
            // can judge the pair together — "" clears it (empty = no fallback).
            ...(surface === "review" ? { review_fallback_model: fallbackModel.trim() } : {}),
            // Only when changed: the server judges it against the model this save
            // ends up with, and an untouched value must not turn a model change
            // into a refusal about a level nobody edited.
            ...(surface === "review" && baseReasoning.trim() !== savedReasoning
              ? { review_reasoning: baseReasoning.trim() } : {}),
            // An optional key typed on this card rides along in the same save.
            // Local servers rarely need one, so it has no row in the keys card.
            ...(isLocal && localKey.trim() ? { provider_keys: { [SELF_HOSTED]: localKey.trim() } } : {}),
          });
        }
        setLocalKey("");
      }
      if (diff.engine) await llmApi.saveConfig(token!, { review_engine: engine } as Record<string, unknown>);
      if (diff.language) await llmApi.saveConfig(token!, { review_language: language } as Record<string, unknown>);
      if (diff.docsLanguage) await llmApi.saveConfig(token!, { docs_language: docsLanguage } as Record<string, unknown>);
      if (diff.docsEngine) await llmApi.saveConfig(token!, { docs_engine: docsEngine } as Record<string, unknown>);
    },
    onSettled: () => { void qc.invalidateQueries({ queryKey: ["llm-config"] }); },
  });
  // "Apply to all agents": the base level becomes the one every agent runs
  // with. Agents holding their own value would still beat it, so those are
  // reset to inherit in the same save (the agents block is sent whole — it is
  // the only way to say "stop overriding that"); their other overrides stay.
  const overridingReasoning = REVIEW_AGENTS.filter(
    (a) => storedReasoning(config.agents?.[a]) != null);
  const applyAll = useMutation({
    mutationFn: () => {
      const agents: Partial<Record<ReviewAgent, AgentLLMOverride>> = {};
      REVIEW_AGENTS.forEach((a) => {
        const rest: AgentLLMOverride = config.agents?.[a] ?? {};
        const entry: AgentLLMOverride = {};
        if (rest.model) entry.model = rest.model;
        if (rest.max_output_tokens != null) entry.max_output_tokens = rest.max_output_tokens;
        if (rest.temperature != null) entry.temperature = rest.temperature;
        if (Object.keys(entry).length > 0) agents[a] = entry;
      });
      return llmApi.saveConfig(token!, { review_reasoning: baseReasoning.trim(), agents });
    },
    onSuccess: () => {
      toast.success(t("settings.llm.base.applied"));
      qc.invalidateQueries({ queryKey: ["llm-config"] });
    },
    onError: (e) => toast.error(t("settings.llm.error", { message: (e as Error).message })),
  });
  // The LiteLLM string the capability lookups are asked about. The draft is
  // what the operator is looking at, saved or not, so it is derived here
  // rather than read back from a per-agent `effective_model`.
  const baseModelString = !model ? ""
    : provider === LITELLM ? `litellm_proxy/${model}`
      : provider === "google" ? `gemini/${model}`
        : provider === SELF_HOSTED ? `openai/${model}`
          : `${provider}/${model}`;
  const localKeyStatus = config.provider_keys.find((k) => k.provider === SELF_HOSTED);
  const [localTest, setLocalTest] = useState<TestOutcome | null>(null);
  const testLocal = useMutation({
    mutationFn: () => llmApi.testConnection(token!, {
      provider: SELF_HOSTED,
      // A typed key wins; else the saved one; else none at all — keyless is
      // the normal local case and the endpoint accepts it for this provider.
      ...(localKey.trim()
        ? { api_key: localKey.trim() }
        : localKeyStatus?.connected ? { api_key: "use-saved" } : {}),
      base_url: baseUrl.trim(),
      model: model.trim() || null,
      // The endpoint knows two test shapes: generation ("chat" — review and
      // the agent ride the same probe) and embeddings. Sending the literal
      // surface name "review" or "agent" would be a 422.
      surface: "chat",
    }),
    onSuccess: (r) => setLocalTest({ result: r }),
    // The message is the backend's detail verbatim — for a blocked private
    // address that's the actionable EGRESS_ALLOW_PRIVATE_NETWORK explanation,
    // which a generic "failed" toast used to swallow.
    onError: (e) => setLocalTest({ error: (e as Error).message }),
  });
  // LiteLLM proxy embeddings: one /v1/embeddings call with the chosen model
  // and `dimensions`, so a model that refuses or ignores the width shows up
  // here rather than at index time.
  const [proxyEmbTest, setProxyEmbTest] = useState<TestOutcome | null>(null);
  const testProxyEmbeddings = useMutation({
    mutationFn: () => llmApi.testConnection(token!, {
      provider: LITELLM,
      api_key: "use-saved",
      model: model.trim() || null,
      surface: "embeddings",
      ...(Number(dims) > 0 ? { dimensions: Number(dims) } : {}),
    }),
    onSuccess: (r) => setProxyEmbTest({ result: r }),
    onError: (e) => setProxyEmbTest({ error: (e as Error).message }),
  });
  // Inline connect for the installation embeddings proxy, shown only while
  // none exists: the same validate-then-save as the LiteLLM proxy row (https,
  // public address, model list), stored for the default workspace.
  const [embProxyUrl, setEmbProxyUrl] = useState("");
  const [embProxyKey, setEmbProxyKey] = useState("");
  const [embProxyError, setEmbProxyError] = useState<string | null>(null);
  const connectEmbProxy = useMutation({
    mutationFn: () => llmApi.saveEmbeddingsLiteLLM(token!, {
      base_url: embProxyUrl.trim(), api_key: embProxyKey.trim(),
    }),
    onSuccess: () => {
      toast.success(t("llm.litellm.embeddingsConnected"));
      setEmbProxyUrl(""); setEmbProxyKey(""); setEmbProxyError(null);
      void qc.invalidateQueries({ queryKey: ["provider-models", LITELLM] });
      void qc.invalidateQueries({ queryKey: ["llm-config"] });
    },
    onError: (e) => setEmbProxyError((e as Error).message),
  });
  const [effTest, setEffTest] = useState<TestOutcome | null>(null);
  const effKeyConnected = config.provider_keys.find((k) => k.provider === eff?.provider)?.connected;
  const testEffective = useMutation({
    mutationFn: () => llmApi.testConnection(token!, {
      provider: eff!.provider,
      // Keyless unless a key for this provider is saved — same reasoning as
      // the local test above; the env-pinned embedder is typically keyless.
      ...(effKeyConnected ? { api_key: "use-saved" } : {}),
      ...(eff!.base_url ? { base_url: eff!.base_url } : {}),
      model: eff!.model,
      surface: "embeddings",
    }),
    onSuccess: (r) => setEffTest({ result: r }),
    onError: (e) => setEffTest({ error: (e as Error).message }),
  });
  const isReview = surface === "review";
  const fallbackSame = !!fallbackModel.trim() && fallbackModel.trim() === model.trim();
  const claudeEngine = isReview && engine === "claude_code";
  // Reviews never run on a subscription token (src/review/claude_engine.py
  // resolve_auth); say so to whoever has one connected, and to nobody else.
  const claudeConn = useQuery({
    queryKey: ["claude-connection"],
    queryFn: () => claudeApi.connection(token!),
    enabled: Boolean(token) && claudeEngine,
  });
  const subscriptionConnected = claudeConn.data?.personal_kind === "oauth";
  // Vault generation runs on the chat profile (get_gemini_client resolves
  // "chat"), so the documentation language belongs on this card and not with
  // review — which is a different audience anyway: PR comments are read by
  // outside contributors on GitHub, documentation by the team.
  const isChat = surface === "chat";
  const reindex = useMutation({
    mutationFn: () => llmApi.reindexEmbeddings(token!),
    onSuccess: (r) => { toast.success(r.detail); qc.invalidateQueries({ queryKey: ["llm-config"] }); },
    onError: (e) => toast.error(t("settings.llm.error", { message: (e as Error).message })),
  });

  const saved: ProfileFields = {
    provider: prof.provider, model: prof.model, dims: String(prof.dimensions ?? 3072),
    baseUrl: prof.base_url ?? "", localKey: "", fallbackModel: config.review_fallback_model ?? "",
    baseReasoning: savedReasoning, engine: savedEngine, language: savedLanguage,
    docsLanguage: savedDocsLanguage, docsEngine: savedDocsEngine,
  };
  const draft: ProfileFields = {
    provider, model, dims, baseUrl, localKey, fallbackModel, baseReasoning,
    engine, language, docsLanguage, docsEngine,
  };
  const scope: ProfileScope = {
    surface, embeddings: Boolean(embeddings), isLocal,
    profileVisible: !claudeEngine && !envManaged && !isEmbeddingsInfo,
    editable: isAdmin,
  };
  const diff = profileDiff(saved, draft, scope);
  const problem = profileProblem(draft, scope, diff);
  useChoicesCard(surface, {
    title, count: diff.count, valid: problem === null,
    note: problem ? t("settings.llm.hub.saveBar.incomplete", { title }) : undefined,
  }, {
    save: async () => { await save.mutateAsync(); },
    discard: () => {
      setProvider(saved.provider); setModel(saved.model); setDims(saved.dims);
      setBaseUrl(saved.baseUrl); setLocalKey(""); setFallbackModel(saved.fallbackModel);
      setBaseReasoning(saved.baseReasoning); setEngine(saved.engine);
      setLanguage(saved.language); setDocsLanguage(saved.docsLanguage);
      setDocsEngine(saved.docsEngine);
    },
  });

  return (
    <Card data-tour={PROFILE_CARD_TOUR[surface]}>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">{icon} {title}</CardTitle>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {isReview && (
          <div className="grid gap-3 sm:grid-cols-[1fr_2fr]">
            <div>
              <Label htmlFor={fid("engine")}>{t("settings.llm.engineLabel")}</Label>
              <Select id={fid("engine")} className="w-full" value={engine} disabled={!isAdmin}
                onChange={(v) => setEngine(v)}
                options={[
                  { value: "api", label: t("settings.llm.engineApi") },
                  { value: "claude_code", label: t("settings.llm.engineClaude") },
                ]} />
            </div>
            <div className="flex items-end pb-1 text-xs text-[var(--color-muted-foreground)]">
              {claudeEngine ? t("settings.llm.engineClaudeHint") : t("settings.llm.engineApiHint")}
            </div>
            {claudeEngine && subscriptionConnected && (
              <Callout tone="warning" className="sm:col-span-2">
                {t("settings.llm.engineClaudeTermsWarning")}
              </Callout>
            )}
          </div>
        )}
        {isReview && (
          <div className="grid gap-3 sm:grid-cols-[1fr_2fr]">
            <div>
              <Label htmlFor={fid("language")}>{t("settings.llm.languageLabel")}</Label>
              <Select id={fid("language")} className="w-full" value={language} disabled={!isAdmin}
                onChange={(v) => setLanguage(v)}
                options={REVIEW_LANGS} />
            </div>
            <div className="flex items-end pb-1 text-xs text-[var(--color-muted-foreground)]">
              {t("settings.llm.languageHint")}
            </div>
          </div>
        )}
        {isChat && (
          <div className="grid gap-3 sm:grid-cols-[1fr_2fr]">
            <div>
              <Label htmlFor={fid("docs-language")}>{t("settings.llm.docsLanguageLabel")}</Label>
              <Select id={fid("docs-language")} className="w-full" value={docsLanguage} disabled={!isAdmin}
                onChange={(v) => setDocsLanguage(v)}
                options={REVIEW_LANGS} />
            </div>
            <div className="flex items-end pb-1 text-xs text-[var(--color-muted-foreground)]">
              {t("settings.llm.docsLanguageHint")}
            </div>
          </div>
        )}
        {isChat && (
          <div className="grid gap-3 sm:grid-cols-[1fr_2fr]">
            <div>
              <Label htmlFor={fid("docs-engine")}>{t("settings.llm.docsEngineLabel")}</Label>
              <Select id={fid("docs-engine")} className="w-full" value={docsEngine} disabled={!isAdmin}
                onChange={(v) => setDocsEngine(v)}
                options={[
                  { value: "api", label: t("settings.llm.docsEngineApi") },
                  { value: "claude_code", label: t("settings.llm.docsEngineAgent") },
                ]} />
            </div>
            <div className="flex items-end pb-1 text-xs text-[var(--color-muted-foreground)]">
              {t("settings.llm.docsEngineHint")}
            </div>
          </div>
        )}
        {embeddings && !eff && (
          <div className="space-y-1 rounded-lg border border-[var(--color-border)] bg-[var(--color-muted)]/30 px-3 py-2 text-xs text-[var(--color-muted-foreground)]">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="outline">{t("settings.llm.embeddingsScopeBadge")}</Badge>
              <span>{t("settings.llm.embeddingsInUse", { provider: prof.provider, model: prof.model })}</span>
              {prof.provider === LITELLM && embProxy?.host && (
                <span>{t("settings.llm.embeddingsProxyHost", { host: embProxy.host })}</span>
              )}
            </div>
            <p>{isAdmin ? t("settings.llm.embeddingsAdminHint") : t("settings.llm.embeddingsAdminOnly")}</p>
          </div>
        )}
        {eff && (
          <div className="flex flex-col gap-2 rounded-lg border border-[var(--color-border)] bg-[var(--color-muted)]/30 px-3 py-3">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <Badge variant="outline">{t("settings.llm.effectiveEmbeddingsBadge")}</Badge>
              <Badge variant="brand">{eff.provider}</Badge>
              <code className="text-xs">{eff.model}</code>
              {eff.dimensions != null && (
                <span className="text-xs text-[var(--color-muted-foreground)]">
                  {t("settings.llm.dimensionsLabel")}: {eff.dimensions}
                </span>
              )}
            </div>
            {eff.base_url && (
              <div className="text-xs text-[var(--color-muted-foreground)]">
                {t("settings.llm.selfHostedBaseUrlLabel")}: <code>{eff.base_url}</code>
              </div>
            )}
            <p className="text-xs text-[var(--color-muted-foreground)]">{t("settings.llm.effectiveEmbeddingsHint")}</p>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="outline" disabled={!isAdmin} loading={testEffective.isPending}
                onClick={() => testEffective.mutate()}>
                {t("settings.llm.testConnection")}
              </Button>
              <Button size="sm" variant="outline" onClick={() => reindex.mutate()} disabled={!isAdmin} loading={reindex.isPending}>
                <RefreshCwIcon aria-hidden className="h-3.5 w-3.5 mr-1" /> {t("settings.llm.reindexAll")}
              </Button>
            </div>
            <TestResultPanel outcome={effTest} />
          </div>
        )}
        {claudeEngine || envManaged ? null : (
        <div className="grid gap-3 sm:grid-cols-[1fr_2fr]">
          <div>
            <Label htmlFor={fid("provider")}>{t("settings.llm.providerLabel")}</Label>
            <Select id={fid("provider")} className="w-full" options={providerOptions}
              value={provider} disabled={!isAdmin} onChange={(v) => { setProvider(v); setModel(""); }} />
          </div>
          {isEmbeddingsInfo ? <div /> : (
          <div>
            {/* The warning sits beside the label, not inside it: a button
                inside a label becomes part of the select's name. */}
            <div>
              <Label htmlFor={fid("model")}>{t("settings.llm.modelLabel")}</Label>
              {" "}
              {!isLocal && !keyConnected && <span className="text-sm font-medium leading-none text-[var(--color-warning)]">{sharedLitellm ? t("llm.litellm.embeddingsNotConnected") : isLitellm ? t("llm.litellm.notConfigured") : (
                <Button type="button" variant="link" size="xs" className="text-[var(--color-warning)]"
                  onClick={goProviders}>
                  {t("settings.llm.hub.addKeyOnProviders")}
                </Button>
              )}</span>}
            </div>
            {isLocal ? (
              // Free text, not the catalog dropdown: the names a local server
              // serves exist nowhere but on that server, and an empty vendor
              // /models list must not block choosing one.
              <Input id={fid("model")} value={model} disabled={!isAdmin}
                placeholder={t("settings.llm.selfHostedModelPlaceholder")}
                onChange={(e) => setModel(e.target.value)} />
            ) : (() => {
              const selectOptions = [
                ...(!options.includes(model) && model ? [{ value: model, label: t("settings.llm.currentModel", { model }) }] : []),
                ...options.map((m) => ({ value: m, label: m })),
              ];
              return (
                <Select id={fid("model")} className="w-full"
                  value={model} disabled={!isAdmin || selectOptions.length === 0}
                  onChange={(v) => setModel(v)}
                  placeholder={options.length ? t("settings.llm.selectModel") : (models.isLoading ? t("settings.llm.loadingModels") : t("settings.llm.noModels"))}
                  options={selectOptions} />
              );
            })()}
          </div>
          )}
        </div>
        )}
        {/* Directly under the review model, because it modifies that exact
            choice: when the primary is overloaded, a failing agent makes one
            more attempt on this model instead of dying. The hint states the
            trade in full — liveness for comparability — because a fallback
            that kicks in silently means two runs of one PR were judged by
            different models, and the operator must have chosen that. */}
        {isReview && !claudeEngine && (
          // `id` because the reviews page links here: a run whose agent was
          // taken over by the fallback, or whose reasoning level the provider
          // refused, names this control as the remedy — the link has to land
          // on it, not at the top of a long page.
          <div id="review-fallback" className="grid gap-3 sm:grid-cols-[1fr_2fr] scroll-mt-20">
            <div>
              <Label htmlFor={fid("fallback")}>{t("settings.llm.fallbackModelLabel")}</Label>
              {isLocal ? (
                <Input id={fid("fallback")} value={fallbackModel} disabled={!isAdmin}
                  placeholder={t("settings.llm.selfHostedModelPlaceholder")}
                  aria-describedby={`${fid("fallback-hint")}${fallbackSame ? ` ${fid("fallback-error")}` : ""}`}
                  aria-invalid={fallbackSame || undefined}
                  onChange={(e) => setFallbackModel(e.target.value)} />
              ) : (
                <Select id={fid("fallback")} className="w-full"
                  value={fallbackModel} disabled={!isAdmin}
                  onChange={(v) => setFallbackModel(v)}
                  options={[
                    { value: "", label: t("settings.llm.fallbackNone") },
                    ...(fallbackModel && fallbackModel !== model && !options.includes(fallbackModel)
                      ? [{ value: fallbackModel, label: t("settings.llm.currentModel", { model: fallbackModel }) }]
                      : []),
                    // The primary is filtered out because picking it is the
                    // one pointless choice — the backend refuses it too.
                    ...options.filter((m) => m !== model).map((m) => ({ value: m, label: m })),
                  ]} />
              )}
              {fallbackSame && (
                <p id={fid("fallback-error")} role="alert" className="mt-1 text-2xs text-[var(--color-destructive)]">
                  {t("settings.llm.fallbackSameAsPrimary")}
                </p>
              )}
            </div>
            <div id={fid("fallback-hint")} className="flex items-end pb-1 text-xs text-[var(--color-muted-foreground)]">
              {t("settings.llm.fallbackModelHint")}
            </div>
          </div>
        )}
        {/* Directly under the model every agent inherits: the level they run
            with when they set none of their own. */}
        {isReview && !claudeEngine && !isLocal && (
          <BaseReasoning
            model={baseModelString}
            value={baseReasoning}
            onChange={setBaseReasoning}
            disabled={!isAdmin}
            overriding={overridingReasoning}
            // The server judges the level against the SAVED review model.
            canApply={model === prof.model && provider === prof.provider}
            applying={applyAll.isPending}
            onApply={() => applyAll.mutate()}
          />
        )}
        {isEmbeddingsInfo && (
          /* The WHY, on the page and not behind a toggle: indexing ships
             the customer's source code to the embedder, so the decision
             belongs to whoever controls the server. */
          <p className="text-xs text-[var(--color-muted-foreground)]">
            {t("settings.llm.selfHostedEmbeddingsWhy")}
          </p>
        )}
        {/* Beside the provider select, on every card, whether or not a local
            server is already chosen: that models CAN run on your own hardware
            was previously discoverable only by opening a dropdown, and the
            people who need to know it are the ones who never opened it.

            The Claude Code engine is the one case without it — reviews then
            run on a subscription and there is no provider select above at
            all, so a line pointing at one would be pointing at nothing. */}
        {!claudeEngine && (
          <LocalSetupGuidePanel
            // Picking the embeddings info entry IS the request to read the
            // instructions, and it happens long after this panel mounted — so
            // the selection is the key, and choosing it hands back a panel
            // that starts open. Leaving the entry closes it again, which is
            // the same sentence read backwards.
            key={isEmbeddingsInfo ? "self-hosted-info" : "provider"}
            hint={embeddings
              ? t("settings.llm.selfHostedHintEmbeddings")
              : t("settings.llm.selfHostedHint", { option: selfHostedLabel })}
            defaultOpen={isEmbeddingsInfo}
          />
        )}
        {isLocal && !claudeEngine && (
          <div className="flex flex-col gap-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <Label htmlFor={fid("base-url")}>{t("settings.llm.selfHostedBaseUrlLabel")}</Label>
                <Input id={fid("base-url")} placeholder="http://host.docker.internal:11434/v1"
                  value={baseUrl} disabled={!isAdmin}
                  onChange={(e) => setBaseUrl(e.target.value)} />
              </div>
              <div>
                <Label htmlFor={fid("local-key")}>{t("settings.llm.selfHostedKeyLabel")}</Label>
                <Input id={fid("local-key")} type="password" value={localKey} disabled={!isAdmin}
                  autoComplete="off" aria-describedby={fid("local-key-hint")}
                  placeholder={localKeyStatus?.connected ? t("settings.llm.savedMasked", { masked: localKeyStatus.masked }) : ""}
                  onChange={(e) => setLocalKey(e.target.value)} />
                <p id={fid("local-key-hint")} className="mt-1 text-2xs text-[var(--color-muted-foreground)]">{t("settings.llm.selfHostedKeyHint")}</p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" variant="outline"
                disabled={!isAdmin || !baseUrl.trim()} loading={testLocal.isPending}
                onClick={() => testLocal.mutate()}>
                {t("settings.llm.testConnection")}
              </Button>
            </div>
            <TestResultPanel outcome={localTest} />
          </div>
        )}
        {embeddings && !envManaged && !isEmbeddingsInfo && (
          <div className="grid gap-3 sm:grid-cols-[1fr_auto] items-end">
            <div>
              <Label htmlFor={fid("dims")}>{t("settings.llm.dimensionsLabel")}</Label>
              <Input id={fid("dims")} type="number" min={128} max={3072} value={dims} disabled={!isAdmin} onChange={(e) => setDims(e.target.value)} />
            </div>
            <Button variant="outline" onClick={() => reindex.mutate()} disabled={!isAdmin} loading={reindex.isPending}>
              <RefreshCwIcon aria-hidden className="h-3.5 w-3.5 mr-1" /> {t("settings.llm.reindexAll")}
            </Button>
          </div>
        )}
        {sharedLitellm && !envManaged && isAdmin && !embProxy?.connected && (
          <div className="space-y-2 rounded-lg border border-[var(--color-border)] px-3 py-3">
            <p className="text-xs text-[var(--color-muted-foreground)]">{t("llm.litellm.embeddingsConnectHint")}</p>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-[1fr_1fr_auto]">
              <Input aria-label={t("llm.litellm.baseUrlLabel")} autoComplete="off"
                placeholder="https://litellm.example.com" value={embProxyUrl}
                onChange={(e) => setEmbProxyUrl(e.target.value)} />
              <Input type="password" aria-label={t("llm.litellm.keyLabel")} autoComplete="off"
                placeholder={t("llm.litellm.keyPlaceholder")} value={embProxyKey}
                onChange={(e) => setEmbProxyKey(e.target.value)} />
              <Button size="sm" variant="outline" loading={connectEmbProxy.isPending}
                disabled={!embProxyUrl.trim() || !embProxyKey.trim()}
                onClick={() => { setEmbProxyError(null); connectEmbProxy.mutate(); }}>
                {connectEmbProxy.isPending ? t("llm.litellm.verifying") : t("llm.litellm.embeddingsConnect")}
              </Button>
            </div>
            {embProxyError && <TestResultPanel outcome={{ error: embProxyError }} />}
          </div>
        )}
        {embeddings && isLitellm && !envManaged && (
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" variant="outline"
                disabled={!isAdmin || !model || !keyConnected} loading={testProxyEmbeddings.isPending}
                onClick={() => testProxyEmbeddings.mutate()}>
                {t("settings.llm.testConnection")}
              </Button>
            </div>
            <TestResultPanel outcome={proxyEmbTest} />
          </div>
        )}
        {embeddings && config.embeddings_reindex_needed && (
          <div className="flex items-center gap-2 rounded-md border border-[var(--color-warning)]/40 bg-[var(--color-warning-soft)] px-3 py-2 text-xs text-[var(--color-warning)]">
            <RefreshCwIcon aria-hidden className="h-3.5 w-3.5" /> {t("settings.llm.reindexNeeded")}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

// ─── Per-agent overrides for the review agents ───────────────────────
//
// The row itself, and every decision behind it, now live in
// web/components/agent-llm-controls.tsx — because the layer that WINS over
// this one, a repository's review policy, renders the same three controls and
// a second copy of them would have drifted. The vendor-prefix note that used
// to sit here moved with them; so did `reasoningToSave`, which is the one
// function in this feature that can delete a setting nobody touched.

/**
 * Model, output ceiling and reasoning, per review agent.
 *
 * WHY THE CEILING IS ON THIS SCREEN AT ALL: the architect agent (whose remit
 * the defect and contract agents now carry) failed in 43%
 * of runs against a 4096 ceiling, because in Gemini 3.x the thinking tokens
 * are drawn from the SAME output budget as the answer — 572 reasoning tokens
 * out of 613 output in one measurement. The findings array was cut mid-JSON
 * and the agent reported "no JSON array in the reply", which reads as a model
 * failure and is really a truncation. So the number is 16384, and lowering it
 * is how you reproduce that bug on purpose.
 *
 * All three settings also exist one layer down, per repository, on
 * /admin/review-policies/<slug> → Models. That layer wins over this one; this
 * is the workspace-wide default under it, and it is still the only layer that
 * can set anything at all for the compliance agent's MODEL (repo policy has no
 * column for it).
 */
function ReviewAgentsCard({ config, isAdmin }: { config: LLMConfig; isAdmin: boolean }) {
  const token = useToken();
  const qc = useQueryClient();
  const t = useT();

  // Serialised rather than compared by identity: the config object is new on
  // every refetch, and resyncing on identity would wipe what somebody is
  // typing here each time a neighbouring card saved something.
  const storedKey = JSON.stringify(config.agents ?? {});
  const [draft, setDraft] = useState<Record<ReviewAgent, AgentDraft>>(
    () => buildDraft(config.agents),
  );
  const [syncedKey, setSyncedKey] = useState(storedKey);
  if (syncedKey !== storedKey) {
    // React's documented "adjust state when a prop changes" — during render,
    // not in an effect, so the form never paints one frame of stale values.
    setSyncedKey(storedKey);
    setDraft(buildDraft(config.agents));
  }

  // The model each agent will actually call, as the STRING we ask about —
  // verbatim, whatever shape it is in. A typed override wins; otherwise
  // `effective_model`, which the server resolved through the whole chain and
  // already prefixed. Neither is touched on the way out (see the note at the
  // top of components/agent-llm-controls.tsx): a bare "gpt-4o" is a question
  // litellm can answer, and rewriting it into the review profile's vendor is
  // what turned a known model into an unrecognised one.
  //
  // `effective_model` describes what is SAVED, so between clearing an override
  // and pressing Save it still names the model being cleared. Refetching it
  // would mean asking the server to resolve a chain for a state that does not
  // exist yet; the value corrects itself on save, and until then the row says
  // which model it asked about rather than implying a different one.
  const effectiveModels = REVIEW_AGENTS.map((agent) =>
    draft[agent].model.trim()
    || config.agents?.[agent]?.effective_model
    || "",
  );

  // One capabilities lookup per agent, on that model — at CARD level, because
  // the Save button has to refuse a value above a ceiling before the row that
  // knows the ceiling has finished rendering.
  const caps = useAgentCapabilities(effectiveModels);

  /** Refused in the form, so the server never has to 422 it. */
  const maxOutError = (i: number, agent: ReviewAgent): "range" | "over" | null =>
    agentMaxOutError(draft[agent].maxOut, caps[i].caps);
  const blocked = REVIEW_AGENTS.some((agent, i) => maxOutError(i, agent) !== null);

  /** Whichever rows are about to save a reasoning value the operator cannot
   *  see or edit, because their capabilities lookup gave no answer and is not
   *  going to. Drives the note beside Save: the save is safe, and saying so
   *  is the point.
   *
   *  A lookup still in flight is excluded on purpose — it answers in a moment
   *  and listing it would only flash a callout in and out on every page load.
   *  What is left is the two states that stay: errored (`retry: false`, so it
   *  never comes back on its own) and no model to ask about. */
  const preservingReasoning = REVIEW_AGENTS.filter(
    (agent, i) =>
      caps[i].caps === null
      && !caps[i].loading
      && storedReasoning(config.agents?.[agent]) != null,
  );

  const save = useMutation({
    mutationFn: () => {
      const agents: Partial<Record<ReviewAgent, AgentLLMOverride>> = {};
      REVIEW_AGENTS.forEach((agent, i) => {
        const entry = agentEntryToSave(
          draft[agent], config.agents?.[agent], caps[i].caps,
        );
        if (entry) agents[agent] = entry;
      });
      return llmApi.saveConfig(token!, { agents });
    },
    onSettled: () => { void qc.invalidateQueries({ queryKey: ["llm-config"] }); },
  });

  // Reviews on the Claude Code engine are one subscription pass, not the
  // agent pipeline — the same reason the review card hides its model select.
  // The controls stay visible and go read-only: which agents exist and what
  // they were pointed at is information, and hiding it would only make the
  // operator wonder where the settings went.
  const claudeEngine = (config.review_engine ?? "api") === "claude_code";
  const editable = isAdmin && !claudeEngine;
  const storedDraft = buildDraft(config.agents);
  const changed = editable ? changedRows(REVIEW_AGENTS, storedDraft, draft) : [];
  useChoicesCard("agents", {
    title: t("settings.llm.agents.title"), count: changed.length, valid: !blocked,
    note: blocked ? t("settings.llm.agents.saveBlocked") : undefined,
  }, {
    save: async () => { await save.mutateAsync(); },
    discard: () => setDraft(buildDraft(config.agents)),
  });

  return (
    <Card id="review-agents" data-tour="llm-review-agents">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <BrainIcon className="h-4 w-4" /> {t("settings.llm.agents.title")}
        </CardTitle>
        <CardDescription>
          {t("settings.llm.agents.description")}{" "}
          {t("settings.llm.agents.repoPolicyNote")}{" "}
          <Link className="underline" href="/admin/review-policies">
            {t("settings.llm.agents.repoPolicyLink")}
          </Link>.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {/* The whole reason this screen exists, in the place it gets read. */}
        <Callout tone="info">
          {t("settings.llm.agents.budgetNote", { tokens: DEFAULT_AGENT_MAX_OUTPUT })}
        </Callout>
        {claudeEngine && (
          <Callout tone="warning">{t("settings.llm.agents.claudeEngineNote")}</Callout>
        )}
        {REVIEW_AGENTS.map((agent, i) => (
          <AgentLLMRow
            key={agent}
            agent={agent}
            draft={draft[agent]}
            stored={config.agents?.[agent] ?? null}
            effective={config.agents?.[agent] ?? null}
            model={effectiveModels[i]}
            caps={caps[i].caps}
            loading={caps[i].loading}
            failed={caps[i].failed}
            limit={agentMaxOutLimit(caps[i].caps)}
            error={maxOutError(i, agent)}
            disabled={!editable}
            onChange={(patch) =>
              setDraft((prev) => ({ ...prev, [agent]: { ...prev[agent], ...patch } }))
            }
          />
        ))}
        {/* Save is deliberately NOT blocked by this: the value survives the
            press either way, and locking an operator out over a lookup that
            blipped costs more than it protects. The note exists so nobody has
            to guess what a read-only reasoning box is about to do. */}
        {editable && preservingReasoning.length > 0 && (
          <Callout tone="info">
            {t("settings.llm.agents.reasoningPreservedNote", {
              agents: preservingReasoning.join(", "),
            })}
          </Callout>
        )}
        {blocked && (
          <p className="text-right text-xs text-[var(--color-destructive)]">
            {t("settings.llm.agents.saveBlocked")}
          </p>
        )}
      </CardContent>
    </Card>
  );
}

/** The six form rows from the stored map. Per-screen, because each layer
 *  stores its overrides in its own shape; `agentDraftFrom` is the shared half
 *  and knows that an empty string means inherit. */
function buildDraft(
  stored: Partial<Record<ReviewAgent, AgentSettings>> | undefined,
): Record<ReviewAgent, AgentDraft> {
  const out = {} as Record<ReviewAgent, AgentDraft>;
  for (const agent of REVIEW_AGENTS) out[agent] = agentDraftFrom(stored?.[agent]);
  return out;
}

