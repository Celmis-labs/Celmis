"use client";

/**
 * Which shell is on, for the components inside it, and the control that
 * switches.
 *
 * Its own file, apart from `ui-shell.tsx`, which picks the shell: both shells
 * draw the toggle, and a module that imported them to provide the context
 * they read would be a circle.
 */

import { createContext, useContext } from "react";
import { PanelsTopLeftIcon } from "lucide-react";

import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

type UiVersion = { v2: boolean; setV2: (on: boolean) => void };

/** Outside a provider the classic navigation stands: a component rendered in
 *  a test or a page outside the shell behaves as it always did. */
export const UiVersionContext = createContext<UiVersion>({ v2: false, setV2: () => {} });

export function useUiVersion(): UiVersion {
  return useContext(UiVersionContext);
}

/** "Try the new navigation" in the classic shell, "Back to the classic
 *  navigation" in the new one. Takes effect at once and is remembered. */
export function UiVersionToggle({ className, menuItem = false }: {
  className?: string;
  /** Only inside a `role="menu"`: a menuitem outside one is an orphan role. */
  menuItem?: boolean;
}) {
  const { v2, setV2 } = useUiVersion();
  const t = useT();
  return (
    <button
      type="button"
      role={menuItem ? "menuitem" : undefined}
      data-ui-version-toggle
      onClick={() => setV2(!v2)}
      className={cn(
        "flex min-h-11 w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-xs transition-colors hover:bg-[var(--color-accent)] sm:min-h-0",
        className,
      )}
    >
      <PanelsTopLeftIcon className="h-3.5 w-3.5 shrink-0" />
      {t(v2 ? "nav2.backToClassic" : "nav2.tryNew")}
    </button>
  );
}
