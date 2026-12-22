"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { CircleAlertIcon } from "lucide-react";

import { Button, buttonVariants } from "@/components/ui/button";
import {
  MAX_AUTO_RETRIES,
  autoRetrySeconds,
  showsRetryButton,
  classifyError,
  rateLimitedSentenceKey,
  retryDelay,
  retryRestart,
  retryStep,
  retryWaiting,
  sentenceKey,
  signInHrefFor,
  type RetryState,
} from "@/components/ui/error-sentence";
import { LockedState } from "@/components/ui/locked-state";
import { NotFoundState } from "@/components/ui/not-found-state";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

type LockedProps = React.ComponentProps<typeof LockedState>;
type NotFoundProps = React.ComponentProps<typeof NotFoundState>;

/**
 * A failed load, said to a person.
 *
 * One human sentence, a Retry button, and "Show details" for the technical
 * message (in the mono face, so a developer can copy it). The sentence follows
 * the failure: see `classifyError`.
 *
 *   401  "Sign in again", with a link to the sign-in page
 *   403  renders LockedState (`locked` overrides its props)
 *   404  renders NotFoundState (`notFound` overrides its props)
 *   429  "Too many requests, trying again in N seconds": counts down and calls
 *        `onRetry` by itself, using the server's Retry-After when the error
 *        carries one, else a fixed 10 seconds. After five tries it stops and
 *        leaves the button.
 *   no answer  "Cannot reach the server"
 *
 * Put it where the content would have been, under the page header.
 */
export function ErrorState({
  error,
  onRetry,
  retrying = false,
  autoRetry = true,
  signInHref,
  locked,
  notFound,
  retryInSeconds,
  freezeCountdown = false,
  defaultDetailsOpen = false,
  className,
}: {
  error: unknown;
  /** Called by the Retry button and by the 429 countdown. Without it there is no button. */
  onRetry?: () => void;
  /** A retry is in flight: the button is busy. */
  retrying?: boolean;
  /** Retry a 429 by itself. Default on. */
  autoRetry?: boolean;
  /** Where "Sign in" leads. Default: the sign-in page, asked to return to
   *  the current path afterwards. */
  signInHref?: string;
  locked?: Partial<LockedProps>;
  notFound?: Partial<NotFoundProps>;
  /** Start the 429 countdown at this many seconds, whatever the error says.
   *  For the gallery and tests. */
  retryInSeconds?: number;
  /** Stop the countdown where it is (no timers, no automatic retry). For the
   *  gallery and tests, which must look the same every time. */
  freezeCountdown?: boolean;
  /** Show the technical message from the start. */
  defaultDetailsOpen?: boolean;
  className?: string;
}) {
  const t = useT();
  const info = classifyError(error);

  const planned = retryInSeconds ?? autoRetrySeconds(info);
  const counting = info.kind === "rateLimited" && autoRetry && !!onRetry && planned !== null;
  const [retry, setRetry] = useState<RetryState>({ remaining: planned ?? 0, fired: false, tries: 0 });
  const [open, setOpen] = useState(defaultDetailsOpen);
  const pathname = usePathname();
  const detailsId = useId();

  // A new error restarts the countdown (adjusting state while rendering is the
  // pattern React documents for "state that follows a prop").
  const [seen, setSeen] = useState<unknown>(error);
  if (seen !== error) {
    setSeen(error);
    setRetry((r) => retryRestart(r, planned));
  }

  const onRetryRef = useRef(onRetry);
  useEffect(() => {
    onRetryRef.current = onRetry;
  }, [onRetry]);

  const waiting = retryWaiting(retry, { counting, frozen: freezeCountdown, retrying });
  useEffect(() => {
    if (!waiting) return;
    const id = window.setTimeout(() => {
      const next = retryStep(retry);
      setRetry(next.state);
      if (next.fire) onRetryRef.current?.();
    }, retryDelay(retry));
    return () => window.clearTimeout(id);
  }, [waiting, retry]);

  if (info.kind === "forbidden") {
    return <LockedState className={className} {...locked} />;
  }
  if (info.kind === "notFound") {
    return <NotFoundState className={className} {...notFound} />;
  }

  const gaveUp = retry.tries >= MAX_AUTO_RETRIES;
  let sentence: string;
  if (info.kind === "rateLimited" && counting && !gaveUp) {
    sentence = t(rateLimitedSentenceKey(retry.remaining, retrying), { seconds: retry.remaining });
  } else {
    sentence = t(sentenceKey(info.kind));
  }

  return (
    <section
      role="alert"
      data-state="error"
      data-kind={info.kind}
      className={cn("mx-auto flex w-full max-w-[420px] flex-col items-center gap-3 px-4 py-12 text-center", className)}
    >
      <span className="grid size-11 place-items-center rounded-xl border border-[var(--color-destructive)]/35 bg-[var(--color-destructive-soft)] text-[var(--color-destructive)]">
        <CircleAlertIcon aria-hidden className="size-5" />
      </span>
      {/* The countdown changes every second; a screen reader hears the first
          value (the alert), not each tick. */}
      <p aria-live={counting && !gaveUp ? "off" : undefined} className="text-sm leading-relaxed text-[var(--color-foreground)]">
        {sentence}
      </p>
      <div className="flex flex-wrap justify-center gap-2">
        {info.kind === "unauthorized" && (
          <Link href={signInHref ?? signInHrefFor(pathname)} className={buttonVariants({ variant: "default" })}>
            {t("ui.frame.error.signIn")}
          </Link>
        )}
        {onRetry && showsRetryButton(info.kind) && (
          <Button variant="outline" loading={retrying} onClick={() => onRetry()}>
            {t("ui.frame.error.retry")}
          </Button>
        )}
      </div>
      {info.detail && (
        <div className="w-full">
          <Button
            type="button"
            variant="ghost"
            size="xs"
            aria-expanded={open}
            aria-controls={detailsId}
            onClick={() => setOpen((v) => !v)}
          >
            {open ? t("ui.frame.error.hideDetails") : t("ui.frame.error.showDetails")}
          </Button>
          {open && (
            <pre
              id={detailsId}
              // It scrolls (max-h-40), so the keyboard must be able to reach
              // it; focusable, it needs a name.
              tabIndex={0}
              aria-label={t("ui.frame.error.details")}
              className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-md border border-[var(--color-border)] bg-[var(--color-muted)] p-3 text-left font-mono text-xs text-[var(--color-muted-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
            >
              {info.detail}
            </pre>
          )}
        </div>
      )}
    </section>
  );
}
