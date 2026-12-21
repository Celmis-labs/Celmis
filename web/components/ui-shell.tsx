"use client";

/**
 * Picks the shell: the classic navigation or the new one.
 *
 * The first choice comes from the server (the cookie, or the build's default;
 * see lib/ui-v2.ts), so the first HTML is already the right shell. After that
 * the account menu's toggle changes it here, without a reload: the cookie is
 * written for the next visit and the other shell is drawn in place.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { usePathname } from "next/navigation";

import { useShellChrome } from "@/components/app-shell";
import { ShellFrame } from "@/components/shell-frame";
import { UiVersionContext } from "@/components/ui-version";
import { writeUiV2Cookie } from "@/lib/ui-v2";

export function UiShell({
  children,
  initialV2 = true,
  initialSidebarOpen = true,
  sidebarRemembered = true,
  overlay,
}: {
  children: React.ReactNode;
  /** Drawn beside the frame but inside the provider, so it too knows which
   *  navigation is on (the command palette lists pages under its names). */
  overlay?: React.ReactNode;
  /** From the cookie or the operator's default, resolved by the server. */
  initialV2?: boolean;
  initialSidebarOpen?: boolean;
  sidebarRemembered?: boolean;
}) {
  const [v2, setV2State] = useState(initialV2);
  const pathname = usePathname();
  // Called once, here: the sidebar's open state, the drawer, ⌘B and the tour
  // belong to the frame, so they survive a switch of navigation.
  const chrome = useShellChrome({ pathname, initialSidebarOpen, sidebarRemembered });

  // The button that was pressed is gone after the swap; keyboard focus would
  // fall to <body>. Put it on the new sidebar's account control.
  const refocus = useRef(false);
  const setV2 = useCallback((on: boolean) => {
    writeUiV2Cookie(on);
    refocus.current = true;
    setV2State(on);
  }, []);
  useEffect(() => {
    if (!refocus.current) return;
    refocus.current = false;
    document
      .querySelector<HTMLElement>("#app-sidebar [data-account-trigger], #app-sidebar [data-ui-version-toggle]")
      ?.focus();
  }, [v2]);

  const value = useMemo(() => ({ v2, setV2 }), [v2, setV2]);
  return (
    <UiVersionContext.Provider value={value}>
      <ShellFrame v2={v2} chrome={chrome}>{children}</ShellFrame>
      {overlay}
    </UiVersionContext.Provider>
  );
}
