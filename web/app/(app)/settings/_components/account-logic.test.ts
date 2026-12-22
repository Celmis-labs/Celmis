import { describe, expect, it } from "vitest";

import { accountMethodKey, formatCost, usageSummaryValues } from "./account-logic";

describe("accountMethodKey", () => {
  it("puts an identity provider before everything else", () => {
    expect(accountMethodKey({ has_password: true, has_google: true, has_oidc: true }))
      .toBe("settings.account.methodSso");
  });
  it("names Google only when there is no password", () => {
    expect(accountMethodKey({ has_password: false, has_google: true })).toBe("settings.account.methodGoogle");
    expect(accountMethodKey({ has_password: true, has_google: true })).toBe("settings.account.methodPassword");
  });
  it("defaults to the password", () => {
    expect(accountMethodKey({ has_password: false, has_google: false })).toBe("settings.account.methodPassword");
  });
});

describe("formatCost", () => {
  it("never shows a real cost as free", () => {
    expect(formatCost(0)).toBe("$0.00");
    expect(formatCost(0.0001)).toBe("$0.0001");
    expect(formatCost(12.3456)).toBe("$12.35");
  });
  it("fills the summary line", () => {
    expect(usageSummaryValues({ calls: 1, cost_usd: 0.0001 }, 30)).toEqual({
      days: 30, calls: 1, cost: "$0.0001",
    });
  });
});
