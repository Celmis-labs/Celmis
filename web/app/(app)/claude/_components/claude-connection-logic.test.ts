import { describe, expect, it } from "vitest";

import {
  connectFormState, DEFAULT_CONNECT_SCOPE, isSubscriptionToken, type ConnectForm,
} from "./claude-connection-logic";

const KEY = "sk-ant-api03-abc";
const OAT = "sk-ant-oat01-abc";

const form = (over: Partial<ConnectForm>): ConnectForm => ({
  scope: "personal", token: "", acknowledged: false, serverAsked: false, ...over,
});

describe("isSubscriptionToken", () => {
  it("knows a setup-token by its prefix, ignoring surrounding spaces", () => {
    expect(isSubscriptionToken(OAT)).toBe(true);
    expect(isSubscriptionToken(`  ${OAT}\n`)).toBe(true);
    expect(isSubscriptionToken(KEY)).toBe(false);
    expect(isSubscriptionToken("")).toBe(false);
  });
});

describe("connectFormState", () => {
  it("opens on the personal scope", () => {
    expect(DEFAULT_CONNECT_SCOPE).toBe("personal");
  });

  it("keeps Save off with nothing pasted", () => {
    expect(connectFormState(form({ token: "   " })).canSave).toBe(false);
  });

  it("saves an API key to either slot without asking", () => {
    for (const scope of ["personal", "workspace"] as const) {
      const s = connectFormState(form({ scope, token: KEY }));
      expect(s).toEqual({ needsAck: false, workspaceRefusesToken: false, canSave: true });
    }
  });

  it("asks for the acknowledgement before a subscription token goes to the personal slot", () => {
    const asked = connectFormState(form({ token: OAT }));
    expect(asked.needsAck).toBe(true);
    expect(asked.canSave).toBe(false);
    const ticked = connectFormState(form({ token: OAT, acknowledged: true }));
    expect(ticked.needsAck).toBe(true);
    expect(ticked.canSave).toBe(true);
  });

  it("shows the checkbox when the server asked, whatever the prefix says", () => {
    const s = connectFormState(form({ token: KEY, serverAsked: true }));
    expect(s.needsAck).toBe(true);
    expect(s.canSave).toBe(false);
  });

  it("never lets a subscription token into the workspace slot, ticked or not", () => {
    for (const acknowledged of [false, true]) {
      const s = connectFormState(form({ scope: "workspace", token: OAT, acknowledged }));
      expect(s.workspaceRefusesToken).toBe(true);
      // No checkbox to tick past it: the server refuses it either way.
      expect(s.needsAck).toBe(false);
      expect(s.canSave).toBe(false);
    }
  });
});
