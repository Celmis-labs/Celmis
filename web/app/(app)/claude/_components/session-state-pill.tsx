// Page-local: no shared component for this yet.
"use client";

import { StatusPill } from "@/components/ui/status";
import { useT } from "@/lib/i18n";
import type { AgentSession } from "@/lib/api";
import { sessionPill } from "./session-state";

/** The state of a session in the product's state words: Running, Waiting for
 *  you, Paused, Passed, Failed, Stopped. Always a word and an icon, never
 *  colour alone, and running is blue, not the action colour. */
export function SessionStatePill({
  status, askedAQuestion = false, className,
}: {
  status: AgentSession["status"];
  askedAQuestion?: boolean;
  className?: string;
}) {
  const t = useT();
  const pill = sessionPill(status, askedAQuestion);
  return <StatusPill status={pill.status} label={t(pill.labelKey)} icon className={className} />;
}
