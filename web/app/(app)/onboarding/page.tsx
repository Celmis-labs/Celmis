"use client";

/**
 * Home › Setup — the seven steps from an empty install to a working platform,
 * one open at a time.
 *
 *   1. Workspace          a workspace of your own (the shared "default" one is
 *                         read-only for keys); only the superadmin creates one.
 *   2. Model provider     a key, tested before it is saved.
 *   3. Code host          a token, verified (and its permissions listed).
 *   4. Repository         added and indexed here, with progress.
 *   5. Documentation      generated here, for the repository from step 4.
 *   6. Claude Code        optional: done when connected OR skipped.
 *   7. First finding      the dependency audit, ending with something to check.
 *
 * Each step reads live state (use-setup-progress) so the page is always true
 * and can be revisited. A done step is one line with what was set and a
 * "Change" link to the page that owns the value: this page writes a setting
 * for the first time and never keeps a second copy of its form.
 */

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useSession } from "next-auth/react";
import { CheckIcon, ChevronRightIcon, MapPinIcon, ShieldCheckIcon } from "lucide-react";

import {
  api, llmApi, workspacesApi,
  type RepoAddRequest, type RepoOut, type ScopeCatalogue, type ConnectionVerifyResult,
} from "@/lib/api";
import { FirstProofStep } from "@/components/first-proof-step";
import { ScenarioCards } from "@/components/scenario-cards";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { invalidateWorkspaceLists } from "@/lib/workspace-cache";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { SPOTLIGHT_KEY } from "@/lib/tour";
import { cn } from "@/lib/utils";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { ProgressLine } from "@/components/ui/progress";
import { SecretField } from "@/components/ui/secret-field";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Stepper, type StepItem } from "@/components/ui/stepper";
import { TokenScopes, type TokenScope } from "@/components/ui/token-scopes";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import {
  ADMIN_STEPS, CHANGE_HREF, JOB_LIMIT_MS, SETUP_STEPS, newlyDone, providerSummary, type SetupStepId,
} from "./_components/setup-logic";
import { useSetupJob } from "./_components/use-setup-job";
import { useSetupProgress } from "./_components/use-setup-progress";

const LLM_PROVIDERS = [
  { value: "google", label: "Google Gemini" },
  { value: "anthropic", label: "Anthropic (Claude)" },
  { value: "openai", label: "OpenAI" },
  { value: "openrouter", label: "OpenRouter" },
  { value: "groq", label: "Groq" },
  { value: "mistral", label: "Mistral AI" },
  { value: "deepseek", label: "DeepSeek" },
  { value: "together_ai", label: "Together AI" },
  { value: "dashscope", label: "Qwen (Alibaba Cloud Model Studio)" },
  { value: "moonshot", label: "Kimi (Moonshot AI)" },
];
const GIT_PROVIDERS = [
  { value: "github", label: "GitHub" },
  { value: "gitlab", label: "GitLab" },
  { value: "bitbucket", label: "Bitbucket" },
];
const providerLabel = (list: { value: string; label: string }[], v: string) =>
  list.find((p) => p.value === v)?.label ?? v;

const slugify = (s: string) =>
  s.toLowerCase().trim().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);

/** The submit of the open step is the page's one accent button; on a phone it
 *  spans the row so the thumb finds it. */
const SUBMIT = "w-full sm:w-auto";

