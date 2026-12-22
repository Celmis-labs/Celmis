import { describe, expect, it } from "vitest";

import { keysForSaved } from "./stable-keys";

const keys = { question: "turn-1-q", answer: "turn-1-a" };

describe("keysForSaved", () => {
  it("gives the new question and answer the keys of their live copies", () => {
    const saved = [
      { id: 1, role: "user" }, { id: 2, role: "assistant" },
      { id: 3, role: "user" }, { id: 4, role: "assistant" },
    ];
    expect(keysForSaved(saved, 2, keys)).toEqual({ "3": "turn-1-q", "4": "turn-1-a" });
  });
  it("maps only the question when nothing of the answer was saved", () => {
    expect(keysForSaved([{ id: 7, role: "user" }], 0, keys)).toEqual({ "7": "turn-1-q" });
  });
  it("maps nothing when the thread did not grow", () => {
    expect(keysForSaved([{ id: 1, role: "user" }], 1, keys)).toEqual({});
  });
});
