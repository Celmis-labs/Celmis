"use client";

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import {
  ChevronDownIcon, ChevronLeftIcon, EyeOffIcon, FileTextIcon, MessagesSquareIcon,
  MoreHorizontalIcon, RotateCcwIcon, ShieldAlertIcon, TrashIcon, XIcon, CheckIcon,
} from "lucide-react";

import {
  ApiError, askUrl, chatsApi, projectsApi,
  type MessageMeta, type MessageOut,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useSSE } from "@/lib/use-sse";
import { useT } from "@/lib/i18n";
import { useQaRepos } from "@/lib/use-qa-repos";
import { useStoredString } from "@/lib/use-stored-string";
import { useCanManageWorkspace } from "@/lib/use-workspace-role";
import { Markdown } from "@/components/markdown";
import { ChatThread, type ThreadMessage } from "@/components/chat/chat-thread";
import { Composer } from "@/components/chat/composer";
import { SourceList } from "@/components/chat/source-list";
import { buildSources, buildSourcesCached, type SourceEntry } from "@/components/chat/sources";
import { keysForSaved } from "@/components/chat/stable-keys";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { draftAfterSend, sendFinished } from "./draft";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { useReturnFocus, withReturnFocus } from "./return-focus";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel,
  DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusPill } from "@/components/ui/status";
import { Switch } from "@/components/ui/switch";
import { FIRST_QUESTION_KEY } from "./ask-composer";
import { useRepoNames } from "./repo-names";

/** Failure code from the server -> the sentence the user reads.
 *
 *  The server sends a stable slug; the wording lives here so it can be
 *  translated, and so an unknown code (older backend, new failure) falls
 *  back to a generic sentence instead of rendering a raw provider dump. */
const CHAT_ERROR_KEYS: Record<string, string> = {
  no_api_key: "projects.chats.detail.noApiKey",
  invalid_key: "projects.chats.detail.errorInvalidKey",
  rate_limited: "projects.chats.detail.errorRateLimit",
  quota_exhausted: "projects.chats.detail.errorQuotaExhausted",
  model_not_found: "projects.chats.detail.errorModelNotFound",
  context_too_long: "projects.chats.detail.errorContextTooLong",
  provider_unavailable: "projects.chats.detail.errorProviderUnavailable",
  budget_exceeded: "projects.chats.detail.errorBudgetExceeded",
};

type LiveMessage = { content: string; meta: MessageMeta | null };
type EndNote = { kind: "stopped" | "error"; question: string; afterCount: number };

/**
 * One chat: header with the scope, the thread, the composer and the sources.
 * `projectId` is null for a chat against a single repository.
 */
