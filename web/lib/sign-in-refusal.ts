/**
 * A password sign-in the API refused for a reason other than a wrong password.
 *
 * `POST /api/auth/login` (src/api/routers/auth.py) answers 429 when sign-in is
 * paused: ten failed attempts lock the typed address for at least an hour
 * (CELMIS_LOGIN_LOCKOUT_SECONDS can only lengthen it), the right password
 * included (src/security/login_lockout.py), and the per-address rate limit
 * (src/api/middleware.py) answers the same status for less. The pause has no
 * one length, so the sentence names none. Neither is fixed by
 * typing the password again, so the form says so instead of "invalid email or
 * password". As with the seat limit, auth.ts passes a short code and the page
 * says it in the viewer's language.
 *
 * A deactivated account cannot be told apart here: the API answers it exactly
 * like a wrong password (401 "Invalid credentials"), on purpose, so that the
 * form does not tell a stranger which addresses have an account.
 */

export const TOO_MANY_ATTEMPTS = "too_many_attempts";

/** The code for a refused password sign-in's status, or null for any other. */
export function tooManyAttemptsCodeOf(status: number): typeof TOO_MANY_ATTEMPTS | null {
  return status === 429 ? TOO_MANY_ATTEMPTS : null;
}
