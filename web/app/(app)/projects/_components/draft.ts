/**
 * What the composer holds after a send ended. A send that did not finish
 * (the server refused, the connection dropped) gives the typed text back, so
 * it can be sent again; text typed meanwhile is never overwritten.
 */
export function draftAfterSend(current: string, sent: string, finished: boolean): string {
  if (finished) return current;
  return current.trim() === "" ? sent : current;
}

/**
 * The server sends `done` after an `error` too (it saves the question either
 * way), so `done` alone does not mean the answer arrived.
 */
export function sendFinished(sawDone: boolean, sawError: boolean): boolean {
  return sawDone && !sawError;
}
