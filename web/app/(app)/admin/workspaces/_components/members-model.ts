/**
 * Members and teams: the rules the tables apply, without React.
 *
 * Which invitation is "Expired", which members a search and the two filters
 * leave, and how a day is written in the interface language.
 */

/** Is this the person's own personal workspace (slug `u-<user id>`, see
 *  `personal_slug` in src/api/workspace_provision.py)? The server answers
 *  "is there a free seat?" only in a team workspace and refuses it here
 *  (src/api/routers/seats.py), so the page does not ask. */
export function isOwnPersonalWorkspace(slug: string | undefined, myId: string): boolean {
  return !!slug && !!myId && slug === `u-${myId}`;
}

export type InviteLike = {
  revoked: boolean;
  expires_at: string;
  used_count: number;
  max_uses: number;
  email: string | null;
};

export type InviteState = "pending" | "expired" | "used";

/** A link with no end is stored as the year 9999. */
export function neverExpires(iso: string): boolean {
  const end = Date.parse(iso);
  return !Number.isNaN(end) && new Date(end).getUTCFullYear() >= 9000;
}

/** Used up wins over expired: a single-use invitation that was accepted is
 *  done, whatever the clock says. */
export function inviteState(invite: InviteLike, now: Date = new Date()): InviteState {
  if (invite.max_uses > 0 && invite.used_count >= invite.max_uses) return "used";
  const end = Date.parse(invite.expires_at);
  if (!Number.isNaN(end) && end <= now.getTime()) return "expired";
  return "pending";
}

/** Invitations the list shows: the ones nobody has revoked. */
export function openInvites<T extends InviteLike>(invites: readonly T[]): T[] {
  return invites.filter((i) => !i.revoked);
}

/** Invitations still waiting for somebody: what the tab's count says. An
 *  accepted or expired one stays in the list, but nobody is waiting on it. */
export function pendingInvites<T extends InviteLike>(invites: readonly T[], now: Date = new Date()): T[] {
  return openInvites(invites).filter((i) => inviteState(i, now) === "pending");
}

/** Did the API refuse the address itself? FastAPI answers 422 with a list of
 *  `{loc, msg}`, and `loc` ends in "email" when the address is the problem
 *  (a reserved or test domain such as example.test, or no address at all).
 *  The page then says so under the field instead of showing pydantic's text. */
export function rejectedEmail(err: unknown): boolean {
  if (!err || typeof err !== "object") return false;
  const e = err as { status?: unknown; body?: unknown };
  if (e.status !== 422 || !e.body || typeof e.body !== "object") return false;
  const detail = (e.body as { detail?: unknown }).detail;
  return Array.isArray(detail) && detail.some((d) => {
    const loc = d && typeof d === "object" ? (d as { loc?: unknown }).loc : null;
    return Array.isArray(loc) && loc[loc.length - 1] === "email";
  });
}

/** "Send again" needs somebody to send it to. */
export function canSendAgain(invite: InviteLike, now: Date = new Date()): boolean {
  return invite.email !== null && inviteState(invite, now) === "expired";
}

export type MemberLike = { user_id: string; role: string; email?: string; name?: string };
export type MemberFilter = { q: string; role: string; teamId: string };

/** The name when there is one, else the address, else the id. */
export function memberTitle(m: MemberLike): string {
  return m.name || m.email || m.user_id;
}

export function filterMembers<M extends MemberLike>(
  rows: readonly M[],
  filter: MemberFilter,
  teamIdsOf: (userId: string) => readonly string[],
): M[] {
  const q = filter.q.trim().toLowerCase();
  return rows.filter((m) => {
    if (filter.role && m.role !== filter.role) return false;
    if (filter.teamId && !teamIdsOf(m.user_id).includes(filter.teamId)) return false;
    if (!q) return true;
    return `${m.name ?? ""} ${m.email ?? ""}`.toLowerCase().includes(q);
  });
}

/** A day in the interface language ("12 Oct 2026", "12 жовт. 2026 р."). */
export function formatDay(iso: string | null | undefined, locale: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  try {
    return new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(d);
  } catch {
    return d.toISOString().slice(0, 10);
  }
}
