"use client";

/**
 * A conversation, not a form.
 *
 * Deliberately narrow on the writing side. Single actions belong on buttons: a
 * form with three fields beats guessing whether a model read "in German"
 * correctly, and generating documentation for one repository is a
 * once-per-repository event.
 *
 * What a form answers badly is a set defined by a CONDITION. "Every service
 * that has no documentation" is one line here and forty checkboxes there.
 *
 * NOTHING THAT COSTS TIME RUNS ON THE FIRST PRESS. Those verbs cost money and
 * hours, and interpretation is a guess. The plan is where a misreading becomes
 * visible: "all of them" meaning forty repositories instead of four is obvious
 * in a list and invisible in a sentence. Questions are the exception — they
 * cost nothing and touch nothing, so they answer immediately.
 *
 * Why a transcript. The page used to show one question, one card, and a list of
 * everything ever asked underneath, which is a form with a receipt printer. A
 * plan is a reply to a sentence, and a reply belongs under the sentence it
 * answers — read back in order, a thread also shows what was already tried
 * before somebody asks for it again.
 *
 * Nothing here lives in this component. The reading runs on the queue and the
 * row is on the server: close the page mid-thought and the answer is waiting
 * when you come back, and the Stop button works because a job is the one thing
 * in this system that can be asked to stop. The session id is the exception —
 * it is the browser's idea of where one sitting ends, so it is generated here
 * and kept in localStorage; without that, a reload would orphan the thread it
 * was halfway through.
 *
 * THE CAPABILITIES MESSAGE IS WRITTEN DOWN, NOT GENERATED. "What can you do"
 * has one answer, it changes only when the catalogue does, and paying a model
 * call to recite six verbs — in whichever of sixteen languages was asked — is
 * money spent on a string that could be a string. So it is locale text,
 * rendered client-side: as the opening turn of an empty thread, and again
 * under any reply that recognised no action at all.
 *
 * AND IT IS RENDERED IN THE LANGUAGE OF THE QUESTION, not of the interface.
 * The model's own note comes back in the language it was asked in, because it
 * is generated; the written-down parts used to come back in whatever the
 * person had picked in the switcher, so a Ukrainian question was answered by a
 * Ukrainian sentence with an English panel bolted underneath it. Those strings
 * exist in sixteen languages so that saying them is free — saying them in the
 * wrong one spends the translation and delivers nothing. Every canned part of
 * a reply is looked up with `useDictFor(run.language)`; the furniture around
 * the conversation — the composer, the buttons, the session list — stays in
 * the interface language, which is what the person actually chose.
 *
 * THE CONVERSATION ITSELF IS SHARED. The thread hook and the reply cards live
 * in components/automation/thread.tsx, because the same conversation is also
 * a panel floating over every other page. This file is what only the full
 * view has: the list of previous chats and deleting one.
 */

import { useMemo, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ChevronDownIcon, ChevronRightIcon, HistoryIcon, PlusIcon } from "lucide-react";

import { api } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { ChatThread, type ThreadMessage } from "@/components/chat/chat-thread";
import { Composer } from "@/components/chat/composer";
import {
  Capabilities, Reply, newSessionId, useAutomationThread, type Run,
} from "@/components/automation/thread";
import { assistantStatus, anchorAfterAsk } from "@/components/automation/assistant-logic";
import { PageHeader, PageShell } from "@/components/page-shell";
import { Button } from "@/components/ui/button";
import { useConfirm } from "@/components/ui/confirm-dialog";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuLabel, DropdownMenuRadioGroup,
  DropdownMenuRadioItem, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

/** The three sentences an empty thread offers, one press into the composer:
 *  a question, a piece of work, and a how-to. */
const STARTERS = [
  "agentWidget.q.repos", "automation.ex1", "agentWidget.q.gitlab",
] as const;

