// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.
import { describe, expect, it } from "vitest";

import { clarifyNotes } from "./clarify-answers";

describe("clarifyNotes", () => {
  it("keeps what the agent found and leaves out its question lines", () => {
    const text = "The repo has app.py and no tests.\n\nQ: Should the retry wait?\n- Q: How long?\n2) **Q:** Log it?";
    expect(clarifyNotes(text)).toBe("The repo has app.py and no tests.");
    expect(clarifyNotes("Q: Only a question")).toBe("");
  });
});
