"use client";

// Page-local until the shared Composer sits in the Ask header on every page; replace then.

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";

import { Composer } from "@/components/chat/composer";
import { chatsApi, type ProjectOut } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import type { QaRepoOption } from "@/lib/use-qa-repos";
import { Label } from "@/components/ui/label";
import { ScopePicker, type Scope } from "./scope-picker";

/** The question typed on a list page, handed to the chat that opens. */
export const FIRST_QUESTION_KEY = (chatId: string) => `ask:first:${chatId}`;

/**
 * Ask a first question in one step: pick what to ask about, type, send. The
 * chat is created, opened, and the question is sent there.
 */
export function AskComposer({
  projects,
  repos,
  repoLabel,
  initialScope,
  scopeLocked = false,
  heading = true,
}: {
  projects: ProjectOut[];
  repos: QaRepoOption[];
  repoLabel: (slug: string) => string;
  initialScope?: Scope | null;
  /** The scope is fixed (the project page): no picker. */
  scopeLocked?: boolean;
  heading?: boolean;
}) {
  const t = useT();
  const router = useRouter();
  const token = useToken();
  const [question, setQuestion] = useState("");
  const [picked, setPicked] = useState<Scope | null | undefined>(undefined);

  // Until the person picks, ask about the most recent project, else the first
  // repository that has documentation, else the first repository.
  const fallback: Scope | null =
    initialScope ??
    (projects[0] ? { kind: "project", id: projects[0].id }
      : repos.find((r) => r.hasVault) ? { kind: "repo", slug: repos.find((r) => r.hasVault)!.slug }
      : repos[0] ? { kind: "repo", slug: repos[0].slug } : null);
  // A project deleted under the picker must not stay selected.
  const pickedGone = picked?.kind === "project" && !projects.some((p) => p.id === picked.id);
  const scope = picked === undefined || pickedGone ? fallback : picked;

  const start = useMutation({
    mutationFn: async () => {
      const chat = await chatsApi.create(
        token!,
        scope!.kind === "project"
          ? { project_id: scope!.id, name: null }
          : { repo_slug: scope!.slug, name: null },
      );
      return chat;
    },
    onSuccess: (chat) => {
      try {
        sessionStorage.setItem(FIRST_QUESTION_KEY(chat.id), question.trim());
      } catch {
        /* storage blocked: the chat opens empty and the question is retyped */
      }
      router.push(chat.project_id ? `/projects/${chat.project_id}/chats/${chat.id}` : `/chats/${chat.id}`);
    },
    onError: (e) =>
      toast.error(t("projects.detail.failed", { error: e instanceof Error ? e.message : String(e) })),
  });

  const send = () => {
    if (!scope || !question.trim() || start.isPending) return;
    start.mutate();
  };

  return (
    <section aria-labelledby={heading ? "ask-heading" : undefined} aria-label={heading ? undefined : t("projects.ask.composerTitle")} className="space-y-2">
      {heading && <h2 id="ask-heading" className="text-sm font-semibold">{t("projects.ask.composerTitle")}</h2>}
      {!scopeLocked && <Label htmlFor="ask-scope" className="sr-only">{t("projects.ask.scopeLabel")}</Label>}
      <Composer
        value={question}
        onChange={setQuestion}
        onSend={send}
        ariaLabel={t("projects.ask.composerTitle")}
        placeholder={t("projects.ask.composerPlaceholder")}
        disabled={start.isPending || !scope}
        scope={scopeLocked ? undefined : (
          <ScopePicker
            id="ask-scope"
            projects={projects}
            repos={repos}
            repoLabel={repoLabel}
            value={scope}
            onChange={setPicked}
          />
        )}
      />
    </section>
  );
}
