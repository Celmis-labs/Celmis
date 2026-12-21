"use client";

/**
 * The one way to show where a run, a check, a stage or a job is: the state's
 * icon and its word on a soft ground. The caller gives the state; the word is
 * fixed here and translated, so every page says "Waiting for you" the same way.
 *
 * A separate file from status.tsx because it reads the language from context,
 * which makes it a client component; status.tsx stays a plain module that a
 * server component can import its constants from.
 */

import { RUN_STATUS_LABEL_KEY, StatusPill, type RunStatus } from "@/components/ui/status";
import { useT } from "@/lib/i18n";

export function RunStatePill({
  state,
  className,
  title,
}: {
  state: RunStatus;
  className?: string;
  /** More about this particular run ("3 of 5 checks ran"), as a tooltip. */
  title?: string;
}) {
  const t = useT();
  return (
    <StatusPill
      status={state}
      label={t(RUN_STATUS_LABEL_KEY[state])}
      icon
      className={className}
      title={title}
    />
  );
}
