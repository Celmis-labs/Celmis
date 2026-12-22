import type { PushState } from "@/lib/push";

/** What the Notifications page says under the switch, as a message key and a
 *  tone. One sentence for each situation, and each says what to do. */
export type PushNotice = {
  key: string;
  tone: "info" | "warning";
  /** An instance administrator also gets a link to System status. */
  adminLink?: boolean;
};

const BLOCKED: readonly PushState[] = ["insecure", "ios-tab", "denied", "unsupported"];

export function pushNotice(input: {
  /** The server answered and has no VAPID keys. */
  serverOff: boolean;
  /** The browser's own state (`localState`, or "subscribed" for this device). */
  state: PushState | null;
  /** `Notification.permission`, when the browser has it. */
  permission: "default" | "granted" | "denied" | null;
}): PushNotice | null {
  if (input.serverOff) {
    return { key: "settings.notifications.serverOff", tone: "warning", adminLink: true };
  }
  const { state, permission } = input;
  if (state && BLOCKED.includes(state)) return { key: `push.error.${state}`, tone: "warning" };
  if (state === "subscribed" || permission === "granted") {
    return { key: "settings.notifications.permissionAllowed", tone: "info" };
  }
  if (state === "ready") return { key: "settings.notifications.permissionAsk", tone: "info" };
  return null;
}

/** Can the switch be flipped? Not while the server answer or the browser's
 *  state is still unknown, and not when nothing the person does can help. */
export function pushSwitchEnabled(input: {
  serverKnown: boolean;
  serverOff: boolean;
  state: PushState | null;
}): boolean {
  if (!input.serverKnown || input.serverOff || !input.state) return false;
  return input.state === "ready" || input.state === "subscribed";
}
