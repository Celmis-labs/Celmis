import type { RunStatus } from "@/components/ui/status";

/** The run's word on the server, folded onto the shared state scale so the
 *  card says "Waiting for you" / "Queued" / "Failed" like every other page. */
export function planState(status: string, bad: boolean): RunStatus | null {
  if (bad) return "failed";
  switch (status) {
    case "reading": return "running";
    case "planned": return "waiting";
    case "started": return "queued";
    case "stopped": return "skipped";
    case "failed": return "failed";
    default: return null;
  }
}

/** A failure that is really "no model is set up": the planner's error text
 *  names the provider, the key or the model. Used only to ADD a link to the
 *  models page under the message; the message itself is always shown. */
export function looksLikeNoProvider(error: string | null | undefined): boolean {
  if (!error) return false;
  return /api[ _-]?key|no (llm |model )?provider|provider.*(not|no) (set|config)|not configured|no model/i
    .test(error);
}
