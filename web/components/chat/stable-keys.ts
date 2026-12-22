/** The React key the saved copy of a just-sent turn reuses.
 *
 * While a question is being answered the thread shows two client-only
 * messages, the question ("pending-n") and the answer arriving ("live"). When
 * the saved thread comes back they are replaced by the server's rows, which
 * have ids of their own; keyed by those, React tore the streamed answer down
 * and built a new one, and whatever was focused inside it (a link in the
 * answer) went with it. Giving the saved rows the keys the live ones had keeps
 * the same elements on screen.
 *
 * `saved` is the thread as the server returned it, `before` how many messages
 * it had when the question was sent. The first new user row takes the
 * question's key, the first new assistant row the answer's. Pure, for tests. */
export function keysForSaved(
  saved: { id: number | string; role: string }[],
  before: number,
  keys: { question: string; answer: string },
): Record<string, string> {
  const out: Record<string, string> = {};
  const fresh = saved.slice(before);
  const user = fresh.find((m) => m.role === "user");
  const answer = fresh.find((m) => m.role === "assistant");
  if (user) out[String(user.id)] = keys.question;
  if (answer) out[String(answer.id)] = keys.answer;
  return out;
}
