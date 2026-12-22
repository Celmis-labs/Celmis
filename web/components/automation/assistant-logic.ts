/** Pure rules of the assistant's full view, kept out of the component so they
 *  can be tested without a DOM. */

type TurnLike = { id: string; status: string };

/** The key of the one-line status under the thread, or "" for none.
 *  - a sentence is being read: "Reading your request…"
 *  - a plan is waiting for a press (and was not cancelled): "Plan ready…"
 *  The line changes twice per answer, not per token: it sits in a live region. */
export function assistantStatus(
  last: TurnLike | undefined,
  dismissed: boolean,
  /** The plan can actually be run: not blocked and has steps. */
  runnable = true,
): string {
  if (!last) return "";
  if (last.status === "reading") return "automation.assistant.thinking";
  if (last.status === "planned" && !dismissed && runnable) return "automation.assistant.planReady";
  return "";
}

/** Which message to put at the top of the view: the sentence just sent, once
 *  its turn has arrived. Null for a thread that was merely opened, which opens
 *  at its end instead. */
export function anchorAfterAsk(
  asked: { sid: string | null; count: number } | null,
  sessionId: string | null,
  thread: TurnLike[],
): string | null {
  if (!asked || asked.sid !== sessionId || thread.length <= asked.count) return null;
  return `${thread[thread.length - 1].id}-q`;
}
