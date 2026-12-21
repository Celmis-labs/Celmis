import { describe, expect, it } from "vitest";

import { classifyVerifyError, providerDisplayName } from "./verify-error";

describe("classifyVerifyError", () => {
  it("reads the backend sentences for each known failure", () => {
    expect(classifyVerifyError("GitHub /user returned 401")).toBe("badToken");
    expect(classifyVerifyError("Bitbucket: invalid email or token (401). Check it")).toBe("badToken");
    expect(classifyVerifyError("GitLab rejected the token (401) - it needs read_api")).toBe("badToken");
    expect(classifyVerifyError("GitLab rejected the token (403) - it needs read_api")).toBe("forbidden");
    expect(classifyVerifyError("Bitbucket: token authenticates but cannot access the workspace")).toBe("forbidden");
    expect(classifyVerifyError("Workspace 'x' not found (404). Check the slug")).toBe("notFound");
    expect(classifyVerifyError("GitLab: could not connect")).toBe("network");
    expect(classifyVerifyError("gitlab.com: request failed (ReadTimeout)")).toBe("network");
  });

  it("says 'other' for anything it does not know, and for nothing", () => {
    expect(classifyVerifyError("GitHub /user returned 500")).toBe("other");
    expect(classifyVerifyError(null)).toBe("other");
  });
});

describe("providerDisplayName", () => {
  it("uses the brand spelling", () => {
    expect(providerDisplayName("github")).toBe("GitHub");
    expect(providerDisplayName("gitlab")).toBe("GitLab");
  });
});
