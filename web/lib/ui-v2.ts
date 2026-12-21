/** Which navigation a person sees: the classic shell or the new one.
 *
 *  A cookie, for the reason the sidebar's state is one (lib/sidebar.ts): only
 *  a cookie reaches the server, so the (app) layout can pick the shell before
 *  the first byte and nobody watches one navigation paint and turn into the
 *  other. The choice is per browser and is made in the account menu.
 *
 *  With no cookie the build decides. `NEXT_PUBLIC_CELMIS_UI_V2` is substituted
 *  at build time like every NEXT_PUBLIC_ variable, so an operator who wants
 *  the new navigation for everyone builds the image with it set to `1`; a
 *  person's own choice still wins, in either direction.
 *
 *  A plain module, not part of a component file: the layout is a server
 *  component and needs these as values, not client references. */
export const UI_V2_COOKIE = "celmis-ui-v2";

/** What the build was told to show to somebody who has not chosen. Off unless
 *  the variable says on. */
export function uiV2BuildDefault(): boolean {
  const raw = (process.env.NEXT_PUBLIC_CELMIS_UI_V2 ?? "").trim().toLowerCase();
  return raw === "1" || raw === "true" || raw === "on";
}

/** The saved choice wins; anything else in the cookie is no choice. */
export function resolveUiV2(cookie: string | undefined, buildDefault: boolean): boolean {
  if (cookie === "on") return true;
  if (cookie === "off") return false;
  return buildDefault;
}

export function writeUiV2Cookie(on: boolean): void {
  document.cookie = `${UI_V2_COOKIE}=${on ? "on" : "off"}; path=/; max-age=31536000; SameSite=Lax`;
}
