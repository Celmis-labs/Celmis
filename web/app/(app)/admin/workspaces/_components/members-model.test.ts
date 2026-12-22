import { describe, expect, it } from "vitest";

import {
  canSendAgain, filterMembers, formatDay, inviteState, isOwnPersonalWorkspace, memberTitle, neverExpires, openInvites,
  pendingInvites, rejectedEmail, type InviteLike,
} from "./members-model";

const NOW = new Date("2026-12-21T10:00:00Z");
const invite = (over: Partial<InviteLike> = {}): InviteLike => ({
  revoked: false, expires_at: "2026-12-30T00:00:00Z", used_count: 0, max_uses: 1, email: "a@b.co", ...over,
});

describe("inviteState", () => {
  it("is pending before the end and unused", () => {
    expect(inviteState(invite(), NOW)).toBe("pending");
  });
  it("is expired once the end has passed", () => {
    expect(inviteState(invite({ expires_at: "2026-12-01T00:00:00Z" }), NOW)).toBe("expired");
    expect(inviteState(invite({ expires_at: "2026-12-21T10:00:00Z" }), NOW)).toBe("expired");
  });
  it("is used when every use is spent, even past the end", () => {
    expect(inviteState(invite({ used_count: 1, expires_at: "2020-01-01T00:00:00Z" }), NOW)).toBe("used");
  });
  it("treats a link that never ends as pending", () => {
    const never = invite({ email: null, expires_at: "9999-12-31T00:00:00Z", max_uses: 25 });
    expect(inviteState(never, NOW)).toBe("pending");
    expect(neverExpires(never.expires_at)).toBe(true);
    expect(neverExpires("2026-12-30T00:00:00Z")).toBe(false);
  });
});

describe("openInvites and canSendAgain", () => {
  it("drops revoked invitations", () => {
    const rows = [invite(), invite({ revoked: true })];
    expect(openInvites(rows)).toHaveLength(1);
  });
  it("offers Send again only to an expired invitation with an address", () => {
    const old = { expires_at: "2026-01-01T00:00:00Z" };
    expect(canSendAgain(invite(old), NOW)).toBe(true);
    expect(canSendAgain(invite({ ...old, email: null }), NOW)).toBe(false);
    expect(canSendAgain(invite(), NOW)).toBe(false);
  });
});

describe("filterMembers", () => {
  const rows = [
    { user_id: "1", role: "owner", email: "ann@x.io", name: "Ann Lee" },
    { user_id: "2", role: "member", email: "bob@x.io", name: "" },
    { user_id: "3", role: "member", email: "cy@y.io" },
  ];
  const teams: Record<string, string[]> = { "1": ["t1"], "2": ["t1", "t2"], "3": [] };
  const of = (id: string) => teams[id] ?? [];
  it("returns everyone for an empty filter", () => {
    expect(filterMembers(rows, { q: "", role: "", teamId: "" }, of)).toHaveLength(3);
  });
  it("searches name and address, ignoring case and spaces around", () => {
    expect(filterMembers(rows, { q: "  ANN ", role: "", teamId: "" }, of).map((m) => m.user_id)).toEqual(["1"]);
    expect(filterMembers(rows, { q: "y.io", role: "", teamId: "" }, of).map((m) => m.user_id)).toEqual(["3"]);
  });
  it("combines role and team", () => {
    expect(filterMembers(rows, { q: "", role: "member", teamId: "t1" }, of).map((m) => m.user_id)).toEqual(["2"]);
  });
});

describe("memberTitle and formatDay", () => {
  it("falls back from name to address to id", () => {
    expect(memberTitle({ user_id: "1", role: "x", name: "N", email: "e" })).toBe("N");
    expect(memberTitle({ user_id: "1", role: "x", email: "e" })).toBe("e");
    expect(memberTitle({ user_id: "1", role: "x" })).toBe("1");
  });
  it("writes the day in the given language", () => {
    expect(formatDay("2026-10-12T12:00:00Z", "en")).toContain("2026");
    expect(formatDay("2026-10-12T12:00:00Z", "uk")).not.toBe(formatDay("2026-10-12T12:00:00Z", "en"));
    expect(formatDay(null, "en")).toBe("");
  });
});

describe("pendingInvites", () => {
  it("counts only the invitations somebody can still accept", () => {
    const rows = [
      invite(),
      invite({ used_count: 1 }),
      invite({ expires_at: "2026-12-01T00:00:00Z" }),
      invite({ revoked: true }),
    ];
    expect(pendingInvites(rows, NOW)).toHaveLength(1);
  });
  it("is zero when every invitation was accepted", () => {
    expect(pendingInvites([invite({ used_count: 1 }), invite({ used_count: 1 })], NOW)).toHaveLength(0);
  });
});

describe("rejectedEmail", () => {
  const refusal = (loc: unknown[]) => ({
    status: 422,
    body: { detail: [{ loc, msg: "value is not a valid email address: The part after the @-sign is a special-use or reserved name" }] },
  });
  it("is true when the API refused the address", () => {
    expect(rejectedEmail(refusal(["body", "email"]))).toBe(true);
  });
  it("is false for another field, another status or no body", () => {
    expect(rejectedEmail(refusal(["body", "role"]))).toBe(false);
    expect(rejectedEmail({ status: 400, body: { detail: "Bad role" } })).toBe(false);
    expect(rejectedEmail({ ...refusal(["body", "email"]), status: 500 })).toBe(false);
    expect(rejectedEmail(new Error("Failed to fetch"))).toBe(false);
    expect(rejectedEmail(null)).toBe(false);
  });
});

describe("isOwnPersonalWorkspace", () => {
  it("is the workspace named after the person's own id", () => {
    expect(isOwnPersonalWorkspace("u-abc123", "abc123")).toBe(true);
  });
  it("is not a team workspace, somebody else's, or anything before the session loads", () => {
    expect(isOwnPersonalWorkspace("acme", "abc123")).toBe(false);
    expect(isOwnPersonalWorkspace("u-other", "abc123")).toBe(false);
    expect(isOwnPersonalWorkspace("u-", "")).toBe(false);
    expect(isOwnPersonalWorkspace(undefined, "abc123")).toBe(false);
  });
});
