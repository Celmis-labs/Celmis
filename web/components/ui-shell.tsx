"use client";

/**
 * Picks the shell: the classic navigation or the new one.
 *
 * The first choice comes from the server (the cookie, or the build's default;
 * see lib/ui-v2.ts), so the first HTML is already the right shell. After that
 * the account menu's toggle changes it here, without a reload: the cookie is
 * written for the next visit and the other shell is drawn in place.
 */

import { useCallback, useMemo, useState } from "react";

import { AppShell } from "@/components/app-shell";
import { AppShellV2 } from "@/components/app-shell-v2";
import { UiVersionContext } from "@/components/ui-version";
import { SIDEBAR_COOKIE } from "@/lib/sidebar";
import { writeUiV2Cookie } from "@/lib/ui-v2";

/** The sidebar's saved state as the browser has it now. The server's copy is
 *  from the page load, and the person may have collapsed it since. */
function sidebarClosedNow(): boolean | null {
  const m = document.cookie.match(new RegExp(`(?:^|; )${SIDEBAR_COOKIE}=([^;]*)`));
  return m ? m[1] === "closed" : null;
}

export function UiShell({
  children,
  initialV2 = false,
  initialSidebarOpen = true,
  sidebarRemembered = true,
}: {
  children: React.ReactNode;
  /** From the cookie or the build default, resolved by the server. */
  initialV2?: boolean;
  initialSidebarOpen?: boolean;
  sidebarRemembered?: boolean;
}) {
  const [v2, setV2State] = useState(initialV2);
  const [sidebarOpen, setSidebarOpen] = useState(initialSidebarOpen);

  const setV2 = useCallback((on: boolean) => {
    writeUiV2Cookie(on);
    // The shell that is about to mount starts from this value.
    const closed = sidebarClosedNow();
    if (closed !== null) setSidebarOpen(!closed);
    setV2State(on);
  }, []);

  const value = useMemo(() => ({ v2, setV2 }), [v2, setV2]);
  const Shell = v2 ? AppShellV2 : AppShell;
  return (
    <UiVersionContext.Provider value={value}>
      <Shell initialSidebarOpen={sidebarOpen} sidebarRemembered={sidebarRemembered}>
        {children}
      </Shell>
    </UiVersionContext.Provider>
  );
}
