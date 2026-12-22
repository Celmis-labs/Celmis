import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

import { firstInvalidResetField, isDeadResetToken, isInvalidField, isRefusedPassword, publicErrorKey } from "./reset-logic";

describe("isDeadResetToken", () => {
  it("is true for the API's refusal of a token", () => {
    expect(isDeadResetToken({ status: 400, message: "Invalid or expired reset token" })).toBe(true);
  });
  it("is false for a weak password, which is also a 400", () => {
    expect(isDeadResetToken({ status: 400, message: "Password is too short" })).toBe(false);
  });
  it("is true for a token too short to be one, which the API refuses with a 422", () => {
    const tooShort = {
      status: 422,
      message: "token: String should have at least 16 characters",
      body: { detail: [{ type: "string_too_short", loc: ["body", "token"], msg: "String should have at least 16 characters" }] },
    };
    expect(isDeadResetToken(tooShort)).toBe(true);
    expect(isDeadResetToken({ status: 422, message: "token: String should have at least 16 characters" })).toBe(true);
    expect(isRefusedPassword(tooShort)).toBe(false);
  });
  it("is false for a 422 that is about another field", () => {
    expect(isDeadResetToken({
      status: 422, message: "password: x", body: { detail: [{ loc: ["body", "password"], msg: "x" }] },
    })).toBe(false);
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

describe("isInvalidField", () => {
  // POST /api/auth/forgot-password with an address the browser accepts and
  // EmailStr does not ("someone@company", "x@example.invalid").
  const badEmail = {
    status: 422,
    message: "email: value is not a valid email address: The part after the @-sign is not valid.",
    body: { detail: [{ type: "value_error", loc: ["body", "email"], msg: "value is not a valid email address" }] },
  };
  it("names the field the API's validation refused", () => {
    expect(isInvalidField(badEmail, "email")).toBe(true);
    expect(isInvalidField(badEmail, "token")).toBe(false);
  });
  it("reads the message when there is no body", () => {
    expect(isInvalidField({ status: 422, message: "email: not valid" }, "email")).toBe(true);
    expect(isInvalidField({ status: 422, message: "an email: is" }, "email")).toBe(false);
  });
  it("is false for anything that is not a 422", () => {
    expect(isInvalidField({ ...badEmail, status: 400 }, "email")).toBe(false);
    expect(isInvalidField(null, "email")).toBe(false);
    expect(isInvalidField(new TypeError("Failed to fetch"), "email")).toBe(false);
  });
});

describe("the forgot-password page", () => {
  const page = fs.readFileSync(path.resolve(__dirname, "..", "forgot-password", "page.tsx"), "utf8");
  it("says an address the server refuses under the email field, in words", () => {
    expect(page).toMatch(/if \(isInvalidField\(err, "email"\)\) setEmailError\(t\("auth\.emailInvalid"\)\)/);
  });
});

describe("firstInvalidResetField", () => {
  const ok = { needsToken: true, token: "abc", password: "Str0ng-pass!", passwordWeak: false, confirm: "Str0ng-pass!" };
  it("is null when every field is fine", () => {
    expect(firstInvalidResetField(ok)).toBeNull();
  });
  it("names the first bad field in the order the form shows them", () => {
    expect(firstInvalidResetField({ ...ok, token: " ", passwordWeak: true, confirm: "" })).toBe("token");
    expect(firstInvalidResetField({ ...ok, passwordWeak: true, confirm: "" })).toBe("password");
    expect(firstInvalidResetField({ ...ok, password: "", confirm: "" })).toBe("password");
    expect(firstInvalidResetField({ ...ok, confirm: "other" })).toBe("confirm");
  });
  it("skips the code when it came in the link", () => {
    expect(firstInvalidResetField({ ...ok, needsToken: false, token: "" })).toBeNull();
  });
});
