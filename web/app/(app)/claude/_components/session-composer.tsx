// Page-local: no shared component for this yet.
"use client";

/**
 * The box a person types the next turn into. A small stand-in for the Ask
 * package's Composer, which is not in this branch yet; when it lands this
 * file is the one to delete.
 *
 *   ┌ Reply to the agent…                                  ┐
 *   │ [Attach]            Enter to send       [Send]       │
 *   └──────────────────────────────────────────────────────┘
 *
 * Enter sends and Shift+Enter is a newline (a multi-line instruction is
 * common enough that the reverse would be wrong). Attach is a real button
 * with a name. The text and the sending state belong to the page.
 */

import { useEffect, useRef } from "react";
import { SendIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { FileDrop } from "@/components/ui/file-drop";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";

/** What the attach button offers: text a model can read, and 1C files. */
const ACCEPT = ".txt,.log,.md,.csv,.tsv,.json,.yaml,.yml,.diff,.patch,.sql,.xml,.ini,.toml,.conf,.erf,.epf,.bin";

export function SessionComposer({
  value, onChange, onSend, busy, placeholder, sendLabel, attachHint, hint, enterHint, onAttach, className,
}: {
  value: string;
  onChange: (text: string) => void;
  onSend: () => void | Promise<void>;
  /** A turn or a file is on its way. */
  busy: boolean;
  placeholder: string;
  sendLabel: string;
  /** What Attach does ("Attach a text file…"); read out with the button. */
  attachHint: string;
  /** Above the box: why it is there (the conversation is paused). */
  hint?: string;
  /** Beside Send: "Enter to send". */
  enterHint: string;
  onAttach: (file: File) => void | Promise<void>;
  className?: string;
}) {
  // Grows with the text up to six lines, then scrolls.
  const area = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 6 * 24 + 16)}px`;
  }, [value]);

  return (
    <div className={cn("space-y-2", className)}>
      {hint && <p className="text-dense text-[var(--color-muted-foreground)]">{hint}</p>}
      <div className="rounded-xl border border-[var(--color-input)] bg-[var(--color-card)] shadow-[var(--shadow-xs)] focus-within:border-[var(--color-ring)] focus-within:ring-[3px] focus-within:ring-[var(--color-ring)]/25">
        <Textarea
          ref={area}
          value={value}
          rows={1}
          aria-label={placeholder}
          placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              void onSend();
            }
          }}
          // The frame around it carries the border and the focus ring.
          className="block max-h-40 min-h-11 rounded-none border-0 bg-transparent px-3 py-3 shadow-none hover:border-0 focus-visible:border-0 focus-visible:ring-0 sm:min-h-10 sm:py-2.5"
        />
        <div className="flex items-center justify-between gap-2 px-2 pb-2">
          <FileDrop
            variant="button"
            value={null}
            accept={ACCEPT}
            disabled={busy}
            aria-describedby="session-attach-hint"
            onChange={(f) => { if (f) void onAttach(f); }}
          />
          <span id="session-attach-hint" className="sr-only">{attachHint}</span>
          <div className="flex items-center gap-3">
            <span className="hidden text-dense text-[var(--color-muted-foreground)] md:inline">{enterHint}</span>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              loading={busy}
              disabled={busy || !value.trim()}
              onClick={() => void onSend()}
              aria-label={sendLabel}
            >
              <SendIcon aria-hidden /> {sendLabel}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
