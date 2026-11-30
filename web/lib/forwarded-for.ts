/**
 * The client address to hand to the API when THIS server calls it.
 *
 * Sign-in, the single-sign-on exchange and session renewal are made by the
 * Next.js server, not by the browser, so the API sees the web container as
 * the caller: every person signing in shared one address, and with it one
 * rate-limit allowance and one "ip" in the audit log. The reverse proxy in
 * front of this app sets `X-Forwarded-For` to the peer it accepted the
 * connection from; passing that header on, unchanged, lets the API (which
 * believes it only from the compose network) key on the real client.
 *
 * Only address-shaped entries are passed on, at most eight, in their original
 * order: the API reads the LAST entry as the proxy's, so nothing may reorder
 * them, and nothing else may ride along in the header.
 */

const MAX_ENTRIES = 8;
const ADDRESS = /^[0-9a-fA-F:.]{2,45}$/;

type HeaderReader = { get(name: string): string | null };

export function forwardedFor(incoming: HeaderReader | null | undefined): string | undefined {
  const raw = incoming?.get("x-forwarded-for");
  if (!raw) return undefined;
  const entries = raw
    .split(",")
    .map((part) => part.trim())
    .filter((part) => ADDRESS.test(part));
  if (entries.length === 0) return undefined;
  return entries.slice(-MAX_ENTRIES).join(", ");
}
