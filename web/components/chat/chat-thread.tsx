"use client";

import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { ArrowDownIcon, CheckIcon, CopyIcon, Loader2Icon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export interface ThreadMessage {
  id: string;
  /** The React key, when it is not `id`: a streamed message and the saved
   *  copy that replaces it share one, so the same element stays on screen and
   *  focus inside it is kept (see `keysForSaved`). */
  stableKey?: string;
  role: "user" | "assistant";
  /** "You", "Answer": what the person and the screen reader hear. */
  label: string;
  body: React.ReactNode;
  /** Above the body: warnings about the answer. */
  header?: React.ReactNode;
  /** Under the body and the actions: sources, a retry. */
  footer?: React.ReactNode;
  /** What the Copy button puts on the clipboard; no button without it. */
  copyText?: string;
  /** Still arriving: no actions yet. */
  streaming?: boolean;
  /** Not saved yet. */
  pending?: boolean;
  /** Small meta after the label ("12 s"). */
  meta?: React.ReactNode;
}

/** How close to the end counts as "at the end", in px. */
const NEAR_END = 80;

/**
 * The conversation: messages, the scrolling rules and the status line.
 *
 * Scrolling follows the reader, not the stream:
 *  - when `anchorId` changes (a question was just sent) that message is put at
 *    the top of the view, so the answer starts in view and nothing moves while
 *    it arrives;
 *  - the view follows new content only while the reader is within 80px of the
 *    end, and stops following the moment they scroll up;
 *  - a "Jump to latest" button shows while the end is out of sight.
 *
 * The streaming text is not in a live region. A separate `role="status"` line
 * under the thread carries `statusText` ("Answering", "Answer ready"), which
 * changes twice per answer, not per token. The thread is a plain labelled
 * region, not `role="log"`: a log is a polite live region and would read the
 * answer out token by token. Each message is an `article` named by its label
 * ("You", "Answer"), `aria-busy` while it streams.
 *
 * The "Jump to latest" button floats over the bottom of the thread, so the
 * thread keeps a bottom scroll padding of its height: a message action or a
 * link focused by Tab is scrolled clear of it (WCAG 2.4.11).
 *
 * `contentVersion` is anything that changes when the content grows (the
 * length of the streamed text). `children` is the area under the thread (the
 * composer), which stays put while the thread scrolls.
 */
export function ChatThread({
  messages,
  anchorId = null,
  contentVersion,
  statusText = "",
  busy = false,
  empty,
  children,
  className,
}: {
  messages: ThreadMessage[];
  anchorId?: string | null;
  contentVersion: string | number;
  statusText?: string;
  busy?: boolean;
  empty?: React.ReactNode;
  children?: React.ReactNode;
  className?: string;
}) {
  const t = useT();
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const follow = useRef(true);
  const ignoreScrollUntil = useRef(0);
  const [showJump, setShowJump] = useState(false);

  const atEnd = (el: HTMLElement) => el.scrollHeight - el.scrollTop - el.clientHeight < NEAR_END;

  const moveTo = useCallback((top: number) => {
    const el = scrollRef.current;
    if (!el) return;
    ignoreScrollUntil.current = performance.now() + 150;
    el.scrollTop = top;
  }, []);

  const toEnd = useCallback(() => {
    const el = scrollRef.current;
    if (el) moveTo(el.scrollHeight);
  }, [moveTo]);

  const onScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    const end = atEnd(el);
    if (performance.now() > ignoreScrollUntil.current) follow.current = end;
    setShowJump(!end);
  };

  // A question was just sent: its top goes to the top of the view and the view
  // stops following until the reader scrolls to the end themselves.
  const lastAnchor = useRef<string | null>(null);
  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (!el || !anchorId || anchorId === lastAnchor.current) return;
    const node = el.querySelector<HTMLElement>(`[data-msg-id="${CSS.escape(anchorId)}"]`);
    if (!node) return;
    lastAnchor.current = anchorId;
    follow.current = false;
    moveTo(el.scrollTop + node.getBoundingClientRect().top - el.getBoundingClientRect().top - 16);
  }, [anchorId, messages, moveTo]);

  // Content grew: keep the end in view only for a reader who is at the end.
  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    if (follow.current) toEnd();
    setShowJump(!atEnd(el));
  }, [contentVersion, messages.length, toEnd]);

  return (
    <div className={cn("flex min-h-0 flex-1 flex-col", className)}>
      <div className="relative min-h-0 flex-1">
        <div
          ref={scrollRef}
          onScroll={onScroll}
          tabIndex={0}
          role="region"
          aria-label={t("projects.ask.thread")}
          className="absolute inset-0 scroll-pt-4 scroll-pb-16 overflow-y-auto overscroll-contain focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--color-ring)]"
        >
          <div className="mx-auto w-full max-w-[760px] space-y-6 px-4 py-6">
            {messages.length === 0 && empty}
            {messages.map((m) => (
              <Message key={m.stableKey ?? m.id} m={m} />
            ))}
          </div>
        </div>
        {showJump && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="absolute bottom-3 left-1/2 -translate-x-1/2 shadow-[var(--shadow-md)]"
            onClick={() => {
              follow.current = true;
              toEnd();
              setShowJump(false);
              // The button goes away under the focus; the thread, now at its
              // end, is where the reader is.
              scrollRef.current?.focus({ preventScroll: true });
            }}
          >
            <ArrowDownIcon aria-hidden />
            {t("projects.ask.jumpToLatest")}
          </Button>
        )}
      </div>

      <div className="mx-auto w-full max-w-[760px] px-4">
        <div role="status" className="flex min-h-6 items-center gap-1.5 py-1 text-xs text-[var(--color-muted-foreground)]">
          {busy && <Loader2Icon aria-hidden className="size-3.5 animate-spin motion-reduce:animate-none" />}
          {statusText}
        </div>
      </div>
      {children}
    </div>
  );
}

function Message({ m }: { m: ThreadMessage }) {
  const t = useT();
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const id = window.setTimeout(() => setCopied(false), 1800);
    return () => window.clearTimeout(id);
  }, [copied]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(m.copyText ?? "");
      setCopied(true);
    } catch {
      /* clipboard refused: nothing to say that the button did not */
    }
  };

  const isUser = m.role === "user";
  const labelId = useId();
  return (
    <article
      data-msg-id={m.id}
      aria-labelledby={labelId}
      aria-busy={m.streaming || undefined}
      className={cn(
        "space-y-2",
        isUser && "border-l-2 border-[var(--color-border-strong)] pl-4",
        // Not yet saved: a dashed edge, not faded text (faded text loses contrast).
        m.pending && "border-dashed",
      )}
    >
      <header className="flex items-center gap-2 text-xs text-[var(--color-muted-foreground)]">
        <span id={labelId} className="font-semibold text-[var(--color-foreground)]">{m.label}</span>
        {m.meta}
      </header>
      {m.header}
      {m.body}
      {m.copyText && !m.streaming && (
        <div className="-ml-2 flex items-center gap-1">
          <Button type="button" variant="ghost" size="xs" onClick={copy}>
            {copied ? <CheckIcon aria-hidden /> : <CopyIcon aria-hidden />}
            {copied ? t("projects.ask.copied") : t("projects.ask.copy")}
          </Button>
          {/* A focused button's new name is not read out; this line is. */}
          <span role="status" className="sr-only">{copied ? t("projects.ask.copied") : ""}</span>
        </div>
      )}
      {m.footer}
    </article>
  );
}
