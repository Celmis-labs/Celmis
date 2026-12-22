import { describe, expect, it } from "vitest";

import { confirmInitialFocus, typedConfirmationMatches } from "@/components/ui/confirm-logic";
import { differsFromInherited, fieldIds, secretMode, showRevealToggle } from "@/components/ui/field-logic";
import {
  acceptExtensions, formatBytes, matchesAccept, validateFile,
} from "@/components/ui/file-drop-logic";
import { fillPercent, meterLevel, percent } from "@/components/ui/progress-logic";
import {
  countChanges, interceptedDestination, isApplePlatform, isSaveShortcut, obscuredScrollDelta, pluralKeys,
  saveBarScrollPadding, shortcutLabel, shortcutSaves, type KeyLike,
} from "@/components/ui/save-bar-logic";
import { canReopen, neighbours, stepStatuses } from "@/components/ui/stepper-logic";
import {
  addTags, removeLast, removeTag, splitTags, tagKeyAction,
} from "@/components/ui/tag-input-logic";

const key = (k: string, mods: Partial<KeyLike> = {}): KeyLike => ({
  key: k, metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, ...mods,
});

describe("countChanges", () => {
  it("counts the fields that differ", () => {
    expect(countChanges({ a: 1, b: "x", c: true }, { a: 2, b: "x", c: false })).toBe(2);
  });
  it("is zero when nothing differs, including objects with equal content", () => {
    expect(countChanges({ a: [1, 2], b: { x: 1 } }, { a: [1, 2], b: { x: 1 } })).toBe(0);
  });
  it("counts a field present on one side only", () => {
    expect(countChanges({ a: 1 }, { a: 1, b: 2 })).toBe(1);
    expect(countChanges({ a: 1, b: 2 }, { a: 1 })).toBe(1);
  });
  it("treats an array and an object with the same keys as different", () => {
    expect(countChanges({ a: [] }, { a: {} })).toBe(1);
  });
});

describe("save shortcut", () => {
  it("is Cmd+S or Ctrl+S, either letter case", () => {
    expect(isSaveShortcut(key("s", { metaKey: true }))).toBe(true);
    expect(isSaveShortcut(key("S", { ctrlKey: true }))).toBe(true);
  });
  it("is not a bare S, or S with Alt or Shift", () => {
    expect(isSaveShortcut(key("s"))).toBe(false);
    expect(isSaveShortcut(key("s", { ctrlKey: true, shiftKey: true }))).toBe(false);
    expect(isSaveShortcut(key("s", { metaKey: true, altKey: true }))).toBe(false);
    expect(isSaveShortcut(key("a", { metaKey: true }))).toBe(false);
  });
  it("saves only with something to save and no save running", () => {
    const e = key("s", { ctrlKey: true });
    expect(shortcutSaves(e, { dirty: 2, saving: false })).toBe(true);
    expect(shortcutSaves(e, { dirty: 0, saving: false })).toBe(false);
    expect(shortcutSaves(e, { dirty: 2, saving: true })).toBe(false);
  });
  it("labels the hint by platform", () => {
    expect(shortcutLabel("mac")).toBe("⌘S");
    expect(shortcutLabel("other")).toBe("Ctrl+S");
    expect(isApplePlatform("MacIntel")).toBe(true);
    expect(isApplePlatform("Linux x86_64")).toBe(false);
    expect(isApplePlatform(undefined)).toBe(false);
  });
});

describe("pluralKeys", () => {
  it("falls back to other", () => {
    expect(pluralKeys("n", 1, "en")).toEqual(["n.one", "n.other"]);
    expect(pluralKeys("n", 5, "en")).toEqual(["n.other"]);
  });
  it("knows the Ukrainian few and many", () => {
    expect(pluralKeys("n", 2, "uk")[0]).toBe("n.few");
    expect(pluralKeys("n", 5, "uk")[0]).toBe("n.many");
    expect(pluralKeys("n", 21, "uk")[0]).toBe("n.one");
  });
  it("survives a locale tag it does not know", () => {
    expect(pluralKeys("n", 3, "not a locale!")).toEqual(["n.other"]);
  });
});

