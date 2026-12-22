"use client";

import { useEffect, useId, useLayoutEffect, useRef } from "react";
import { ArrowUpIcon, SquareIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/** Tallest the field grows before it scrolls, in px. */
const MAX_HEIGHT = 200;

/**
 * The box a question is typed in.
 *
 * - Grows with the text up to a limit, then scrolls.
 * - `Enter` sends, `Shift+Enter` breaks the line; neither while an input
 *   method is composing a character.
 * - While `running`, Send becomes Stop (a secondary button: stopping an
 *   answer is not destructive) and `Esc` stops it, from anywhere on the page
 *   unless a dialog or menu is open and wants the key.
 * - The accent fill is on Send only when there is something to send.
 * - `scope` is the slot for the chip or picker that says what is searched;
 *   `toolbar` is for a control beside Send.
 *
 * Accessibility:
 * - The key hint ("Enter to send, Shift+Enter for a new line", or "Esc to
 *   stop") is the field's description, so a screen reader hears it on focus
 *   even on a phone, where the hint is not drawn.
 * - `disabled` and an empty box make the field read-only and Send
 *   `aria-disabled`, not `disabled`: a disabled element drops the focus to
 *   the page, which happened when an answer finished while Stop had focus
 *   (Stop turns back into an empty Send) and while a first question was
 *   being sent. Send and Stop are one button element, so the focus stays on
 *   it as it changes between the two.
 */
export function Composer({
  value,
  onChange,
  onSend,
  onStop,
  running = false,
  placeholder,
  ariaLabel,
  scope,
  toolbar,
  autoFocus = false,
  disabled = false,
  sendLabel,
  className,
  textareaRef,
}: {
  value: string;
  onChange: (v: string) => void;
  onSend: () => void;
  onStop?: () => void;
  running?: boolean;
  placeholder?: string;
  ariaLabel: string;
  scope?: React.ReactNode;
  toolbar?: React.ReactNode;
  autoFocus?: boolean;
  disabled?: boolean;
  sendLabel?: string;
  className?: string;
  textareaRef?: React.RefObject<HTMLTextAreaElement | null>;
}) {
  const t = useT();
  const innerRef = useRef<HTMLTextAreaElement | null>(null);
  const ref = textareaRef ?? innerRef;
  const hasText = value.trim().length > 0;
  const canSend = hasText && !disabled;
  const hintId = useId();

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, MAX_HEIGHT)}px`;
  }, [value, ref]);

  useEffect(() => {
    if (autoFocus) ref.current?.focus();
  }, [autoFocus, ref]);

  useEffect(() => {
    if (!running || !onStop) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      if (document.querySelector('[role="dialog"],[role="menu"],[role="listbox"]')) return;
      onStop();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [running, onStop]);

  return (
    <div
      className={cn(
        "rounded-xl border border-[var(--color-input)] bg-[var(--color-card)] p-2 shadow-[var(--shadow-xs)] transition-[border-color,box-shadow] duration-150",
        "focus-within:border-[var(--color-ring)] focus-within:ring-[3px] focus-within:ring-[var(--color-ring)]/25",
        className,
      )}
    >
      <Textarea
        ref={ref}
        rows={1}
        value={value}
        aria-label={ariaLabel}
        aria-describedby={hintId}
        placeholder={placeholder}
        readOnly={disabled}
        aria-disabled={disabled || undefined}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            if (!running && hasText && !disabled) onSend();
          }
        }}
        className="min-h-11 border-0 bg-transparent px-2 py-2 shadow-none hover:border-0 focus-visible:border-0 focus-visible:ring-0 aria-disabled:cursor-not-allowed aria-disabled:opacity-50 sm:min-h-10"
      />
      <div className="mt-1 flex flex-wrap items-center justify-between gap-2 px-1">
        <div className="flex min-w-0 flex-wrap items-center gap-2">{scope}</div>
        <div className="ml-auto flex items-center gap-2">
          <span id={hintId} className="hidden text-2xs text-[var(--color-subtle-foreground)] sm:inline">
            {running ? t("projects.ask.hintStop") : t("projects.ask.hintSend")}
          </span>
          {toolbar}
          {running ? (
            <Button type="button" variant="outline" size="sm" onClick={onStop}>
              <SquareIcon aria-hidden />
              {t("projects.ask.stop")}
            </Button>
          ) : (
            <Button
              type="button"
              size="sm"
              variant={hasText ? "default" : "secondary"}
              aria-disabled={!canSend || undefined}
              className="aria-disabled:cursor-not-allowed aria-disabled:opacity-50"
              onClick={() => {
                if (canSend) onSend();
              }}
            >
              <ArrowUpIcon aria-hidden />
              {sendLabel ?? t("projects.ask.send")}
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
