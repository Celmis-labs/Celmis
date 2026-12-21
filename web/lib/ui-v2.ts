/** Which navigation a person sees: the classic shell or the new one.
 *
 *  A cookie, for the reason the sidebar's state is one (lib/sidebar.ts): only
 *  a cookie reaches the server, so the (app) layout can pick the shell before
 *  the first byte and nobody watches one navigation paint and turn into the
 *  other. The choice is per browser and is made in the account menu.
 *
 *  With no cookie the operator decides. `CELMIS_UI_V2` is a plain runtime
 *  variable, read on the server (not NEXT_PUBLIC_, which would be frozen into
 *  the published image at build time). The new navigation is the default; an
 *  operator who wants the classic one for everyone sets it to `0` in .env; a
 *  person's own choice still wins, in either direction.
 *
 *  A plain module, not part of a component file: the layout is a server
 *  component and needs these as values, not client references. */
export const UI_V2_COOKIE = "celmis-ui-v2";

/** Whether a value of `CELMIS_UI_V2` leaves the new navigation on. Only an
 *  explicit 0, false or off turns it off; unset or empty is the default, on. */
export function parseUiV2Default(raw: string | undefined): boolean {
  const v = (raw ?? "").trim().toLowerCase();
  return !(v === "0" || v === "false" || v === "off");
}

/** What the operator set for somebody who has not chosen. On unless the
 *  variable says off. Read when the server renders, from the container's
 *  environment: the layout reads cookies, so it is never prerendered. */
export function uiV2OperatorDefault(): boolean {
  return parseUiV2Default(process.env.CELMIS_UI_V2);
}

/** The saved choice wins; anything else in the cookie is no choice. */
export function resolveUiV2(cookie: string | undefined, operatorDefault: boolean): boolean {
  if (cookie === "on") return true;
  if (cookie === "off") return false;
  return operatorDefault;
}

export function writeUiV2Cookie(on: boolean): void {
  document.cookie = `${UI_V2_COOKIE}=${on ? "on" : "off"}; path=/; max-age=31536000; SameSite=Lax`;
}