describe("interceptedDestination", () => {
  const loc = { origin: "https://app.test", href: "https://app.test/settings/models?tab=a" };
  const click = { defaultPrevented: false, button: 0, metaKey: false, ctrlKey: false, shiftKey: false, altKey: false };
  const a = (href: string, extra: Partial<{ target: string; hasDownload: boolean }> = {}) =>
    ({ href, target: "", hasDownload: false, ...extra });

  it("holds back a same-site link and returns its path", () => {
    expect(interceptedDestination(click, a("https://app.test/repositories?x=1#top"), loc)).toBe("/repositories?x=1#top");
    expect(interceptedDestination(click, a("/audit"), loc)).toBe("/audit");
  });
  it("leaves other origins to the browser", () => {
    expect(interceptedDestination(click, a("https://example.com/"), loc)).toBeNull();
  });
  it("leaves new-tab clicks, downloads and non-primary buttons alone", () => {
    expect(interceptedDestination({ ...click, metaKey: true }, a("/x"), loc)).toBeNull();
    expect(interceptedDestination({ ...click, button: 1 }, a("/x"), loc)).toBeNull();
    expect(interceptedDestination(click, a("/x", { target: "_blank" }), loc)).toBeNull();
    expect(interceptedDestination(click, a("/x", { hasDownload: true }), loc)).toBeNull();
    expect(interceptedDestination({ ...click, defaultPrevented: true }, a("/x"), loc)).toBeNull();
  });
  it("is not leaving when the link points at this page", () => {
    expect(interceptedDestination(click, a("/settings/models?tab=a#section"), loc)).toBeNull();
    expect(interceptedDestination(click, a("#section"), loc)).toBeNull();
  });
  it("ignores an unparseable link", () => {
    expect(interceptedDestination(click, a("http://[bad"), loc)).toBeNull();
  });
});

describe("typedConfirmationMatches", () => {
  it("matches the exact name, forgiving surrounding spaces", () => {
    expect(typedConfirmationMatches("acme/api", "acme/api")).toBe(true);
    expect(typedConfirmationMatches("  acme/api ", "acme/api")).toBe(true);
  });
  it("is case-sensitive and rejects partial text", () => {
    expect(typedConfirmationMatches("Acme/api", "acme/api")).toBe(false);
    expect(typedConfirmationMatches("acme", "acme/api")).toBe(false);
    expect(typedConfirmationMatches("", "acme/api")).toBe(false);
  });
  it("needs nothing when no typed confirmation is asked for", () => {
    expect(typedConfirmationMatches("", undefined)).toBe(true);
  });
  it("never matches an empty required text", () => {
    expect(typedConfirmationMatches("", "")).toBe(false);
  });
});

describe("field helpers", () => {
  it("describes a control only by what is shown", () => {
    expect(fieldIds("f", { hint: true, error: true }).describedBy).toBe("f-hint f-error");
    expect(fieldIds("f", { error: true }).describedBy).toBe("f-error");
    expect(fieldIds("f", {}).describedBy).toBeUndefined();
    expect(fieldIds("f", { hint: true, note: true }).describedBy).toBe("f-hint f-note");
  });
  it("differsFromInherited ignores spelling of empty", () => {
    expect(differsFromInherited(undefined, "")).toBe(false);
    expect(differsFromInherited([], null)).toBe(false);
    expect(differsFromInherited(false, undefined)).toBe(true);
    expect(differsFromInherited(false, true)).toBe(true);
    expect(differsFromInherited(["a"], ["a"])).toBe(false);
    expect(differsFromInherited(["a"], ["b"])).toBe(true);
  });
  it("shows the saved line when a secret is saved and not being replaced", () => {
    expect(secretMode(true, false)).toBe("saved");
    expect(secretMode(true, true)).toBe("entering");
    expect(secretMode(false, false)).toBe("entering");
  });
  it("offers the reveal toggle only while typing a new value", () => {
    expect(showRevealToggle("entering", "abc")).toBe(true);
    expect(showRevealToggle("entering", "")).toBe(false);
    expect(showRevealToggle("saved", "abc")).toBe(false);
  });
});

