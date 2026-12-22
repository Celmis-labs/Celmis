/**
 * What the password-reset pages say when the server refuses, apart from the
 * markup so it can be tested without a browser.
 *
 * The API answers a bad, expired or already used token with 400 "Invalid or
 * expired reset token" (src/api/routers/auth.py). That is its own state with
 * its own action ("Request a new link"), not an error toast. Every other
 * failure is said in the shared sentences of ErrorState, minus the three that
 * make no sense on a page for someone who is not signed in.
 */
import { classifyError, sentenceKey } from "@/components/ui/error-sentence";

/** The refusal of a reset token: not a network or server fault, and
 *  retrying with the same token cannot work. */
export function isDeadResetToken(err: unknown): boolean {
  const e = err as { status?: unknown; message?: unknown } | null;
  if (!e || typeof e !== "object" || e.status !== 400) return false;
  return typeof e.message === "string" && /token/i.test(e.message);
}

/** A 400 that is not about the token: the server refused the new password
 *  (its policy is stricter than the one the page checked). */
export function isRefusedPassword(err: unknown): boolean {
  const e = err as { status?: unknown } | null;
  return !!e && typeof e === "object" && e.status === 400 && !isDeadResetToken(err);
}

/** The message key for a failed forgot- or reset-password request. A 401, 403
 *  or 404 here is a fault of the page, not of the person: the generic
 *  sentence. */
export function publicErrorKey(err: unknown): string {
  const kind = classifyError(err).kind;
  if (kind === "unauthorized" || kind === "forbidden" || kind === "notFound") {
    return sentenceKey("other");
  }
  return sentenceKey(kind);
}

/** The field an invalid submit sends focus to: the first one, in the order
 *  the form shows them, that would show an error. Null when all are fine.
 *  `needsToken` is false when the code came in the link (no code field). */
export function firstInvalidResetField(f: {
  needsToken: boolean;
  token: string;
  password: string;
  passwordWeak: boolean;
  confirm: string;
}): "token" | "password" | "confirm" | null {
  if (f.needsToken && !f.token.trim()) return "token";
  if (!f.password || f.passwordWeak) return "password";
  if (f.confirm !== f.password) return "confirm";
  return null;
}
