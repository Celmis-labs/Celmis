/**
 * What a failed token check means, in words a person can act on. The backend
 * answers with a sentence of its own ("GitHub /user returned 401"): English,
 * technical, and already naming the host. It stays available behind "Show
 * details"; the line people read is chosen here from the kind of failure.
 */
export type VerifyErrorKind = "badToken" | "forbidden" | "notFound" | "network" | "other";

export function classifyVerifyError(raw: string | null | undefined): VerifyErrorKind {
  const text = raw ?? "";
  // Forbidden first: "rejected the token (403)" is a missing permission, not a bad token.
  if (/\b403\b|forbidden|cannot access|can't access|no access|insufficient/i.test(text)) return "forbidden";
  if (/\b404\b|not found/i.test(text)) return "notFound";
  if (
    /\b401\b|unauthori[sz]ed|bad credentials|invalid.*(token|email)|token.*invalid|rejected the token|expired|revoked/i
      .test(text)
  ) return "badToken";
  if (/could not connect|request failed|timed? ?out|network|unreachable|econn|enotfound|failed to fetch/i.test(text)) {
    return "network";
  }
  return "other";
}

/** i18n key of the sentence for a kind; it takes {name}, the provider's name. */
export const VERIFY_ERROR_KEY: Record<VerifyErrorKind, string> = {
  badToken: "connections.verifyError.badToken",
  forbidden: "connections.verifyError.forbidden",
  notFound: "connections.verifyError.notFound",
  network: "connections.verifyError.network",
  other: "connections.verifyError.other",
};

const PROVIDER_NAMES: Record<string, string> = {
  github: "GitHub",
  gitlab: "GitLab",
  bitbucket: "Bitbucket",
  jira: "Jira",
};

export function providerDisplayName(provider: string): string {
  return PROVIDER_NAMES[provider] ?? provider;
}