export default function AutomationPage() {
  const t = useT();
  const { locale } = useI18n();
  const qc = useQueryClient();
  // Aliased on purpose: `confirm` on this page is already the mutation that
  // RUNS a plan. A `confirm` that asks and a `confirm` that starts an hour of
  // model time, declared four lines apart, is the one name collision in this
  // file worth spending a rename on.
  const { confirm: askFirst, dialog: confirmDialog } = useConfirm();

  // The thread itself — session, history, polling, ask / stop / run — is the
  // same hook the floating panel uses. What is left here is what only a
  // full page has: the history menu, and deleting a chat.
  const {
    token, sessionId, selectSession, sessions, thread, reading,
    draft, setDraft, send, dismissed, setDismissed,
    propose, stop, confirm,
  } = useAutomationThread();
  const [showCapabilities, setShowCapabilities] = useState(false);
  // How many turns the thread had when the last sentence was sent: the turn
  // after them is the answer to it, and is put at the top of the view.
  const [asked, setAsked] = useState<{ sid: string | null; count: number } | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);

  const startNewChat = () => {
    const sid = newSessionId();
    selectSession(sid);
  };

  const pick = (text: string) => {
    setDraft(text);
    composerRef.current?.focus();
  };

  const sendDraft = () => {
    // The field stays enabled (so focus is kept); only a second send is held.
    if (propose.isPending) return;
    setAsked({ sid: sessionId, count: thread.length });
    send();
  };

  /** Forget a conversation. Not the work it started.
   *
   *  The confirm text carries the whole of that distinction, because "delete
   *  chat" reads as "cancel the documentation build" to anybody who has just
   *  approved one. What goes is the transcript: the sentences, the plans, and
   *  the record of which were pressed. What stays is every job those presses
   *  queued — they are the queue's, they are on the Job queue page, and they
   *  finish whether or not the thread that asked for them still exists.
   */
  const remove = useMutation({
    mutationFn: (sid: string) =>
      api<void>(`/api/automation/sessions/${encodeURIComponent(sid)}`,
                { method: "DELETE", token }),
    onSuccess: (_deleted, sid) => {
      toast.success(t("automation.chatDeleted"));
      qc.invalidateQueries({ queryKey: ["automation-sessions"] });
      // The rows are gone on the server; a cached copy of them is a thread
      // that would render instantly if anything asked for that id again.
      qc.removeQueries({ queryKey: ["automation-history", sid] });
      // The thread on screen is the one that went. A fresh sitting, rather
      // than a composer still posting into rows that no longer exist.
      if (sid === sessionId) startNewChat();
    },
    onError: (e) => toast.error((e as Error).message),
  });

  const askToDelete = async (sid: string) => {
    const ok = await askFirst({
      title: t("automation.deleteChatTitle"),
      description: t("automation.deleteChatBody"),
      confirmLabel: t("automation.deleteChat"),
      danger: true,
    });
    if (ok) remove.mutate(sid);
  };

  const sessionRows = sessions.data ?? [];
  const current = sessionRows.find((s) => s.session_id === sessionId);
  const readingRun: Run | undefined = thread.find((r) => r.status === "reading");

  const messages = useMemo<ThreadMessage[]>(() => thread.flatMap((h) => [
    {
      id: `${h.id}-q`,
      role: "user" as const,
      label: t("automation.assistant.you"),
      // Verbatim. The plan is a reading of the sentence and can be wrong;
      // without the sentence beside it there is no way to see that it was
      // misread.
      body: <p className="whitespace-pre-wrap wrap-anywhere text-sm">{h.message}</p>,
    },
    {
      id: h.id,
      role: "assistant" as const,
      label: t("automation.assistant.name"),
      body: (
        <Reply
          plain
          run={h}
          dismissed={dismissed.includes(h.id)}
          stopping={stop.isPending && stop.variables === h.id}
          starting={confirm.isPending && confirm.variables === h.id}
          onStop={() => stop.mutate(h.id)}
          onConfirm={() => confirm.mutate(h.id)}
          onCancel={() => setDismissed((d) => [...d, h.id])}
          onPick={pick}
        />
      ),
      copyText: h.status === "answered" && h.note ? h.note : undefined,
      streaming: h.status === "reading",
    },
  ]),
  // `pick` only touches state setters and a ref.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  [thread, dismissed, stop.isPending, stop.variables, confirm.isPending, confirm.variables, t]);

  const last = thread[thread.length - 1];
  const statusKey = assistantStatus(last, last ? dismissed.includes(last.id) : false,
    !!last && !last.blocked && last.steps.length > 0);
  const contentVersion = `${thread.length}:${last?.status ?? ""}:${(last?.partial_note ?? last?.partial_text ?? last?.partial ?? "").length}`;

  const empty = (
    <div className="space-y-4 py-6 sm:py-10">
      <p className="max-w-[60ch] text-base leading-relaxed">{t("automation.assistant.introShort")}</p>
      <div className="flex flex-wrap gap-2">
        {STARTERS.map((key) => (
          <Button key={key} type="button" variant="outline" size="sm" onClick={() => pick(t(key))}>
            {t(key)}
          </Button>
        ))}
      </div>
      <div>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          aria-expanded={showCapabilities}
          onClick={() => setShowCapabilities((v) => !v)}
          className="-ml-2"
        >
          <ChevronRightIcon
            aria-hidden
            className={showCapabilities ? "rotate-90 transition-transform" : "transition-transform"}
          />
          {t("automation.assistant.more")}
        </Button>
      </div>
      {showCapabilities && <Capabilities onPick={pick} />}
    </div>
  );

  return (
    <PageShell
      width="wide"
      // A chat is a column that fills the window, not a document that grows
      // one: only the transcript scrolls, and the composer is always on
      // screen — on a phone too.
      className="flex h-[calc(100dvh_-_2.75rem_-_env(safe-area-inset-top))] min-h-0 flex-col gap-4 space-y-0 p-4 sm:p-6"
    >
      <PageHeader
        variant="current"
        title={t("automation.assistant.title")}
        description={t("automation.assistant.subtitle")}
        secondary={[
          <DropdownMenu key="history">
            <DropdownMenuTrigger asChild>
              <Button variant="outline" size="sm">
                <HistoryIcon aria-hidden />
                {t("automation.assistant.history")}
                {sessionRows.length > 0 && (
                  <span className="text-[var(--color-muted-foreground)]">{sessionRows.length}</span>
                )}
                <ChevronDownIcon aria-hidden />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="max-h-[min(24rem,70vh)] w-[min(22rem,calc(100vw-2rem))] overflow-y-auto">
              <DropdownMenuLabel>{t("automation.historyTitle")}</DropdownMenuLabel>
              {sessionRows.length === 0 ? (
                <p className="px-2 py-2 text-xs text-[var(--color-muted-foreground)]">
                  {t("automation.historyEmpty")}
                </p>
              ) : (
                <DropdownMenuRadioGroup value={sessionId ?? ""}>
                  {(sessions.data ?? []).map((s) => (
                    <DropdownMenuRadioItem
                      key={s.session_id}
                      value={s.session_id}
                      onSelect={() => selectSession(s.session_id)}
                    >
                      <span className="min-w-0">
                        {/* The first sentence asked, which is the only title a
                            session can have that nobody had to invent. */}
                        <span className="block truncate text-sm">
                          {s.title || t("automation.sessionUntitled")}
                        </span>
                        <span className="block truncate text-2xs text-[var(--color-muted-foreground)]">
                          {t("automation.sessionRuns", { count: String(s.runs) })}
                          {s.last_at ? ` · ${new Date(s.last_at).toLocaleString(locale)}` : ""}
                        </span>
                      </span>
                    </DropdownMenuRadioItem>
                  ))}
                </DropdownMenuRadioGroup>
              )}
            </DropdownMenuContent>
          </DropdownMenu>,
        ]}
        primary={
          <Button size="sm" onClick={startNewChat}>
            <PlusIcon aria-hidden />
            {t("automation.newChat")}
          </Button>
        }
        overflow={[
          {
            key: "delete",
            label: t("automation.deleteChat"),
            danger: true,
            disabled: !current || remove.isPending,
            onSelect: () => { if (current) void askToDelete(current.session_id); },
          },
        ]}
      />

      <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-lg border border-[var(--color-border)] bg-[var(--color-background)]">
        <ChatThread
          messages={messages}
          anchorId={anchorAfterAsk(asked, sessionId, thread)}
          contentVersion={contentVersion}
          statusText={statusKey ? t(statusKey) : ""}
          busy={reading}
          empty={empty}
        >
          <div className="mx-auto w-full max-w-[760px] px-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
            <Composer
              value={draft}
              onChange={setDraft}
              onSend={sendDraft}
              onStop={() => { if (readingRun) stop.mutate(readingRun.id); }}
              running={reading && !!readingRun}
              ariaLabel={t("automation.assistant.composerLabel")}
              placeholder={t("automation.placeholder")}
              sendLabel={t("automation.send")}
              disabled={!sessionId}
              textareaRef={composerRef}
            />
          </div>
        </ChatThread>
      </div>
      {confirmDialog}
    </PageShell>
  );
}
