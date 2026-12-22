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

/** Why a reading failed on the model, when the page can say it itself. */
export type ProviderProblem = "noKey" | "keyUnreadable" | "noProvider";

/** What stands in for the run's error text when the reading failed on the
 *  model's key. The server marks those cases with a code in
 *  `result.error_code` (src/sync/handlers.py, `_failure_code`):
 *  `"no_api_key"` when the workspace has no key for its model, and
 *  `"key_unreadable"` when one is saved and cannot be decrypted, for which
 *  "has no key yet" would be the wrong sentence. Its English sentence is then
 *  not shown, and the page says it in the person's language. `"noProvider"`
 *  is the older guess from the wording: the text stays, and a callout is
 *  added. `null` keeps the text as it came. */
export function providerProblem(run: {
  error: string | null | undefined;
  result?: { error_code?: string } | null;
}): ProviderProblem | null {
  const code = run.result?.error_code;
  if (code === "no_api_key") return "noKey";
  if (code === "key_unreadable") return "keyUnreadable";
  return looksLikeNoProvider(run.error) ? "noProvider" : null;
}

/** The problems the page says itself, in place of the server's sentence. */
export function saysItItself(problem: ProviderProblem | null): boolean {
  return problem === "noKey" || problem === "keyUnreadable";
}

/** The callout under such a reading: its sentences, and whether it links to
 *  Models and providers (/settings/llm).
 *
 *  Only a workspace owner or admin, or a platform admin, can save a key
 *  there: the page locks for everyone else. So `canManage` (from
 *  `useCanManageWorkspace`) is told to add the key and given the link; a
 *  member, viewer or editor is told to ask a workspace administrator, and is
 *  not sent to a page where every key control is disabled. While the role is
 *  still loading (`undefined`) the person is treated as one who cannot: asking
 *  an administrator is never wrong advice, and the sentence turns into the
 *  one with the link once the role is known. */
export function providerCallout(
  problem: ProviderProblem,
  canManage: boolean | undefined,
): { messages: string[]; link: boolean } {
  const can = canManage === true;
  switch (problem) {
    case "noKey":
      return { messages: [can ? "automation.assistant.noKey" : "automation.assistant.noKeyAskAdmin"], link: can };
    case "keyUnreadable":
      return {
        messages: [can ? "automation.assistant.keyUnreadable" : "automation.assistant.keyUnreadableAskAdmin"],
        link: can,
      };
    case "noProvider":
      return {
        messages: can
          ? ["automation.assistant.noProvider"]
          : ["automation.assistant.noProvider", "projects.ask.askAdmin"],
        link: can,
      };
  }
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
