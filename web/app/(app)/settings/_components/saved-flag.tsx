// Page-local: no shared component for this yet.
"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { CheckIcon } from "lucide-react";

import { useT } from "@/lib/i18n";

/** "Saved" beside a control that saves itself, for two seconds, said aloud.
 *  `flash()` is called from the control's change handler. */
export function useSavedFlag(): { shown: boolean; flash: () => void } {
  const [shown, setShown] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
  const flash = useCallback(() => {
    setShown(true);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setShown(false), 2000);
  }, []);
  return { shown, flash };
}

export function SavedFlag({ shown }: { shown: boolean }) {
  const t = useT();
  // The region is always there so a screen reader announces the text when it appears.
  return (
    <span role="status" aria-live="polite" className="inline-flex min-h-5 items-center gap-1 text-xs text-[var(--color-muted-foreground)]">
      {shown && (
        <>
          <CheckIcon aria-hidden className="size-3.5 text-[var(--color-success)]" />
          {t("settings.appearance.saved")}
        </>
      )}
    </span>
  );
}