export function ChatView({ projectId, chatId }: { projectId: string | null; chatId: string }) {
  const token = useToken();
  const qc = useQueryClient();
  const t = useT();
  const { confirm: confirmRaw, dialog } = useConfirm();
  const confirm = withReturnFocus(confirmRaw);
  const repoLabel = useRepoNames();
  const repos = useQaRepos();
  const canManage = useCanManageWorkspace();

  const chat = useQuery({
    queryKey: ["chat", chatId],
    queryFn: () => chatsApi.get(token!, chatId),
    enabled: !!token,
    retry: (count, e) => !(e instanceof ApiError && (e.status === 404 || e.status === 403)) && count < 2,
  });
  const project = useQuery({
    queryKey: ["projects", projectId],
    queryFn: () => projectsApi.get(token!, projectId!),
    enabled: !!token && !!projectId,
  });

  const [draft, setDraft] = useState("");
  // Show or hide source code in answers. Persisted per browser; on by default.
  const [storedCode, storeCode] = useStoredString("qa_include_code");
  const includeCode = storedCode == null ? true : storedCode === "1";
  const toggleCode = () => storeCode(includeCode ? "0" : "1");

  const [streamingMsg, setStreamingMsg] = useState<LiveMessage | null>(null);
  const [optimisticUser, setOptimisticUser] = useState<{ id: string; content: string } | null>(null);
  // React keys of the turn in flight, and of the saved rows that took them
  // over: the saved answer reuses its streamed copy's key, so a link focused
  // in the answer while it arrived keeps its focus when the copy is swapped.
  const [liveKeys, setLiveKeys] = useState<{ question: string; answer: string } | null>(null);
  const [savedKeys, setSavedKeys] = useState<Record<string, string>>({});
  // Kept out of the thread: an error is about the attempt, not the
  // conversation, and it must stay visible without scrolling on a phone.
  const [streamError, setStreamError] =
    useState<{ message: string; hint: string; code: string } | null>(null);
  /** Vault (vector store) missing for this workspace. `undefined` = no live
   *  answer yet in this session, so fall back to the persisted history. The
   *  banner is rendered once per chat, not once per message. */
  const [liveVaultUnavailable, setLiveVaultUnavailable] =
    useState<string | null | undefined>(undefined);
  const [endNote, setEndNote] = useState<EndNote | null>(null);
  const [anchorId, setAnchorId] = useState<string | null>(null);
  const [statusText, setStatusText] = useState("");
  const [railMsgId, setRailMsgId] = useState<string | null>(null);
  const [sheetMsgId, setSheetMsgId] = useState<string | null>(null);
  const { remember, onCloseAutoFocus } = useReturnFocus();
  // The rail a desktop "Sources (n)" button fills, for its aria-controls.
  const railDomId = useId();

  const sse = useSSE();
  const sendCount = useRef(0);
  const statusTimer = useRef<number | null>(null);
  const cachedSources = buildSourcesCached;
  const stopped = useRef(false);
  const [lastQuestion, setLastQuestion] = useState("");

  // Tokens arrive far faster than a screen refreshes. They are collected and
  // painted once per frame.
  const buffer = useRef("");
  const frame = useRef<number | null>(null);
  const flush = useCallback(() => {
    if (frame.current != null) cancelAnimationFrame(frame.current);
    frame.current = null;
    const chunk = buffer.current;
    if (!chunk) return;
    buffer.current = "";
    setStreamingMsg((prev) => prev && { ...prev, content: prev.content + chunk });
  }, []);
  useEffect(() => () => {
    if (frame.current != null) cancelAnimationFrame(frame.current);
    if (statusTimer.current != null) window.clearTimeout(statusTimer.current);
  }, []);

  const persistedVaultUnavailable = useMemo(() => {
    const msgs = chat.data?.messages ?? [];
    for (let i = msgs.length - 1; i >= 0; i--) {
      const m = msgs[i];
      if (m.role === "assistant" && m.meta) return m.meta.vault_unavailable || null;
    }
    return null;
  }, [chat.data?.messages]);
  const vaultUnavailable =
    liveVaultUnavailable !== undefined ? liveVaultUnavailable : persistedVaultUnavailable;

  const running = sse.status === "streaming";

  const handleSend = useCallback(async (override?: string) => {
    const content = (override ?? draft).trim();
    if (!content || sse.status === "streaming") return;
    const fromDraft = override === undefined;
    if (fromDraft) setDraft("");
    setLastQuestion(content);
    stopped.current = false;
    setStreamError(null);
    setEndNote(null);
    const n = ++sendCount.current;
    const before = chat.data?.messages.length ?? 0;
    setOptimisticUser({ id: `pending-${n}`, content });
    const turnKeys = { question: `turn-${n}-q`, answer: `turn-${n}-a` };
    setLiveKeys(turnKeys);
    setAnchorId(`pending-${n}`);
    setStreamingMsg({ content: "", meta: null });
    if (statusTimer.current != null) window.clearTimeout(statusTimer.current);
    statusTimer.current = null;
    setRailMsgId(null);
    setStatusText(t("projects.ask.statusAnswering"));
    let failed = false;
    let completed = false;

    await sse.send({
      url: askUrl(chatId),
      token,
      body: { content, stream: true, include_code: includeCode },
      onEvent: (ev, data) => {
        const d = data as Record<string, unknown>;
        if (ev === "meta") {
          // Not an error: retrieval degraded to grep + graph + code. Surfaced
          // as one banner above the composer instead of a toast.
          setLiveVaultUnavailable((d.vault_unavailable as string) || null);
          setStreamingMsg((prev) => prev && {
            ...prev,
            meta: {
              ...prev.meta,
              vault_hits: (d.vault_hits as MessageMeta["vault_hits"]) ?? [],
              files_read_count: (d.files_read_count as number) ?? 0,
              blocked_repos: (d.blocked_repos as string[]) ?? [],
              hidden_files_count: (d.hidden_files_count as number) ?? 0,
              code_included: (d.code_included as boolean) ?? true,
            },
          });
        } else if (ev === "delta") {
          buffer.current += (d.text as string) ?? "";
          if (frame.current == null) frame.current = requestAnimationFrame(flush);
        } else if (ev === "done") {
          completed = true;
          flush();
          setStreamingMsg((prev) => prev && {
            ...prev,
            meta: {
              ...prev.meta,
              tokens_in: (d.tokens_in as number) ?? 0,
              tokens_out: (d.tokens_out as number) ?? 0,
              elapsed_s: (d.elapsed_s as number) ?? null,
              citations_total: (d.citations_total as number) ?? 0,
              citations_invalid: (d.citations_invalid as number) ?? 0,
            },
          });
        } else if (ev === "error") {
          // One short sentence in the banner above the composer, the
          // technical hint behind a disclosure in it. The server used to send
          // the provider's whole response body here. The banner is the one
          // announcement (`role="alert"`): a toast as well read the same
          // sentence out twice.
          failed = true;
          const code = String(d.code ?? "");
          const message = t(CHAT_ERROR_KEYS[code] ?? "projects.chats.detail.errorGeneric");
          const hint = d.detail ? String(d.detail).slice(0, 300) : "";
          setStreamError({ message, hint, code });
        }
      },
    });
    flush();

    // A send that did not finish gives the question back to the box.
    if (fromDraft && !sendFinished(completed, failed) && !stopped.current) {
      setDraft((cur) => draftAfterSend(cur, content, sendFinished(completed, failed)));
    }

    if (failed) setEndNote({ kind: "error", question: content, afterCount: before });
    else if (stopped.current) setEndNote({ kind: "stopped", question: content, afterCount: before });
    setStatusText(
      failed ? "" : stopped.current ? t("projects.ask.statusStopped") : t("projects.ask.statusReady"),
    );
    statusTimer.current = window.setTimeout(() => setStatusText(""), 4000);

    // The server keeps the question and whatever was answered, so the saved
    // thread replaces the live one. Wait for it, so nothing blinks out.
    await qc.invalidateQueries({ queryKey: ["chat", chatId] });
    const saved = qc.getQueryData<{ messages: MessageOut[] }>(["chat", chatId])?.messages ?? [];
    const taken = keysForSaved(saved, before, turnKeys);
    setSavedKeys((cur) => ({ ...cur, ...taken }));
    setStreamingMsg(null);
    setOptimisticUser(null);
    setLiveKeys(null);
  }, [chat.data?.messages.length, chatId, draft, flush, includeCode, qc, sse, t, token]);

  const handleStop = useCallback(() => {
    stopped.current = true;
    sse.cancel();
  }, [sse]);

  // A question typed on a list page is waiting here: send it once.
  const autoStarted = useRef(false);
  useEffect(() => {
    if (autoStarted.current || !chat.data || !token) return;
    autoStarted.current = true;
    let first: string | null = null;
    try {
      first = sessionStorage.getItem(FIRST_QUESTION_KEY(chatId));
      sessionStorage.removeItem(FIRST_QUESTION_KEY(chatId));
    } catch {
      /* storage blocked */
    }
    if (first && chat.data.messages.length === 0) void handleSend(first);
  }, [chat.data, token, chatId, handleSend]);

  const back = projectId
    ? { href: `/projects/${projectId}`, label: project.data?.name ?? t("projects.chats.detail.backToProject") }
    : { href: "/chats", label: t("nav.chats") };

  const backLink = (
    <Link
      href={back.href}
      className="inline-flex min-h-11 max-w-[40vw] items-center gap-1 truncate rounded-sm text-sm text-[var(--color-muted-foreground)] hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] sm:min-h-0 sm:max-w-xs"
    >
      <ChevronLeftIcon aria-hidden className="size-4 shrink-0" />
      <span className="truncate">{back.label}</span>
    </Link>
  );

  if (chat.isError) {
    const missing = chat.error instanceof ApiError && (chat.error.status === 404 || chat.error.status === 403);
    return (
      <div className="mx-auto w-full max-w-3xl space-y-4 p-4 sm:p-8">
        {backLink}
        {missing ? (
          <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
            <EmptyState
              icon={MessagesSquareIcon}
              title={t("projects.ask.chatNotFoundTitle")}
              description={t("projects.ask.chatNotFoundBody")}
              action={
                <Link href="/chats" className={buttonVariants({ variant: "outline" })}>
                  {t("projects.ask.toChats")}
                </Link>
              }
            />
          </div>
        ) : (
          <Callout tone="danger">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span>{t("common.loadError")}: {(chat.error as Error).message}</span>
              <Button size="sm" variant="outline" onClick={() => chat.refetch()}>{t("common.retry")}</Button>
            </div>
          </Callout>
        )}
      </div>
    );
  }
  if (!chat.data) {
    return (
      <div className="mx-auto w-full max-w-[760px] space-y-4 p-4 sm:p-8" role="status" aria-busy="true">
        <span className="sr-only">{t("projects.chats.detail.loading")}</span>
        <Skeleton className="h-5 w-48" />
        <Skeleton className="h-16 w-full" />
        <Skeleton className="h-32 w-full" />
      </div>
    );
  }

  const persisted = chat.data.messages;
  const title = chat.data.name || t("projects.chats.detail.chatFallback", { id: chatId.slice(0, 8) });

  // Repositories this chat searches, and whether each has documentation.
  const scopeSlugs = projectId
    ? (project.data?.repos.map((r) => r.repo_slug) ?? [])
    : chat.data.repo_slug ? [chat.data.repo_slug] : [];
  const docsBySlug = new Map(repos.options.map((r) => [r.slug, r.hasVault]));

  // ── thread ──
  const lastPersisted = persisted[persisted.length - 1];
  // The server keeps the question and whatever was answered before the stop or
  // the error, so the partial answer is the last saved message.
  const partialShown = endNote != null && lastPersisted?.role === "assistant"
    && persisted.length >= endNote.afterCount + 2;

  const sourcesButton = (id: string, sources: SourceEntry[]) =>
    sources.length > 0 ? (
      <div>
        <Button
          type="button"
          variant="outline"
          size="xs"
          className="lg:hidden"
          onClick={(e) => { remember(e.currentTarget); setSheetMsgId(id); }}
        >
          <FileTextIcon aria-hidden />
          {t("projects.ask.sourcesCount", { count: sources.length })}
        </Button>
        <Button
          type="button"
          variant="outline"
          size="xs"
          className="hidden lg:inline-flex"
          aria-pressed={railMsgId === id}
          aria-controls={railDomId}
          onClick={() => setRailMsgId(id)}
        >
          <FileTextIcon aria-hidden />
          {t("projects.ask.sourcesCount", { count: sources.length })}
        </Button>
      </div>
    ) : null;

  const assistantMessage = (
    id: string, content: string, meta: MessageMeta | null,
    opts: { streaming?: boolean; endKind?: "stopped" | "error" } = {},
  ): ThreadMessage => {
    const sources = id === "live" ? buildSources(content, meta) : cachedSources(id, content, meta);
    return {
      id,
      role: "assistant",
      label: t("projects.ask.answerLabel"),
      streaming: opts.streaming,
      copyText: content || undefined,
      meta: (
        <span className="flex flex-wrap items-center gap-x-2 font-mono text-2xs">
          {opts.endKind && (
            <StatusPill
              status={opts.endKind === "error" ? "failed" : "skipped"}
              label={opts.endKind === "error" ? t("projects.ask.stoppedByError") : t("projects.ask.stopped")}
            />
          )}
          {meta?.elapsed_s != null && <span>{meta.elapsed_s}s</span>}
          {meta?.tokens_out != null && meta.tokens_out > 0 && (
            <span>{meta.tokens_in}→{meta.tokens_out} {t("projects.chats.detail.tokensLabel")}</span>
          )}
        </span>
      ),
      header: <AnswerNotes meta={meta} />,
      body: content ? (
        <Markdown text={content} />
      ) : opts.streaming ? (
        <div aria-hidden className="space-y-2">
          <Skeleton className="h-4 w-11/12" />
          <Skeleton className="h-4 w-2/3" />
        </div>
      ) : null,
      footer: (
        <div className="flex flex-wrap items-center gap-2">
          {!opts.streaming && sourcesButton(id, sources)}
          {opts.endKind === "error" && partialShown && (
            <Button type="button" variant="outline" size="xs" onClick={() => void handleSend(endNote!.question)} disabled={running}>
              <RotateCcwIcon aria-hidden />
              {t("common.retry")}
            </Button>
          )}
        </div>
      ),
    };
  };

  const userMessage = (id: string, content: string, pending?: boolean): ThreadMessage => ({
    id,
    role: "user",
    label: t("projects.chats.detail.roleUser"),
    pending,
    body: <p className="whitespace-pre-wrap text-sm leading-relaxed wrap-anywhere">{content}</p>,
  });

  const messages: ThreadMessage[] = persisted.map((m: MessageOut, i) => {
    const isLast = i === persisted.length - 1;
    const msg = m.role === "user"
      ? userMessage(`m-${m.id}`, m.content)
      : assistantMessage(`m-${m.id}`, m.content, m.meta, {
        endKind: isLast && partialShown ? endNote!.kind : undefined,
      });
    return { ...msg, stableKey: savedKeys[String(m.id)] };
  });
  if (optimisticUser) {
    messages.push({
      ...userMessage(optimisticUser.id, optimisticUser.content, true),
      stableKey: liveKeys?.question,
    });
  }
  if (streamingMsg) {
    messages.push({
      ...assistantMessage("live", streamingMsg.content, streamingMsg.meta, { streaming: true }),
      stableKey: liveKeys?.answer,
    });
  }

  // Sources rail: the chosen answer, else the latest one that has sources.
  const sourcesOf = (id: string): SourceEntry[] => {
    if (id === "live" && streamingMsg) return buildSources(streamingMsg.content, streamingMsg.meta);
    const m = persisted.find((x) => `m-${x.id}` === id);
    return m ? cachedSources(id, m.content, m.meta) : [];
  };
  const latestWithSources = [...messages].reverse().find((m) => m.role === "assistant" && sourcesOf(m.id).length > 0);
  const railId = railMsgId && messages.some((m) => m.id === railMsgId) ? railMsgId : latestWithSources?.id ?? null;
  const railSources = railId ? sourcesOf(railId) : [];
  const sheetSources = sheetMsgId ? sourcesOf(sheetMsgId) : [];

  const contentVersion = `${persisted.length}:${streamingMsg?.content.length ?? 0}:${optimisticUser?.id ?? ""}`;

  const needsProvider = streamError?.code === "no_api_key";
  const showError = streamError || (sse.error && sse.status === "error");

  const emptyState = (
    <div className="space-y-4 py-8 text-center">
      <MessagesSquareIcon aria-hidden className="mx-auto size-6 text-[var(--color-muted-foreground)]" />
      <div className="space-y-1">
        <p className="text-base font-semibold">{t("projects.chats.detail.emptyTitle")}</p>
        <p className="text-sm text-[var(--color-muted-foreground)]">{t("projects.chats.detail.emptyHint")}</p>
      </div>
      {scopeSlugs.length > 0 && (
        <div className="mx-auto max-w-md text-left">
          <p className="mb-1.5 text-xs font-semibold text-[var(--color-muted-foreground)]">
            {t("projects.ask.canSee", { count: scopeSlugs.length })}
          </p>
          <ul className="divide-y divide-[var(--color-border)] rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
            {scopeSlugs.map((slug) => {
              const has = docsBySlug.get(slug);
              return (
                <li key={slug} className="flex min-h-11 items-center justify-between gap-3 px-3 py-2 text-sm sm:min-h-10">
                  <span className="min-w-0 truncate font-mono text-xs">{repoLabel(slug)}</span>
                  {has === undefined ? null : has ? (
                    <StatusPill status="success" label={t("projects.ask.docsReady")} />
                  ) : (
                    <span className="flex items-center gap-2">
                      <StatusPill status="partial" label={t("projects.ask.noDocs")} />
                      <Link href="/repositories" className="text-xs font-medium text-[var(--color-primary)] underline underline-offset-2">
                        {t("projects.ask.generateDocs")}
                      </Link>
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );

  return (
    <div className="flex h-[calc(100dvh-2.75rem-env(safe-area-inset-top))] min-h-0 flex-col">
      {/* Header: where this is, what it searches, the code switch, the menu. */}
      <header className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-[var(--color-border)] px-4 py-2 sm:px-6">
        {backLink}
        <h1 className="min-w-0 flex-1 truncate text-base font-semibold">{title}</h1>
        {scopeSlugs.length > 0 && (
          <DropdownMenu modal={false}>
            <DropdownMenuTrigger asChild>
              <Button variant="outline" size="sm" className="hidden sm:inline-flex">
                {t("projects.ask.scopeChip", { count: scopeSlugs.length })}
                <ChevronDownIcon aria-hidden />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-72">
              <DropdownMenuLabel className="text-xs font-normal text-[var(--color-muted-foreground)]">
                {t("projects.ask.canSee", { count: scopeSlugs.length })}
              </DropdownMenuLabel>
              {scopeSlugs.map((slug) => (
                <DropdownMenuItem key={slug} onSelect={(e) => e.preventDefault()} className="justify-between gap-3">
                  <span className="min-w-0 truncate font-mono text-xs">{repoLabel(slug)}</span>
                  {docsBySlug.get(slug) === false && (
                    <span className="shrink-0 text-2xs text-[var(--color-muted-foreground)]">{t("projects.ask.noDocsShort")}</span>
                  )}
                </DropdownMenuItem>
              ))}
              {projectId && (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem asChild>
                    <Link href={`/projects/${projectId}`}>{t("projects.ask.manageRepos")}</Link>
                  </DropdownMenuItem>
                </>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
        <label className="hidden items-center gap-2 text-sm sm:flex" title={t("projects.chats.detail.toggleCodeTitle")}>
          <Switch
            checked={includeCode}
            onCheckedChange={toggleCode}
            aria-label={t("projects.ask.showCode")}
          />
          <span aria-hidden>{t("projects.ask.showCode")}</span>
        </label>
        <DropdownMenu modal={false}>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon-sm" aria-label={t("projects.ask.chatActions")}>
              <MoreHorizontalIcon aria-hidden />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem className="gap-2 sm:hidden" onSelect={toggleCode}>
              {includeCode ? <CheckIcon aria-hidden className="size-4" /> : <EyeOffIcon aria-hidden className="size-4" />}
              {includeCode ? t("projects.chats.detail.codeOn") : t("projects.chats.detail.codeOff")}
            </DropdownMenuItem>
            <DropdownMenuItem
              className="gap-2"
              onSelect={async () => {
                const ok = await confirm({
                  title: t("projects.chats.detail.clearConfirm"),
                  confirmLabel: t("projects.chats.detail.clearButton"),
                  danger: true,
                });
                if (ok) {
                  await chatsApi.clear(token!, chatId);
                  setEndNote(null);
                  qc.invalidateQueries({ queryKey: ["chat", chatId] });
                }
              }}
            >
              <TrashIcon aria-hidden className="size-4" />
              {t("projects.chats.detail.clearButton")}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </header>

      <div className="flex min-h-0 flex-1">
        <ChatThread
          messages={messages}
          anchorId={anchorId}
          contentVersion={contentVersion}
          statusText={statusText}
          busy={running}
          empty={emptyState}
          className="min-w-0"
        >
          <div className="mx-auto w-full max-w-[760px] space-y-2 px-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
            {vaultUnavailable && (
              <Callout tone="warning">
                {t("projects.ask.docsMissing")}{" "}
                <Link href="/repositories" className="font-medium underline">
                  {t("projects.ask.generateDocs")}
                </Link>
              </Callout>
            )}
            {showError && (
              <Callout tone={needsProvider ? "warning" : "danger"}>
                <div role="alert" className="space-y-1.5">
                  <div className="flex items-start gap-2">
                    <p className="min-w-0 flex-1 wrap-anywhere">{streamError?.message ?? sse.error}</p>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-sm"
                      aria-label={t("projects.chats.detail.errorDismiss")}
                      onClick={() => setStreamError(null)}
                    >
                      <XIcon aria-hidden />
                    </Button>
                  </div>
                  {needsProvider && (
                    canManage ? (
                      <Link href="/settings/llm" className="font-medium underline">
                        {t("projects.ask.openProviders")}
                      </Link>
                    ) : (
                      <p>{t("projects.ask.askAdmin")}</p>
                    )
                  )}
                  {!needsProvider && !partialShown && lastQuestion && (
                    <Button type="button" variant="outline" size="xs" disabled={running} onClick={() => void handleSend(lastQuestion)}>
                      <RotateCcwIcon aria-hidden />
                      {t("common.retry")}
                    </Button>
                  )}
                  {streamError?.hint && (
                    <details>
                      <summary className="cursor-pointer">{t("projects.chats.detail.errorDetailsToggle")}</summary>
                      <pre className="mt-1 max-h-24 overflow-y-auto overscroll-contain whitespace-pre-wrap rounded-md bg-[var(--color-card)] p-2 font-mono text-2xs wrap-anywhere">
                        {streamError.hint}
                      </pre>
                    </details>
                  )}
                </div>
              </Callout>
            )}
            <Composer
              value={draft}
              onChange={setDraft}
              onSend={() => void handleSend()}
              onStop={handleStop}
              running={running}
              ariaLabel={t("projects.ask.followUp")}
              placeholder={persisted.length === 0 && !streamingMsg ? t("projects.ask.composerPlaceholder") : t("projects.ask.followUp")}
              autoFocus
            />
          </div>
        </ChatThread>

        <aside
          id={railDomId}
          aria-label={t("projects.ask.sourcesHeading")}
          className="hidden w-80 shrink-0 overflow-y-auto overscroll-contain border-l border-[var(--color-border)] p-4 lg:block"
        >
          <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-[var(--color-muted-foreground)]">
            {t("projects.ask.sourcesHeading")}
          </h2>
          {railSources.length > 0 ? (
            <SourceList sources={railSources} repoLabel={repoLabel} />
          ) : (
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("projects.ask.sourcesEmpty")}</p>
          )}
        </aside>
      </div>

      <Dialog open={sheetMsgId != null} onOpenChange={(o) => { if (!o) setSheetMsgId(null); }}>
        <DialogContent className="max-w-md" onCloseAutoFocus={onCloseAutoFocus}>
          <DialogHeader>
            <DialogTitle>{t("projects.ask.sourcesCount", { count: sheetSources.length })}</DialogTitle>
          </DialogHeader>
          <SourceList sources={sheetSources} repoLabel={repoLabel} />
        </DialogContent>
      </Dialog>
      {dialog}
    </div>
  );
}

/** What the server says about one answer: blocked repositories, hidden files, citation checks. */
function AnswerNotes({ meta }: { meta: MessageMeta | null }) {
  const t = useT();
  if (!meta) return null;
  const invalid = meta.citations_invalid ?? 0;
  const total = meta.citations_total ?? 0;
  return (
    <div className="space-y-1.5">
      {meta.blocked_repos && meta.blocked_repos.length > 0 && (
        <Callout tone="warning">
          <span className="flex items-start gap-2">
            <ShieldAlertIcon aria-hidden className="mt-0.5 size-3.5 shrink-0" />
            <span>
              {t("projects.chats.detail.blockedReposPrefix")}
              <b>{meta.blocked_repos.join(", ")}</b>
              {t("projects.chats.detail.blockedReposSuffix")}
            </span>
          </span>
        </Callout>
      )}
      {invalid > 0 && (
        <Callout tone="warning">
          <span className="flex items-start gap-2">
            <ShieldAlertIcon aria-hidden className="mt-0.5 size-3.5 shrink-0" />
            <span>
              {t("projects.chats.detail.citationsUnverified", { invalid, total })}
              {meta.citations_bad?.length ? (
                <span className="mt-1 block font-mono">
                  {meta.citations_bad.slice(0, 3).map((c, i) => (
                    <span key={i} className="block">{c.path}:{c.line} — {c.status}</span>
                  ))}
                </span>
              ) : null}
            </span>
          </span>
        </Callout>
      )}
      <div className="flex flex-col gap-1 text-xs text-[var(--color-muted-foreground)]">
        {meta.hidden_files_count != null && meta.hidden_files_count > 0 && (
          <span className="flex items-center gap-1.5">
            <EyeOffIcon aria-hidden className="size-3.5 shrink-0" />
            {t("projects.chats.detail.hiddenFiles", { count: meta.hidden_files_count })}
          </span>
        )}
        {total > 0 && invalid === 0 && (
          <span className="flex items-center gap-1.5">
            <CheckIcon aria-hidden className="size-3.5 shrink-0" />
            {t("projects.chats.detail.citationsVerified", { total })}
          </span>
        )}
        {meta.code_included === false && (
          <span className="flex items-center gap-1.5">
            <EyeOffIcon aria-hidden className="size-3.5 shrink-0" />
            {t("projects.chats.detail.codeDisabledNotice")}
          </span>
        )}
      </div>
    </div>
  );
}
