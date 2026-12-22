import { cookies } from "next/headers";

import { CommandPalette } from "@/components/command-palette";
import { UiShell } from "@/components/ui-shell";
import { SIDEBAR_COOKIE } from "@/lib/sidebar";
import { resolveUiV2, UI_V2_COOKIE, uiV2OperatorDefault } from "@/lib/ui-v2";

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  // Read here, on the server, so the sidebar's first paint is already the
  // width the person left it at — see SIDEBAR_COOKIE. The same for which
  // navigation they chose — see UI_V2_COOKIE.
  const jar = await cookies();
  const sidebar = jar.get(SIDEBAR_COOKIE)?.value;
  const v2 = resolveUiV2(jar.get(UI_V2_COOKIE)?.value, uiV2OperatorDefault());
  return (
    // Cmd+K / Ctrl+K on every signed-in page. Beside the frame, not in it: it
    // draws nothing until it is opened. Passed as the shell's overlay so it
    // sits inside the provider that says which navigation is on.
    <UiShell
      initialV2={v2}
      initialSidebarOpen={sidebar !== "closed"}
      sidebarRemembered={sidebar !== undefined}
      overlay={<CommandPalette />}
    >
      {children}
    </UiShell>
  );
}