describe("stepStatuses", () => {
  const steps = [
    { id: "a" }, { id: "b" }, { id: "c", optional: true }, { id: "d", lockedReason: "Needs a repository" }, { id: "e" },
  ];
  it("marks earlier steps done and later ones upcoming, optional, locked", () => {
    expect(stepStatuses(steps, "b")).toEqual(["done", "current", "optional", "locked", "upcoming"]);
  });
  it("starts with everything ahead", () => {
    expect(stepStatuses(steps, "a")).toEqual(["current", "upcoming", "optional", "locked", "upcoming"]);
  });
  it("shows an unreachable current as nothing started", () => {
    expect(stepStatuses(steps, "zzz")).toEqual(["upcoming", "upcoming", "optional", "locked", "upcoming"]);
  });
  it("lets a locked step be current once it is entered", () => {
    expect(stepStatuses(steps, "d")[3]).toBe("current");
  });
  it("only a done step can be reopened", () => {
    expect(canReopen("done")).toBe(true);
    expect(canReopen("current")).toBe(false);
    expect(canReopen("locked")).toBe(false);
  });
  it("finds the next and previous, skipping locked steps forward", () => {
    expect(neighbours(steps, "c")).toEqual({ prev: "b", next: "e" });
    expect(neighbours(steps, "a")).toEqual({ prev: null, next: "b" });
    expect(neighbours(steps, "e")).toEqual({ prev: "d", next: null });
    expect(neighbours(steps, "nope")).toEqual({ prev: null, next: null });
  });
});

describe("progress and meter", () => {
  it("computes a clamped, rounded percentage", () => {
    expect(percent(2, 5)).toBe(40);
    expect(percent(7, 5)).toBe(100);
    expect(percent(-1, 5)).toBe(0);
    expect(percent(1, 0)).toBe(0);
    expect(percent(Number.NaN, 5)).toBe(0);
  });
  it("shows a sliver once there is something", () => {
    expect(fillPercent(1, 1000)).toBe(1);
    expect(fillPercent(0, 1000)).toBe(0);
  });
  it("turns to a warning at the threshold and danger at the limit", () => {
    expect(meterLevel(2399, 3000)).toBe("ok");
    expect(meterLevel(2400, 3000)).toBe("warning");
    expect(meterLevel(2999, 3000)).toBe("warning");
    expect(meterLevel(3000, 3000)).toBe("danger");
    expect(meterLevel(3500, 3000)).toBe("danger");
  });
  it("honours its own threshold and an absent limit", () => {
    expect(meterLevel(50, 100, 0.5)).toBe("warning");
    expect(meterLevel(5, 0)).toBe("ok");
  });
});

describe("file validation", () => {
  const zip = { name: "Repo.ZIP", size: 1_500_000, type: "application/zip" };
  it("accepts by extension, type and wildcard, ignoring case", () => {
    expect(matchesAccept(zip, ".zip")).toBe(true);
    expect(matchesAccept(zip, "application/zip")).toBe(true);
    expect(matchesAccept({ ...zip, name: "a.png", type: "image/png" }, "image/*")).toBe(true);
    expect(matchesAccept(zip, ".tar.gz, .zip")).toBe(true);
    expect(matchesAccept(zip, undefined)).toBe(true);
  });
  it("judges a file with no reported type by its extension", () => {
    expect(matchesAccept({ name: "x.zip", size: 3 }, ".zip")).toBe(true);
    expect(matchesAccept({ name: "x.exe", size: 3 }, ".zip")).toBe(false);
  });
  it("lets a file with an empty type through a MIME or wildcard accept", () => {
    expect(matchesAccept({ name: "x.zip", size: 3, type: "" }, "application/zip")).toBe(true);
    expect(matchesAccept({ name: "notes.md", size: 3, type: "" }, "image/*")).toBe(true);
    expect(matchesAccept({ name: "x.zip", size: 3, type: "image/png" }, "application/zip")).toBe(false);
  });
  it("reports the wrong type before the size", () => {
    expect(validateFile({ name: "a.exe", size: 9e9 }, { accept: ".zip", maxSize: 10 })).toEqual({ code: "type", accept: ".zip" });
  });
  it("reports a file that is too big, and an empty one", () => {
    expect(validateFile(zip, { accept: ".zip", maxSize: 1_000_000 })).toEqual({ code: "size", max: 1_000_000, size: 1_500_000 });
    expect(validateFile({ ...zip, size: 0 }, { accept: ".zip" })).toEqual({ code: "empty" });
  });
  it("passes a good file, and the limit itself", () => {
    expect(validateFile(zip, { accept: ".zip", maxSize: 2_000_000 })).toBeNull();
    expect(validateFile(zip, { maxSize: 1_500_000 })).toBeNull();
  });
  it("formats sizes", () => {
    expect(formatBytes(12)).toBe("12 B");
    expect(formatBytes(1500)).toBe("1.5 KB");
    expect(formatBytes(820_000)).toBe("820 KB");
    expect(formatBytes(1_400_000)).toBe("1.4 MB");
    expect(formatBytes(-1)).toBe("0 B");
  });
  it("lists only the extensions of accept", () => {
    expect(acceptExtensions(".zip, application/zip, .tar.gz")).toEqual([".zip", ".tar.gz"]);
    expect(acceptExtensions(undefined)).toEqual([]);
  });
});