export default function OnboardingPage() {
  const t = useT();
  const router = useRouter();
  const qc = useQueryClient();
  const p = useSetupProgress();
  const canManage = useCanManageWorkspace();

  // The Guides disclosure opens from a link (`/onboarding?guides=open`), which
  // is where /capabilities is expected to land.
  const guidesFromUrl = useSyncExternalStore(
    () => () => {},
    () => new URLSearchParams(window.location.search).get("guides") === "open",
    () => false,
  );
  const [guidesToggled, setGuidesToggled] = useState<boolean | null>(null);
  const guidesOpen = guidesToggled ?? guidesFromUrl;
  const setGuidesOpen = (f: (o: boolean) => boolean) => setGuidesToggled(f(guidesOpen));

  // Progress is announced when a step completes: a polite live region, written
  // only when the set of done steps gained a member.
  const before = useRef<boolean[] | null>(null);
  const stepsRef = useRef<HTMLDivElement>(null);
  const [announcement, setAnnouncement] = useState("");
  useEffect(() => {
    if (p.loading) return;
    const finished = newlyDone(before.current, p.steps);
    if (finished) {
      setAnnouncement(t("onboarding.setup.announce", {
        step: t(`onboarding.setup.step.${finished}`), done: p.doneCount, total: p.total,
      }));
      // The button that finished the step has unmounted with its body: put
      // focus on the title of the step that opened, unless the person has
      // already moved somewhere else on the page.
      const root = stepsRef.current;
      const active = document.activeElement;
      if (root && (!active || active === document.body || root.contains(active))) {
        const title = root.querySelector<HTMLElement>('li[aria-current="step"] > div > span');
        if (title) { title.tabIndex = -1; title.focus(); }
      }
    }
    before.current = p.steps;
    // `p.steps` is a new array each render; its content is what matters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.loading, p.steps.join(",")]);

  // "Show me where": stash the spotlight target (already translated) and
  // navigate — the destination page reads the key and highlights the control.
  const showWhere = (path: string, el: string, titleKey: string, descKey: string) => {
    try {
      sessionStorage.setItem(
        SPOTLIGHT_KEY,
        JSON.stringify({ el, title: t(titleKey), desc: t(descKey) }),
      );
    } catch { /* still navigate — worst case, no spotlight */ }
    router.push(path);
  };
  const whereLink = (path: string, el: string, titleKey: string, descKey: string) => (
    <Button type="button" size="sm" variant="ghost"
      onClick={() => showWhere(path, el, titleKey, descKey)}>
      <MapPinIcon aria-hidden /> {t("onboarding.showWhere")}
    </Button>
  );

  const doneById = Object.fromEntries(SETUP_STEPS.map((id, i) => [id, p.steps[i]])) as Record<SetupStepId, boolean>;
  // A person who cannot write a workspace key sees that step locked, with who
  // to ask, instead of a form the server would refuse.
  // Creating a workspace is the superadmin's alone, so for anyone else that
  // step is locked with who to ask, and does not hold the checklist back.
  const { data: session, status: sessionStatus } = useSession();
  const needsAdmin = (id: SetupStepId) =>
    !doneById[id] && (
      (ADMIN_STEPS.includes(id) && canManage === false) ||
      (id === "workspace" && sessionStatus === "authenticated" && !session?.isSuperadmin)
    );
  // The open step is the first one not done that this person can act on. The
  // optional Claude step never holds the checklist back: it is offered under
  // the open step instead (see ClaudeOptional).
  const current: SetupStepId =
    SETUP_STEPS.find((id) => !doneById[id] && !needsAdmin(id) && id !== "claude") ?? "proof";

  const reposList = p.repos.data ?? [];
  const indexedRepo = reposList.find((r) => r.indexed);
  const readySlugs = new Set((p.qaRepos.data ?? []).filter((r) => r.is_ready).map((r) => r.repo_slug));
  const audit = p.depsRun.data?.summary as { repos_scanned?: number } | undefined;

  const lock = (id: SetupStepId): string | undefined => {
    if (id === "workspace" && needsAdmin(id)) return t("onboarding.ws.askSuperadmin");
    if (needsAdmin(id)) return t("onboarding.setup.askAdmin");
    if (doneById[id]) return undefined;
    if (id === "docs" && !p.repoIndexed) return t("onboarding.setup.needIndexed");
    if (id === "proof" && !p.repoAdded) return t("onboarding.setup.needRepo");
    return undefined;
  };
  const summaryOf: Record<SetupStepId, string | undefined> = {
    workspace: p.active?.name,
    llm: providerSummary(p.llm.data?.provider_keys ?? [], (v) => providerLabel(LLM_PROVIDERS, v)),
    git: (p.conns.data ?? [])
      .filter((c) => c.connected && c.provider !== "jira")
      .map((c) => [providerLabel(GIT_PROVIDERS, c.provider), c.account_label].filter(Boolean).join(" · "))
      .join(", "),
    repo: indexedRepo
      ? t("onboarding.setup.sum.repo", { name: indexedRepo.full_name, count: reposList.filter((r) => r.indexed).length })
      : undefined,
    docs: readySlugs.size > 0 ? [...readySlugs].join(", ") : undefined,
    claude: p.claudeConnected ? t("onboarding.setup.sum.claudeOn") : p.claudeDone ? t("onboarding.setup.sum.claudeSkipped") : undefined,
    proof: t("onboarding.setup.sum.proof", { count: audit?.repos_scanned ?? 0 }),
  };

  const claudeBody = (
    <div className="space-y-3">
      <p className="text-sm text-[var(--color-muted-foreground)]">{t("onboarding.claude.body")}</p>
      <div className="flex flex-wrap items-center gap-2">
        <Link href="/claude" className={buttonVariants({ variant: "outline", size: "sm" })}>
          {t("onboarding.claude.cta")}
        </Link>
        {whereLink("/claude", '[data-tour="claude-connect"]', "tour.spot.claude.title", "tour.spot.claude.desc")}
        {!p.claudeDone && (
          <Button type="button" size="sm" variant="ghost" onClick={p.skipClaude}>
            {t("onboarding.claude.skip")}
          </Button>
        )}
      </div>
    </div>
  );
  // While the optional Claude step is undecided and the open step is a later
  // one, its two choices sit under the open step.
  const claudeOffered = !p.claudeDone && SETUP_STEPS.indexOf(current) > SETUP_STEPS.indexOf("claude");
  const withClaudeOffer = (id: SetupStepId, node: React.ReactNode) =>
    id === current && claudeOffered ? (
      <div className="space-y-4">
        {node}
        <div className="space-y-2 border-t border-[var(--color-border)] pt-3">
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("onboarding.setup.claudeOptional")}</p>
          <div className="flex flex-wrap items-center gap-2">
            <Link href="/claude" className={buttonVariants({ variant: "outline", size: "sm" })}>
              {t("onboarding.claude.cta")}
            </Link>
            <Button type="button" size="sm" variant="ghost" onClick={p.skipClaude}>
              {t("onboarding.claude.skip")}
            </Button>
          </div>
        </div>
      </div>
    ) : node;

  const body: Record<SetupStepId, React.ReactNode> = {
    workspace: (
      <WorkspaceStep done={doneById.workspace} activeName={p.active?.name} activeSlug={p.active?.slug}
        onDone={() => p.ws.refetch()} />
    ),
    llm: <LlmStep onDone={() => p.llm.refetch()} />,
    git: <GitStep onDone={() => p.conns.refetch()} />,
    repo: (
      <RepoStep repos={reposList} refetch={() => qc.invalidateQueries({ queryKey: ["repos"] })}
        where={whereLink("/repositories", '[data-tour="add-repo"]', "tour.spot.addRepo.title", "tour.spot.addRepo.desc")} />
    ),
    docs: (
      <DocsStep repos={reposList} ready={readySlugs} docsLanguage={p.llm.data?.docs_language}
        docsEngine={p.llm.data?.docs_engine}
        refetch={() => qc.invalidateQueries({ queryKey: ["qa-available-repos"] })}
        where={whereLink("/repositories", '[data-tour="generate-vault"]', "tour.spot.vault.title", "tour.spot.vault.desc")} />
    ),
    claude: claudeBody,
    proof: (
      <div className="space-y-3">
        <p className="text-sm text-[var(--color-muted-foreground)]">{t("onboarding.proof.body")}</p>
        <FirstProofStep hasRepo={p.repoAdded} />
      </div>
    ),
  };

  const items: StepItem[] = SETUP_STEPS.map((id) => ({
    id,
    title: t(`onboarding.setup.step.${id}`),
    summary: summaryOf[id],
    optional: id === "claude",
    lockedReason: lock(id),
    body: withClaudeOffer(id, body[id]),
  }));

  return (
    <PageShell width="wide" className="pb-24 sm:pb-8">
      <PageHeader
        variant="current"
        // The same name as its tab, palette entry and breadcrumb.
        title={t("nav.onboarding")}
        description={t("onboarding.setup.description")}
        tabs={<SectionTabs set="dashboard" />}
      />

      {/* One column: a checklist is read top to bottom, and a 1,600px line
          of form is not a better form. The header and tabs keep the page's
          width so the tabs do not move between Overview and Setup. */}
      <div className="max-w-3xl space-y-8">
        <ProgressLine
          sentence={t("onboarding.setup.progress", { done: p.doneCount, total: p.total })}
          value={p.doneCount}
          max={p.total}
        />
        <p role="status" aria-live="polite" className="sr-only">{announcement}</p>

        {p.allDone && (
          <Callout
            tone="success"
            variant="soft"
            action={
              <Link href="/projects" className={buttonVariants({ size: "sm" })}>
                {t("onboarding.readyCta")}
              </Link>
            }
          >
            <strong className="font-semibold">{t("onboarding.readyTitle")}</strong>{" "}
            {t("onboarding.readyBody")}
          </Callout>
        )}

        {p.loading ? (
          <SkeletonRows rows={7} />
        ) : (
          <div ref={stepsRef}>
            <Stepper
              steps={items}
              current={current}
              label={t("onboarding.setup.title")}
              onChange={(id) => router.push(CHANGE_HREF[id as SetupStepId])}
            />
          </div>
        )}

        {/* The scenario cards of the old "What you can do" page, folded away
            at the foot: a reference, not a step. */}
        <section aria-labelledby="setup-guides" className="border-t border-[var(--color-border)] pt-4">
          <h2 id="setup-guides" className="text-sm font-semibold">
            <Button
              type="button"
              variant="ghost"
              aria-expanded={guidesOpen}
              aria-controls="setup-guides-panel"
              onClick={() => setGuidesOpen((o) => !o)}
              className="h-auto min-h-11 w-full justify-start gap-2 whitespace-normal px-0 py-2 text-left text-[var(--color-foreground)] hover:bg-transparent sm:min-h-9"
            >
              <ChevronRightIcon aria-hidden
                className={cn("size-4 shrink-0 text-[var(--color-muted-foreground)] transition-transform duration-150 motion-reduce:transition-none", guidesOpen && "rotate-90")} />
              {t("onboarding.guides.title")}
              <span className="font-normal text-[var(--color-muted-foreground)]">{t("onboarding.guides.hint")}</span>
            </Button>
          </h2>
          <div id="setup-guides-panel" hidden={!guidesOpen} className="pt-3">
            {guidesOpen && <ScenarioCards heading={false} />}
          </div>
        </section>
      </div>
    </PageShell>
  );
}

function WorkspaceStep({
  done, activeName, activeSlug, onDone,
}: {
  done: boolean; activeName?: string; activeSlug?: string; onDone: () => void;
}) {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  const [name, setName] = useState("");
  // POST /api/workspaces is the superadmin's alone; anyone else would get a
  // bare 403 from this button. Everybody else's own workspace is provisioned
  // at sign-in, so they are told how to get it back instead.
  const { data: session } = useSession();
  const isSuperadmin = Boolean(session?.isSuperadmin);

  const create = useMutation({
    mutationFn: () => workspacesApi.create(token!, name.trim(), slugify(name), ""),
    onSuccess: () => {
      toast.success(t("onboarding.ws.created"));
      setName("");
      invalidateWorkspaceLists(qc);
      onDone();
    },
    onError: (e) => toast.error((e as Error).message),
  });

  return (
    <div className="space-y-3">
      <p className="text-sm text-[var(--color-muted-foreground)]">{t("onboarding.ws.body")}</p>
      {activeName && (
        <p className="text-xs text-[var(--color-muted-foreground)]">
          {t("onboarding.ws.current")}: <span className="font-medium text-[var(--color-foreground)]">{activeName}</span>
          {activeSlug === "default" && <> · <span className="text-[var(--color-warning)]">{t("onboarding.ws.defaultWarn")}</span></>}
        </p>
      )}
      {!done && !isSuperadmin && (
        <Callout tone="info" variant="soft">{t("onboarding.ws.askSuperadmin")}</Callout>
      )}
      {!done && isSuperadmin && (
        <form
          className="flex flex-col gap-3 sm:flex-row sm:items-end"
          onSubmit={(e) => { e.preventDefault(); if (name.trim() && !create.isPending) create.mutate(); }}
        >
          <Field label={t("onboarding.ws.nameLabel")} className="sm:flex-1">
            <Input value={name} placeholder={t("onboarding.ws.namePlaceholder")} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Button type="submit" className={SUBMIT} disabled={!name.trim()} loading={create.isPending}>
            {t("onboarding.ws.createBtn")}
          </Button>
        </form>
      )}
    </div>
  );
}

function LlmStep({ onDone }: { onDone: () => void }) {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  const [provider, setProvider] = useState("google");
  const [key, setKey] = useState("");
  const [tested, setTested] = useState<{ ok: boolean; detail: string } | null>(null);

  const test = useMutation({
    mutationFn: () => llmApi.testConnection(token!, { provider, api_key: key.trim() }),
    onSuccess: (r) => setTested({ ok: r.ok, detail: r.detail || (r.ok ? "OK" : "failed") }),
    onError: (e) => setTested({ ok: false, detail: (e as Error).message }),
  });
  const save = useMutation({
    mutationFn: () => llmApi.saveConfig(token!, { provider_keys: { [provider]: key.trim() } }),
    onSuccess: () => {
      toast.success(t("onboarding.llm.saved"));
      qc.invalidateQueries({ queryKey: ["llm-config"] });
      setKey("");
      onDone();
    },
    onError: (e) => toast.error((e as Error).message),
  });

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => { e.preventDefault(); if (key.trim() && !save.isPending) save.mutate(); }}
    >
      <p className="text-sm text-[var(--color-muted-foreground)]">{t("onboarding.llm.body")}</p>
      <div className="grid gap-4 sm:grid-cols-[14rem_minmax(0,1fr)]">
        <Field label={t("onboarding.llm.provider")}>
          {(c) => (
            <Select id={c.id} value={provider} options={LLM_PROVIDERS} className="w-full"
              onChange={(v) => { setProvider(v); setTested(null); }} />
          )}
        </Field>
        <SecretField
          label={t("onboarding.llm.keyLabel")}
          value={key}
          placeholder="sk-..."
          onChange={(v) => { setKey(v); setTested(null); }}
          error={tested && !tested.ok ? tested.detail : undefined}
        />
      </div>
      {tested?.ok && (
        <p role="status" className="flex items-center gap-1.5 text-xs font-medium text-[var(--color-success)]">
          <CheckIcon aria-hidden className="size-3.5" /> {tested.detail}
        </p>
      )}
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:items-center">
        <Button type="button" variant="outline" disabled={!key.trim()} loading={test.isPending}
          onClick={() => test.mutate()}>
          {t("onboarding.llm.test")}
        </Button>
        <Button type="submit" className={SUBMIT} disabled={!key.trim()} loading={save.isPending}>
          {t("onboarding.llm.save")}
        </Button>
      </div>
    </form>
  );
}

