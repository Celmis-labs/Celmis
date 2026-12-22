import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

import { actionFailure, isRoleRefusal, OWNER_OR_ADMIN_KEY, saveFailure } from "./save-failure";

// A t() that shows which key was asked for and with what.
const t = (key: string, vars?: Record<string, string | number>) =>
  vars ? `${key}(${JSON.stringify(vars)})` : key;

const forbidden = { status: 403, message: "Requires owner/admin on this workspace" };

describe("a refused save", () => {
  it("is said in words above the buttons on a 403, and no field is marked", () => {
    expect(saveFailure(forbidden, t)).toEqual({ field: null, form: OWNER_OR_ADMIN_KEY });
  });

  it("never carries the server's English on a 403", () => {
    const out = saveFailure(forbidden, t);
    expect(JSON.stringify(out)).not.toContain("Requires owner/admin");
    expect(actionFailure(forbidden, t)).toBe(OWNER_OR_ADMIN_KEY);
  });

  it("stays under the field for anything else", () => {
    const out = saveFailure({ status: 422, message: "webhook_url: invalid" }, t);
    expect(out.form).toBeNull();
    expect(out.field).toContain("admin.notifications.createFailed");
    expect(out.field).toContain("webhook_url: invalid");
    expect(actionFailure(new Error("boom"), t)).toBe("boom");
  });

  it("is a role refusal only on a 403", () => {
    expect(isRoleRefusal(forbidden)).toBe(true);
    for (const status of [400, 401, 404, 422, 500]) {
      expect(isRoleRefusal({ status, message: "x" })).toBe(false);
    }
  });
});

// The page itself: whoever may not write sees the channels and no control
// that would answer 403.
const DIR = path.resolve(__dirname, "..");
const page = fs.readFileSync(path.join(DIR, "page.tsx"), "utf8");
const dialog = fs.readFileSync(path.join(DIR, "_components", "channel-dialog.tsx"), "utf8");

describe("the notifications page for a role that may not write", () => {
  it("asks for the role the API asks for", () => {
    expect(page).toContain("useCanManageWorkspace()");
  });

  it("offers New channel, the dialog and the row controls only to who may write", () => {
    expect(page).toMatch(/canWrite && \(channels\.data\?\.length \?\? 0\) > 0/);
    expect(page).toMatch(/action: canWrite \?/);
    expect(page).toMatch(/\{canWrite && \(\s*<ChannelDialog/);
    expect(page).toMatch(/\{canWrite && \(\s*<RowMenu/);
    expect(page).toMatch(/canWrite && \(\s*<Button\s+variant="link"/);
    expect(page).toMatch(/\{canWrite && \(\s*<Button\s+variant="ghost"/);
  });

  it("says why, in words", () => {
    expect(page).toContain("canManage === false");
    expect(page).toContain("OWNER_OR_ADMIN_KEY");
  });

  it("never puts a failed save straight under a field", () => {
    expect(dialog).not.toMatch(/setError\(t\("admin\.notifications\.createFailed"/);
    expect(dialog.match(/saveFailure\(/g)?.length).toBe(2);
  });
});
