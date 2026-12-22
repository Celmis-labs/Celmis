"use client";

import * as React from "react";
import { CheckIcon, CopyIcon, TriangleAlertIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { copyText } from "@/components/ui/copy-text";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * A command, a URL, a token or some JSON the person is going to copy. A
 * sunken well in the mono face; the copy button sits inside its top-right
 * corner and turns into a tick with "Copied" for two seconds (said aloud as
 * well). A line longer than the block scrolls inside it, and the block is
 * focusable so the keyboard can scroll it.
 *
 * `shownOnce` adds the line that says this value will not be shown again
 * (a new token); pass a string to word it differently.
 */
export function CodeBlock({
  code, label, shownOnce, className, defaultCopied = false,
}: {
  code: string;
  /** What the block holds ("Install command"): names the block and the button. */
  label?: string;
  shownOnce?: boolean | string;
  className?: string;
  /** Start in the "Copied" state (for a gallery of states). */
  defaultCopied?: boolean;
}) {
  const t = useT();
  const [copied, setCopied] = React.useState(defaultCopied);
  const [failed, setFailed] = React.useState(false);
  const timer = React.useRef<ReturnType<typeof setTimeout> | null>(null);
  React.useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);

  const copy = async () => {
    if (!(await copyText(code))) {
      setFailed(true);
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => setFailed(false), 4000);
      return;
    }
    setFailed(false);
    setCopied(true);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setCopied(false), 2000);
  };

  const button = label
    ? t("ui.forms.code.copyNamed", { label })
    : t("ui.forms.code.copy");

  return (
    <div className={cn("min-w-0 space-y-2", className)}>
      <div className="relative">
        <pre
          tabIndex={0}
          role="group"
          // Focusable (to scroll by keyboard), so it needs a name even when
          // the caller gave no label.
          aria-label={label ?? t("ui.forms.code.block")}
          className="overflow-x-auto whitespace-pre rounded-lg bg-[var(--color-muted)] py-3 pl-3 pr-12 font-mono text-dense leading-relaxed text-[var(--color-foreground)] ring-1 ring-inset ring-[var(--color-border)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
        >
          <code>{code}</code>
        </pre>
        <div className="absolute right-1 top-1 flex items-center gap-1 rounded-md bg-[var(--color-muted)]">
          {/* The words are spoken by the live region below, once. */}
          {failed && !copied && (
            <span aria-hidden className="pl-1 text-xs font-medium text-[var(--color-destructive)]">
              {t("ui.forms.code.failed")}
            </span>
          )}
          {copied && (
            <span aria-hidden className="pl-1 text-xs font-medium text-[var(--color-success)]">
              {t("ui.forms.code.copied")}
            </span>
          )}
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label={button}
            title={button}
            onClick={copy}
          >
            {copied ? <CheckIcon aria-hidden className="text-[var(--color-success)]" /> : <CopyIcon aria-hidden />}
          </Button>
        </div>
        {/* A live region that is always on the page, so its change is spoken. */}
        <span role="status" aria-live="polite" className="sr-only">
          {copied ? t("ui.forms.code.copied") : failed ? t("ui.forms.code.failed") : ""}
        </span>
      </div>
      {shownOnce && (
        <p className="flex items-start gap-1.5 text-xs text-[var(--color-warning)]">
          <TriangleAlertIcon aria-hidden className="mt-0.5 size-3.5 shrink-0" />
          <span>{typeof shownOnce === "string" ? shownOnce : t("ui.forms.code.shownOnce")}</span>
        </p>
      )}
    </div>
  );
}