/** The permissions the chosen token needs, from the server's own catalogue
 *  (the same one Connections reads), in the shared disclosure table. */
function GitTokenScopes({ provider, kind }: { provider: string; kind?: string | null }) {
  const token = useToken();
  const t = useT();
  const cat = useQuery({
    queryKey: ["connection-scopes"],
    queryFn: () => api<ScopeCatalogue>("/api/connections/scopes", { token }),
    enabled: !!token,
    staleTime: 10 * 60 * 1000,
  });
  if (!cat.data) return null;
  const effective = kind && cat.data.kinds[kind] ? kind : cat.data.default_kind[provider];
  const needs = (effective && cat.data.kinds[effective]) || [];
  if (needs.length === 0) return null;
  const scopes: TokenScope[] = needs.map((n) => {
    const purpose = t(`connections.scope.${n.key}`);
    return {
      scope: n.label,
      required: n.required,
      purpose: purpose === `connections.scope.${n.key}` ? n.purpose : purpose,
    };
  });
  return <TokenScopes scopes={scopes} title={t("onboarding.setup.scopesTitle")} />;
}

function GitStep({ onDone }: { onDone: () => void }) {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  const [provider, setProvider] = useState("github");
  const [tok, setTok] = useState("");
  const [email, setEmail] = useState("");
  const [workspace, setWorkspace] = useState("");
  const [result, setResult] = useState<ConnectionVerifyResult | null>(null);

  const verify = useMutation({
    mutationFn: () =>
      api<ConnectionVerifyResult>(`/api/connections/${provider}`, {
        token, method: "PUT",
        json: {
          provider, token: tok.trim(),
          email: provider === "bitbucket" ? email.trim() || null : null,
          workspace: provider === "bitbucket" ? workspace.trim() || null : null,
        },
      }),
    onSuccess: (r) => {
      setResult(r);
      if (r.ok) {
        if (r.missing_scopes?.length) {
          toast.warning(t("connections.scopesMissingToast", {
            name: providerLabel(GIT_PROVIDERS, provider),
            scopes: r.missing_scopes.map((m) => m.label).join(", "),
          }));
        } else {
          toast.success(t("onboarding.git.connected"));
        }
        qc.invalidateQueries({ queryKey: ["connections"] });
        setTok("");
        onDone();
      }
    },
    onError: (e) => setResult({ ok: false, provider, error: (e as Error).message }),
  });
  const failed = result && !result.ok ? (result.error || t("onboarding.git.failed")) : undefined;

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => { e.preventDefault(); if (tok.trim() && !verify.isPending) verify.mutate(); }}
    >
      <p className="text-sm text-[var(--color-muted-foreground)]">{t("onboarding.git.body")}</p>
      <div className="grid gap-4 sm:grid-cols-[14rem_minmax(0,1fr)]">
        <Field label={t("onboarding.git.provider")}>
          {(c) => (
            <Select id={c.id} value={provider} options={GIT_PROVIDERS} className="w-full"
              onChange={(v) => { setProvider(v); setResult(null); }} />
          )}
        </Field>
        <SecretField
          label={t("onboarding.git.tokenLabel")}
          value={tok}
          placeholder="ghp_... / glpat-..."
          onChange={(v) => { setTok(v); setResult(null); }}
          error={failed}
        />
      </div>
      {provider === "bitbucket" && (
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t("onboarding.git.email")}>
            <Input value={email} onChange={(e) => setEmail(e.target.value)} />
          </Field>
          <Field label={t("onboarding.git.workspace")}>
            <Input value={workspace} onChange={(e) => setWorkspace(e.target.value)} />
          </Field>
        </div>
      )}
      <GitTokenScopes provider={provider} kind={result?.token_kind} />
      <div>
        <Button type="submit" className={SUBMIT} disabled={!tok.trim()} loading={verify.isPending}>
          <ShieldCheckIcon aria-hidden /> {t("onboarding.setup.verifySave")}
        </Button>
      </div>
    </form>
  );
}