describe("tag input", () => {
  it("splits on commas and newlines and drops empties", () => {
    expect(splitTags(" a, b ,,c\nd ")).toEqual(["a", "b", "c", "d"]);
    expect(splitTags("  ")).toEqual([]);
  });
  it("adds new tags and ignores duplicates, also within one paste", () => {
    const r = addTags(["src/**"], "docs/**, src/**, docs/**, lib/**");
    expect(r.tags).toEqual(["src/**", "docs/**", "lib/**"]);
    expect(r.added).toEqual(["docs/**", "lib/**"]);
    expect(r.duplicates).toEqual(["src/**", "docs/**"]);
  });
  it("is case-sensitive unless asked", () => {
    expect(addTags(["Api"], "api").added).toEqual(["api"]);
    expect(addTags(["Api"], "api", { caseInsensitive: true }).duplicates).toEqual(["api"]);
  });
  it("stops at the maximum", () => {
    const r = addTags(["a"], "b, c, d", { max: 2 });
    expect(r.tags).toEqual(["a", "b"]);
    expect(r.overflow).toEqual(["c", "d"]);
  });
  it("removes one tag and the last", () => {
    expect(removeTag(["a", "b", "c"], "b")).toEqual(["a", "c"]);
    expect(removeLast(["a", "b"])).toEqual(["a"]);
    expect(removeLast([])).toEqual([]);
  });
  it("maps keys to actions", () => {
    expect(tagKeyAction("Enter", "x", false)).toBe("add");
    expect(tagKeyAction(",", "x", false)).toBe("add");
    expect(tagKeyAction("Enter", "  ", false)).toBe("none");
    expect(tagKeyAction("Backspace", "", false)).toBe("removeLast");
    expect(tagKeyAction("Backspace", "x", false)).toBe("none");
    expect(tagKeyAction("Enter", "x", true)).toBe("none");
  });
});

describe("confirmInitialFocus", () => {
  it("starts a dangerous confirmation on Cancel, so a stray Enter deletes nothing", () => {
    expect(confirmInitialFocus({ danger: true }, false)).toBe("cancel");
  });
  it("starts a harmless confirmation on its button", () => {
    expect(confirmInitialFocus({}, false)).toBe("confirm");
    expect(confirmInitialFocus(null, false)).toBe("confirm");
  });
  it("starts a typed confirmation in its field, dangerous or not", () => {
    expect(confirmInitialFocus({ danger: true, typedConfirmation: "acme/api" }, false)).toBe("typed");
  });
  it("takes no focus when drawn in place", () => {
    expect(confirmInitialFocus({ danger: true }, true)).toBeNull();
  });
});

describe("the save bar keeps focus out from under it", () => {
  it("reserves the bar, its offset from the edge and some air", () => {
    expect(saveBarScrollPadding(56, 12)).toBe(76);
    expect(saveBarScrollPadding(55.2, 12, 0)).toBe(68);
  });
  it("never reserves a negative or unreadable amount", () => {
    expect(saveBarScrollPadding(Number.NaN, -4, 8)).toBe(8);
  });
  it("scrolls a covered field to just above the bar", () => {
    // Viewport 800px, bar 724-780; a field at 740-776 is under it.
    expect(obscuredScrollDelta({ top: 740, bottom: 776 }, { top: 724, bottom: 780 })).toBe(60);
  });
  it("leaves a field above or below the bar alone", () => {
    expect(obscuredScrollDelta({ top: 600, bottom: 640 }, { top: 724, bottom: 780 })).toBe(0);
    expect(obscuredScrollDelta({ top: 790, bottom: 830 }, { top: 724, bottom: 780 })).toBe(0);
  });
  it("does not push a tall field's top off the screen", () => {
    expect(obscuredScrollDelta({ top: 30, bottom: 760 }, { top: 724, bottom: 780 })).toBe(30);
  });
});
