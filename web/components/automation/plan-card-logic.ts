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

/** What stands in for the run's error text when the reading failed for want
 *  of a model key. The server marks that case with `result.error_code ===
 *  "no_api_key"` (src/sync/handlers.py, `_failure_code`); its English sentence
 *  is then not shown, and the page says it in the person's language with a
 *  link to Models and providers. `null` keeps the text as it came. */
export function providerProblem(run: {
  error: string | null | undefined;
  result?: { error_code?: string } | null;
}): "noKey" | "noProvider" | null {
  if (run.result?.error_code === "no_api_key") return "noKey";
  return looksLikeNoProvider(run.error) ? "noProvider" : null;
}

/** The state of one step of a run that was pressed. The server reports the
 *  steps it has finished in `result.steps`; a finished step that carries an
 *  `error` failed, a finished one without it was handed to the queue, and one
 *  not reported yet is still waiting its turn. */
export function stepState(
  runStatus: string,
  index: number,
  done: { action: string; result: Record<string, unknown> }[] | undefined,
): RunStatus | null {
  if (runStatus !== "started") return null;
  const d = done?.[index];
  if (!d) return done && done.length > 0 ? "running" : "queued";
  const err = d.result?.error;
  return typeof err === "string" && err !== "" ? "failed" : "queued";
}
