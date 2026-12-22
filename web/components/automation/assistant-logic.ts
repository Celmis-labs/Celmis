/** Pure rules of the assistant's full view, kept out of the component so they
 *  can be tested without a DOM. */

type TurnLike = { id: string; status: string };

/** The key of the one-line status under the thread, or "" for none.
 *  - a sentence is being read: "Reading your request…"
 *  - a plan is waiting for a press (and was not cancelled): "Plan ready…"
 *  - the turn ended: "Answer ready", "Failed", "Stopped" or "Started" (a plan
 *    that was run). A plan that cannot be run ended the turn too, so it says
 *    "Answer ready"; a plan the person cancelled says nothing, they did it.
 *  The line changes once per state, not per token: it sits in a live region,
 *  and the same key on every poll leaves its text, and the reader, alone. */
export function assistantStatus(
  last: TurnLike | undefined,
  dismissed: boolean,
  /** The plan can actually be run: not blocked and has steps. */
  runnable = true,
): string {
  if (!last) return "";
  switch (last.status) {
    case "reading":
      return "automation.assistant.thinking";
    case "planned":
      if (!runnable) return "automation.assistant.statusAnswered";
      return dismissed ? "" : "automation.assistant.planReady";
    case "answered":
      return "automation.assistant.statusAnswered";
    case "failed":
      return "automation.assistant.statusFailed";
    case "stopped":
      return "automation.assistant.statusStopped";
    case "started":
      return "automation.assistant.statusStarted";
    default:
      return "";
  }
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
