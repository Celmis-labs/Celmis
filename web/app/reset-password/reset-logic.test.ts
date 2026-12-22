import { describe, expect, it } from "vitest";

import { isDeadResetToken, isRefusedPassword, publicErrorKey } from "./reset-logic";

describe("isDeadResetToken", () => {
  it("is true for the API's refusal of a token", () => {
    expect(isDeadResetToken({ status: 400, message: "Invalid or expired reset token" })).toBe(true);
  });
  it("is false for a weak password, which is also a 400", () => {
    expect(isDeadResetToken({ status: 400, message: "Password is too short" })).toBe(false);
  });
  it("is false for other statuses and for things that are not errors", () => {
    expect(isDeadResetToken({ status: 500, message: "token" })).toBe(false);
    expect(isDeadResetToken(null)).toBe(false);
    expect(isDeadResetToken("token")).toBe(false);
  });
});

describe("publicErrorKey", () => {
  it("names a server fault and an unreachable server", () => {
    expect(publicErrorKey({ status: 503, message: "x" })).toBe("ui.frame.error.server");
    expect(publicErrorKey(new TypeError("Failed to fetch"))).toBe("ui.frame.error.network");
  });
  it("asks to wait on a 429", () => {
    expect(publicErrorKey({ status: 429, message: "x" })).toBe("ui.frame.error.rateLimitedPaused");
  });
  it("never tells a signed-out person to sign in again or that they lack access", () => {
    for (const status of [401, 403, 404]) {
      expect(publicErrorKey({ status, message: "x" })).toBe("ui.frame.error.generic");
    }
  });
});

describe("isRefusedPassword", () => {
  it("is a 400 that is not about the token", () => {
    expect(isRefusedPassword({ status: 400, message: "Password too weak" })).toBe(true);
    expect(isRefusedPassword({ status: 400, message: "Invalid or expired reset token" })).toBe(false);
    expect(isRefusedPassword({ status: 500, message: "x" })).toBe(false);
  });
});
