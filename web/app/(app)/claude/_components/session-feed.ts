// Page-local: no shared component for this yet.
/**
 * One frame of a session's event stream, folded into the activity list.
 *
 * The stream contract is unchanged (text, tool_use, tool_result, meta, user,
 * pushed, error); this only decides what each frame becomes on screen. A
 * tool_result now fills in the tool call it answers instead of being dropped
 * when it succeeded, so a call can be opened to its whole input and result.
 *
 * Pure: React may run an updater twice, and the result must be the same.
 */

import type { ActivityEntry, ToolEntry } from "@/components/activity-log-logic";

export type Frame = {
  ev: string;
  data: Record<string, unknown>;
  /** The server's event id; it names the entry, so a replay cannot duplicate one. */
  id?: string | number | null;
  /** When the browser received a live frame; undefined for a replayed one. */
  at?: number;
};

const str = (v: unknown, fallback = ""): string => (v === undefined || v === null ? fallback : String(v));

export function applyFrame(feed: ActivityEntry[], frame: Frame): ActivityEntry[] {
  const { ev, data, at } = frame;
  const id = frame.id !== undefined && frame.id !== null && frame.id !== "" ? `e${frame.id}` : `n${feed.length}`;

  if (ev === "text" && typeof data.text === "string") {
    return [...feed, { id, kind: "agent", text: data.text, at }];
  }
  if (ev === "tool_use") {
    return [...feed, { id, kind: "tool", name: str(data.name, "tool"), input: str(data.input), at }];
  }
  if (ev === "tool_result") {
    // Results arrive in the order the calls were made: the oldest call
    // without one is the one this answers.
    const at0 = feed.findIndex((e) => e.kind === "tool" && e.result === undefined);
    const preview = str(data.preview);
    const failed = Boolean(data.is_error);
    if (at0 >= 0) {
      const next = feed.slice();
      next[at0] = { ...(feed[at0] as ToolEntry), result: preview, failed };
      return next;
    }
    // A failure with no call to pin it to is still worth showing.
    if (failed) return [...feed, { id, kind: "tool", name: "error", input: preview, failed: true, at }];
    return feed;
  }
  if (ev === "meta") {
    const note = data.note ?? data.status;
    return note ? [...feed, { id, kind: "note", text: String(note), at }] : feed;
  }
  if (ev === "user") {
    return [...feed, { id, kind: "user", text: str(data.text), at }];
  }
  if (ev === "pushed") {
    return [...feed, { id, kind: "note", text: `→ ${str(data.branch, "branch pushed")}`, at }];
  }
  if (ev === "error") {
    return [...feed, { id, kind: "error", text: str(data.detail, "error"), at }];
  }
  return feed;
}

/**
 * Did the agent end on a question? The last thing said, skipping tool calls
 * and notes, is the agent's and ends in a question mark. Used only to tell
 * "Waiting for you" from "Paused".
 */
export function endsOnQuestion(feed: readonly ActivityEntry[]): boolean {
  for (let i = feed.length - 1; i >= 0; i--) {
    const e = feed[i];
    if (e.kind === "tool" || e.kind === "note") continue;
    return e.kind === "agent" && /[?？]\s*$/.test(e.text.trimEnd());
  }
  return false;
}

/** The server sends no time with an event and no marker where the stored log
 *  ends and the live tail begins. The stored log is replayed back to back, so
 *  a frame is live when it comes well after the previous one on the same
 *  connection (the agent was thinking). The first frame of a connection is
 *  never stamped: on a slow link it can take longer than any window to
 *  arrive, and it is the start of the replay when there is one. This does not
 *  depend on how long the replay takes, only on the pause before a frame. */
export const LIVE_GAP_MS = 1500;

export function frameTime(previousFrameAt: number | undefined, now: number): number | undefined {
  return previousFrameAt !== undefined && now - previousFrameAt > LIVE_GAP_MS ? now : undefined;
}
