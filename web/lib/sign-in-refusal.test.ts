import { describe, expect, it } from "vitest";

import { TOO_MANY_ATTEMPTS, tooManyAttemptsCodeOf } from "./sign-in-refusal";

describe("tooManyAttemptsCodeOf", () => {
  it("names a paused sign-in (429)", () => {
    expect(tooManyAttemptsCodeOf(429)).toBe(TOO_MANY_ATTEMPTS);
  });

  it("leaves a wrong password, a deactivated account and other errors alone", () => {
    for (const status of [400, 401, 403, 404, 422, 500, 503]) {
      expect(tooManyAttemptsCodeOf(status)).toBeNull();
    }
  });
});
