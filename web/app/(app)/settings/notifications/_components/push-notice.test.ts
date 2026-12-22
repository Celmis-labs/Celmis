import { describe, expect, it } from "vitest";

import { pushNotice, pushSwitchEnabled } from "./push-notice";

describe("pushNotice", () => {
  it("says the server has no keys first, with the administrator's link", () => {
    expect(pushNotice({ serverOff: true, state: "ready", permission: "default" })).toEqual({
      key: "settings.notifications.serverOff", tone: "warning", adminLink: true,
    });
  });

  it("names what to do for each way a browser can refuse", () => {
    for (const state of ["insecure", "ios-tab", "denied", "unsupported"] as const) {
      expect(pushNotice({ serverOff: false, state, permission: "denied" })).toEqual({
        key: `push.error.${state}`, tone: "warning",
      });
    }
  });

  it("says the browser will ask when permission has not been asked yet", () => {
    expect(pushNotice({ serverOff: false, state: "ready", permission: "default" })?.key)
      .toBe("settings.notifications.permissionAsk");
  });

  it("says allowed for a subscribed device and for a granted permission", () => {
    expect(pushNotice({ serverOff: false, state: "subscribed", permission: "granted" })?.key)
      .toBe("settings.notifications.permissionAllowed");
    expect(pushNotice({ serverOff: false, state: "ready", permission: "granted" })?.key)
      .toBe("settings.notifications.permissionAllowed");
  });

  it("says nothing while the browser's state is unknown", () => {
    expect(pushNotice({ serverOff: false, state: null, permission: null })).toBeNull();
  });
});

describe("pushSwitchEnabled", () => {
  it("is on only when the server answered with keys and the browser can subscribe", () => {
    expect(pushSwitchEnabled({ serverKnown: true, serverOff: false, state: "ready" })).toBe(true);
    expect(pushSwitchEnabled({ serverKnown: true, serverOff: false, state: "subscribed" })).toBe(true);
    expect(pushSwitchEnabled({ serverKnown: false, serverOff: false, state: "ready" })).toBe(false);
    expect(pushSwitchEnabled({ serverKnown: true, serverOff: true, state: "ready" })).toBe(false);
    expect(pushSwitchEnabled({ serverKnown: true, serverOff: false, state: "denied" })).toBe(false);
    expect(pushSwitchEnabled({ serverKnown: true, serverOff: false, state: null })).toBe(false);
  });
});
