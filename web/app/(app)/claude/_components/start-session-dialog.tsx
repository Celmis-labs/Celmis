// Page-local: no shared component for this yet.
"use client";

/**
 * "Start a session": the form that used to sit above the list, in a dialog
 * (the whole screen on a phone). The prompt is the first and largest field;
 * repository or project, mode, model and attachments follow.
 *
 * Everything the form sends is unchanged: the repository slug (or a project
 * id and the add-on repositories), the mode, the model alias, and the
 * attachments staged before the session exists. The state lives here, not in
 * the dialog's body, so a draft survives Cancel.
 */

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";

import {
  alertsApi, claudeApi, AGENT_MODELS, type AgentMode, type ProjectOut,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { FileDrop } from "@/components/ui/file-drop";
import { FormDialog } from "@/components/ui/form-dialog";
import { Select, type SelectOption } from "@/components/ui/select";
import { Tag } from "@/components/ui/badge";
import { Textarea } from "@/components/ui/textarea";

/** A project is picked through the same select as a repo, so the two are one
 *  namespace: `project:<id>` never collides with a slug, which cannot contain
 *  a colon. */
const PROJECT_PREFIX = "project:";

/** Mirrors MAX_SESSION_REPOS in src/api/routers/claude_code.py. Duplicated on
 *  purpose: the server is the authority and refuses anything over it, this
 *  copy only exists so the user is told before pressing start. */
const MAX_SESSION_REPOS = 5;

/** What the attach button offers: text a model can read, images, and 1C files. */
const ACCEPT =
  ".txt,.log,.md,.csv,.tsv,.json,.yaml,.yml,.diff,.patch,.sql,.xml,.ini,.toml,.conf,.png,.jpg,.jpeg,.gif,.webp,.erf,.epf,.bin";

export type StartRepo = { value: string; label: string; readOnly?: boolean };
export type Prefill = { prompt: string; repo: string; alert: string };

export function StartSessionDialog({
  open, onOpenChange, repos, projects, prefill, onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  repos: StartRepo[];
  projects: ProjectOut[];
  prefill: Prefill | null;
  onCreated: () => void;
}) {
  const t = useT();
  const token = useToken();
  const router = useRouter();
  // Either a slug or `project:<id>`: "what should the agent see" is one
  // question, and asking it twice invites contradictory answers.
  const [repo, setRepo] = useState("");
  // Repos cloned ALONGSIDE the primary one. Kept separate from `repo` so the
  // common single-repo flow is unchanged: pick one, press start.
  const [extraRepos, setExtraRepos] = useState<string[]>([]);
  const [prompt, setPrompt] = useState("");
  const [mode, setMode] = useState<AgentMode>("standard");
  const [model, setModel] = useState("");
  // `field-sizing: content` only landed in Safari 26; on the iOS versions in
  // the wild today the CSS is inert, so the box has to be grown by hand.
  const promptRef = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const el = promptRef.current;
    if (!el || CSS.supports?.("field-sizing", "content")) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, window.innerHeight * 0.4)}px`;
  }, [prompt, open]);

  // A hand-off from an alert or a dependency fills the form: the prompt once,
  // and the repository as soon as the registered ones are known (they may
  // arrive after the page does).
  const [appliedAt, setAppliedAt] = useState<number | null>(null);
  if (prefill && appliedAt !== repos.length) {
    setAppliedAt(repos.length);
    if (appliedAt === null) setPrompt(prefill.prompt);
    // Match the alert's repo hint against registered slugs (exact or substring).
    if (prefill.repo && !repo) {
      const hit = repos.find(
        (r) => r.value === prefill.repo || r.value.includes(prefill.repo.replace("/", "-")),
      );
      if (hit) setRepo(hit.value);
    }
  }

  const projectPicked = repo.startsWith(PROJECT_PREFIX);
  const pickedProject = projectPicked
    ? projects.find((p) => p.id === repo.slice(PROJECT_PREFIX.length)) ?? null
    : null;
  // A project that vanished between render and submit (deleted elsewhere,
  // refetched away) leaves the sentinel selected with nothing behind it. The
  // sentinel must never resolve to itself: it would travel to the server as a
  // repository named "project:<uuid>".
  const projectGone = projectPicked && !pickedProject;
  const projectEmpty = Boolean(pickedProject) && pickedProject!.repos.length === 0;
  // What the pick itself brings in: every repo of a project, in the order it
  // was added, or the single repo. Members the workspace no longer registers
  // are NOT filtered out: the server refuses them by name, which the user can
  // act on, whereas quietly auditing a subset of the project it named is the
  // kind of silence nobody notices.
  const baseSlugs = projectPicked
    ? pickedProject?.repos.map((r) => r.repo_slug) ?? []
    : repo
      ? [repo]
      : [];
  const extras = extraRepos.filter((s) => !baseSlugs.includes(s));
  // With nothing selected the add-ons are not a session of their own.
  const allSlugs = baseSlugs.length ? [...baseSlugs, ...extras] : [];
  const overLimit = allSlugs.length > MAX_SESSION_REPOS;
  const chipCandidates = repos.filter((r) => !baseSlugs.includes(r.value));

  // Changing the pick invalidates the add-ons: they were chosen against the
  // previous selection, and silently carrying them over is how a session ends
  // up cloning a repo nobody asked for.
  const pick = (v: string) => {
    setRepo(v);
    setExtraRepos([]);
  };

  const options: SelectOption[] = [
    ...projects.map((p) => ({
      value: `${PROJECT_PREFIX}${p.id}`,
      label: p.name,
      group: t("nav.projects"),
      hint: t("claude.projectRepoCount", { count: p.repos.length }),
    })),
    ...repos.map(({ readOnly, ...r }) => ({
      ...r,
      group: t("nav.repositories"),
      ...(readOnly ? { hint: t("claude.repoReadOnly") } : {}),
    })),
  ];

  // Files attached BEFORE the session exists. They are uploaded straight away
  // and held under a server-minted staging id, which the create call carries;
  // the runner then moves them into the clone and names them in the first
  // prompt. Holding them in memory until submit would lose them to a refresh
  // and put a multi-megabyte screenshot in React state.
  const [stagingId, setStagingId] = useState<string | null>(null);
  const [staged, setStaged] = useState<{ name: string; bytes: number }[]>([]);
  const [staging, setStaging] = useState(false);

  const stage = async (file: File | null) => {
    if (!file || !token) return;
    setStaging(true);
    try {
      const r = await claudeApi.stageAttachment(token, file, stagingId);
      // Recorded per file: one rejected file (wrong type, over the size cap)
      // must not discard the id the successful uploads were minted under.
      setStagingId(r.staging_id);
      setStaged((cur) => [...cur, { name: r.name, bytes: r.bytes }]);
    } catch (err) {
      toast.error((err as Error).message);
    } finally {
      setStaging(false);
    }
  };

  const create = useMutation({
    // A project pick sends the project and the ADD-ONS, never the expansion:
    // this list was read when the page rendered, and the server re-reads
    // membership at submit time precisely so a repo dropped from the project
    // meanwhile is not cloned. Sending both would union the two and resurrect
    // it.
    mutationFn: () =>
      claudeApi.createSession(token!, pickedProject ? "" : allSlugs[0], prompt.trim(), {
        mode, model,
        repo_slugs: pickedProject ? extras : allSlugs,
        project_id: pickedProject?.id ?? null,
        staging_id: stagingId,
      }),
    onSuccess: (s) => {
      toast.success(t("claude.sessionStarted"));
      setPrompt("");
      setStaged([]);
      setStagingId(null);
      onOpenChange(false);
      if (prefill?.alert && token) {
        void alertsApi.patch(token, prefill.alert, { status: "acked", session_id: s.id })
          .catch(() => undefined);
      }
      onCreated();
      router.push(`/claude/${s.id}`);
    },
  });

  // The mutation outlives the dialog body, so an error from the last try
  // would still be there on reopening. A fresh open starts without it.
  const resetCreate = create.reset;
  useEffect(() => {
    if (open) resetCreate();
  }, [open, resetCreate]);

  const repoError = overLimit
    ? t("claude.tooManyRepos", { count: allSlugs.length, max: MAX_SESSION_REPOS })
    : projectEmpty || projectGone
      ? t(projectEmpty ? "claude.projectEmpty" : "claude.projectGone")
      : undefined;

  return (
    <FormDialog
      open={open}
      onOpenChange={onOpenChange}
      size="md"
      title={t("claude.start.title")}
      description={t("claude.start.description")}
      submitLabel={t("claude.startSession")}
      submitting={create.isPending}
      submitDisabled={
        allSlugs.length === 0 || overLimit || prompt.trim().length < 3 || staging
        || projectEmpty || projectGone
      }
      error={create.isError ? (create.error as Error).message : undefined}
      onSubmit={() => create.mutate()}
    >
      <Field label={t("claude.start.promptLabel")}>
        {(p) => (
          <Textarea
            {...p}
            ref={promptRef}
            placeholder={t("claude.promptPlaceholder")}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            className="field-sizing-content max-h-[40vh] min-h-36 overflow-y-auto"
          />
        )}
      </Field>

      <Field label={t(projects.length ? "claude.start.repoOrProject" : "claude.start.repo")} error={repoError}>
        {(p) => (
          <Select
            id={p.id}
            value={repo}
            onChange={pick}
            options={options}
            className="w-full"
            placeholder={t(projects.length ? "claude.pickRepoOrProject" : "claude.pickRepo")}
          />
        )}
      </Field>

      {baseSlugs.length > 0 && chipCandidates.length > 0 && (
        <Field
          label={t("claude.alsoClone")}
          hint={allSlugs.length > 1 && !overLimit ? t("claude.alsoCloneHint", { count: allSlugs.length }) : undefined}
        >
          <div role="group" className="flex flex-wrap gap-2">
            {chipCandidates.map((r) => {
              const on = extraRepos.includes(r.value);
              return (
                <Button
                  key={r.value}
                  type="button"
                  variant={on ? "secondary" : "outline"}
                  size="sm"
                  aria-pressed={on}
                  className="max-w-full"
                  onClick={() =>
                    setExtraRepos((cur) => (on ? cur.filter((v) => v !== r.value) : [...cur, r.value]))
                  }
                >
                  <span className="truncate">{r.label}</span>
                </Button>
              );
            })}
          </div>
        </Field>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        <Field
          label={t("claude.start.mode")}
          hint={t(mode === "workflow" ? "claude.modeWorkflowHint" : "claude.modeStandardHint")}
        >
          {(p) => (
            <Select
              id={p.id}
              value={mode}
              onChange={(v) => setMode(v as AgentMode)}
              options={[
                { value: "standard", label: t("claude.mode.standard") },
                { value: "workflow", label: t("claude.mode.workflow") },
              ]}
              className="w-full"
            />
          )}
        </Field>
        <Field label={t("claude.start.model")} hint={t("claude.modelHint")}>
          {(p) => (
            <Select
              id={p.id}
              value={model}
              onChange={setModel}
              options={AGENT_MODELS.map((m) => ({
                value: m,
                label: m === "" ? t("claude.modelDefault") : t(`claude.model.${m}`),
              }))}
              className="w-full"
            />
          )}
        </Field>
      </div>

      {/* Attach BEFORE starting: what people want to attach is the production
          log or the screenshot that made them open the session at all. */}
      <Field label={t("claude.attachBefore")} optional>
        {(p) => (
          <div className="space-y-2">
            <FileDrop
              id={p.id}
              variant="button"
              value={null}
              onChange={(f) => void stage(f)}
              accept={ACCEPT}
              disabled={staging}
            />
            {staged.length > 0 && (
              <ul className="m-0 flex list-none flex-wrap gap-2 p-0">
                {staged.map((f, i) => (
                  <li key={`${f.name}-${i}`}>
                    <Tag className="text-dense">
                      {f.name} · {Math.max(1, Math.round(f.bytes / 1024))} KB
                    </Tag>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </Field>
    </FormDialog>
  );
}