/** What adding a repository did about its graph (same wording as the
 *  Repositories page, which owns these messages). */
function addedKey(r: RepoOut): string {
  switch (r.index_status) {
    case "queued": return "repositories.addedIndexing";
    case "already_queued": return "repositories.addedIndexPending";
    case "already_indexed": return "repositories.addedIndexed";
    default: return "repositories.addedNotIndexed";
  }
}
const indexInFlight = (r: RepoOut) => r.index_status === "queued" || r.index_status === "already_queued";

/** Poll `refetch` every `ms` while `active`. */
function usePoll(active: boolean, refetch: () => unknown, ms: number) {
  const fn = useRef(refetch);
  useEffect(() => { fn.current = refetch; });
  useEffect(() => {
    if (!active) return;
    const id = window.setInterval(() => { void fn.current(); }, ms);
    return () => window.clearInterval(id);
  }, [active, ms]);
}

function RepoStep({
  repos, refetch, where,
}: {
  repos: RepoOut[]; refetch: () => unknown; where: React.ReactNode;
}) {
  const token = useToken();
  const t = useT();
  const [url, setUrl] = useState("");
  const repo = repos.find((r) => !r.indexed) ?? repos[0];
  // The index job is known to be running from the moment it started (kept
  // across a reload) until the badge flips, a new error appears, or the limit.
  const job = useSetupJob("celmis:setup-job:index", repo?.slug, JOB_LIMIT_MS.index, repo?.last_index_error);

  const add = useMutation({
    mutationFn: (u: string) => {
      const body: RepoAddRequest = { url: u, auto_review: false, branch: null };
      return api<RepoOut>("/api/repos", { method: "POST", token, json: body });
    },
    onSuccess: async (r) => {
      const name = r.full_name;
      (indexInFlight(r) || r.index_status === "already_indexed" ? toast.success : toast.info)(t(addedKey(r), { name }));
      setUrl("");
      await refetch();
      if (indexInFlight(r)) job.start(r.slug);
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const indexNow = useMutation({
    mutationFn: () => api<RepoOut>(`/api/repos/${repo!.slug}/index`, { method: "POST", token }),
    onMutate: () => job.start(),
    onSuccess: async () => { toast.success(t("repositories.indexedSuccess")); await refetch(); },
    onError: async (e: Error) => {
      toast.error(t("repositories.indexFailed", { message: e.message }));
      await refetch();
    },
    onSettled: () => job.stop(),
  });

  const running = !!repo && !repo.indexed && (indexNow.isPending || job.phase === "running");
  usePoll(running && !indexNow.isPending, () => { job.expired(); return refetch(); }, 5000);

  if (!repo) {
    return (
      <form
        className="space-y-4"
        onSubmit={(e) => { e.preventDefault(); const u = url.trim(); if (u && !add.isPending) add.mutate(u); }}
      >
        <p className="text-sm text-[var(--color-muted-foreground)]">{t("onboarding.repo.body")}</p>
        <Field label={t("repositories.urlOrSlug")} hint={t("repositories.urlHint")}>
          <Input value={url} placeholder="https://github.com/owner/repo" autoComplete="off"
            onChange={(e) => setUrl(e.target.value)} />
        </Field>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" className={SUBMIT} disabled={!url.trim()} loading={add.isPending}>
            {t("onboarding.setup.addRepo")}
          </Button>
          {where}
        </div>
      </form>
    );
  }
  return (
    <div className="space-y-3">
      <p className="text-sm">
        <span className="font-mono text-xs">{repo.full_name}</span>{" "}
        <span className="text-[var(--color-muted-foreground)]">{t("onboarding.setup.repoAdded")}</span>
      </p>
      {running ? (
        <ProgressLine
          sentence={t("onboarding.setup.indexing", { name: repo.full_name })}
          estimate={t("onboarding.setup.mayLeave")}
          link={{ href: "/repositories", label: t("onboarding.setup.openRepos") }}
        />
      ) : (
        <>
          {repo.last_index_error && (
            <Callout tone="danger" variant="soft">
              <span className="break-words">{repo.last_index_error}</span>
            </Callout>
          )}
          {job.phase === "stalled" && !repo.indexed && (
            <Callout tone="warning" variant="soft">{t("onboarding.setup.jobStalled")}</Callout>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" className={SUBMIT} onClick={() => indexNow.mutate()}>
              {t("onboarding.setup.indexNow")}
            </Button>
            {where}
          </div>
        </>
      )}
    </div>
  );
}

function DocsStep({
  repos, ready, docsLanguage, docsEngine, refetch, where,
}: {
  repos: RepoOut[]; ready: Set<string>; docsLanguage?: string; docsEngine?: string;
  refetch: () => unknown; where: React.ReactNode;
}) {
  const token = useToken();
  const t = useT();
  // The repository from step 4: the first indexed one without documentation.
  const repo = repos.find((r) => r.indexed && !ready.has(r.slug));
  // The server does not report a documentation run's own state, so the start
  // is remembered (across a reload) and believed only up to a limit.
  const job = useSetupJob("celmis:setup-job:docs", repo?.slug, JOB_LIMIT_MS.docs, undefined);

  const generate = useMutation({
    mutationFn: () =>
      api<{ detail: string; language?: string; queued?: boolean }>(
        `/api/repos/${repo!.slug}/generate-vault`,
        { method: "POST", token, json: { language: docsLanguage ?? "uk", engine: docsEngine ?? "api" } },
      ),
    onSuccess: (r) => {
      // A deduped request is not a started one; say so and keep the button.
      if (r.queued === false) { toast.info(r.detail); return; }
      toast.success(r.detail);
      job.start();
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const running = !!repo && job.phase === "running";
  usePoll(running, () => { job.expired(); return refetch(); }, 6000);

  if (!repo) return <p className="text-sm text-[var(--color-muted-foreground)]">{t("onboarding.setup.needIndexed")}</p>;
  return (
    <div className="space-y-3">
      <p className="text-sm text-[var(--color-muted-foreground)]">{t("onboarding.vault.body")}</p>
      <p className="text-sm">
        <span className="font-mono text-xs">{repo.full_name}</span>
      </p>
      {running ? (
        <ProgressLine
          sentence={t("onboarding.setup.generating", { name: repo.full_name })}
          estimate={t("onboarding.setup.mayLeave")}
          link={{ href: "/repositories", label: t("onboarding.setup.openRepos") }}
        />
      ) : (
        <>
          {job.phase === "stalled" && (
            <Callout tone="warning" variant="soft">{t("onboarding.setup.jobStalled")}</Callout>
          )}
          <Callout tone="info" variant="soft">{t("onboarding.setup.callsModel")}</Callout>
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" className={SUBMIT} loading={generate.isPending} onClick={() => generate.mutate()}>
              {t("onboarding.setup.generate")}
            </Button>
            {where}
          </div>
        </>
      )}
    </div>
  );
}
