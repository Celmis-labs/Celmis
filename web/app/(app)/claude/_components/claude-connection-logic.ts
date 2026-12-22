/**
 * What the Claude connect dialog lets you save, kept apart from React so it
 * can be tested.
 *
 * The rules are the server's (src/api/routers/claude_code.py save_connection,
 * src/agent/connection.py save_token): a subscription token (sk-ant-oat…) goes
 * to the personal slot only past an acknowledgement, and never to the shared
 * workspace slot. The dialog says so before Save, instead of leaving Save on
 * and showing the server's 400 as a toast.
 */

export type ConnectScope = "personal" | "workspace";

/** The scope a freshly opened dialog starts on. */
export const DEFAULT_CONNECT_SCOPE: ConnectScope = "personal";

/** `credential_kind(...) == KIND_OAUTH` on the server: the prefix of a
 *  `claude setup-token` value. */
export const SUBSCRIPTION_TOKEN_PREFIX = "sk-ant-oat";

export function isSubscriptionToken(token: string): boolean {
  return token.trim().startsWith(SUBSCRIPTION_TOKEN_PREFIX);
}

export type ConnectForm = {
  scope: ConnectScope;
  token: string;
  acknowledged: boolean;
  /** The server refused for want of the acknowledgement. */
  serverAsked: boolean;
};

export type ConnectFormState = {
  /** Show the terms warning and its checkbox. */
  needsAck: boolean;
  /** A subscription token pasted for the shared slot, which never takes one. */
  workspaceRefusesToken: boolean;
  canSave: boolean;
};

export function connectFormState(form: ConnectForm): ConnectFormState {
  const subscription = isSubscriptionToken(form.token);
  // The server's `credential_kind` may disagree with the prefix test: when it
  // has asked, the checkbox shows regardless.
  const needsAck = form.scope === "personal" && (form.serverAsked || subscription);
  const workspaceRefusesToken = form.scope === "workspace" && subscription;
  const canSave = form.token.trim() !== ""
    && !workspaceRefusesToken
    && (!needsAck || form.acknowledged);
  return { needsAck, workspaceRefusesToken, canSave };
}
