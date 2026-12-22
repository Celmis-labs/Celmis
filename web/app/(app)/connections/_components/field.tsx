// Page-local until the shared Field (F3) lands; replace then.
import { ChevronRightIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Label } from "@/components/ui/label";

/** Dialogs fill the screen on a phone: no margin to lose a keyboard in. */
export const FULL_SCREEN_ON_PHONE =
  "max-sm:inset-0 max-sm:left-0 max-sm:top-0 max-sm:h-dvh max-sm:max-h-none max-sm:max-w-none max-sm:translate-x-0 max-sm:translate-y-0 max-sm:rounded-none";

/**
 * A label, the control, a hint and the error that belongs to it. The caller
 * puts `id` on the control and passes the same id here; the hint and the
 * error get ids `${id}-hint` and `${id}-error` for aria-describedby.
 */
export function Field({
  id,
  label,
  hint,
  error,
  children,
}: {
  id: string;
  label: string;
  hint?: ReactNode;
  error?: string | null;
  children: ReactNode;
}) {
  return (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      {children}
      {hint && (
        <p id={`${id}-hint`} className="text-xs text-[var(--color-muted-foreground)]">
          {hint}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} role="alert" className="text-xs text-[var(--color-destructive)]">
          {error}
        </p>
      )}
    </div>
  );
}

/** A native disclosure: collapsed until opened, find-in-page still sees it. */
export function Disclosure({
  summary,
  open,
  children,
}: {
  summary: string;
  open?: boolean;
  children: ReactNode;
}) {
  return (
    <details open={open} className="group rounded-lg border border-[var(--color-border)]">
      <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 rounded-lg px-3 text-sm font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] sm:min-h-9 [&::-webkit-details-marker]:hidden">
        {summary}
        <ChevronRightIcon
          aria-hidden
          className="size-4 shrink-0 text-[var(--color-muted-foreground)] transition-transform group-open:rotate-90"
        />
      </summary>
      <div className="space-y-3 border-t border-[var(--color-border)] px-3 py-3">{children}</div>
    </details>
  );
}
