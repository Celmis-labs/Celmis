"use client";

import { useSyncExternalStore } from "react";
import { MoonIcon, SunIcon } from "lucide-react";

import { SegmentedControl } from "@/components/ui/segmented-control";
import {
  THEME_CHOICE_EVENT, chooseTheme, readThemeChoice, type ThemeChoice,
} from "@/components/theme-choice";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/** The `dark` class on <html> is the store: the init script sets it before
 *  React exists, and the sidebar and the rail each render a toggle, so the
 *  state cannot live in one of them. Read with the hook meant for a store
 *  outside React rather than copied into state by a mount effect — which
 *  rendered "Light" on every first paint of a dark page and left two toggles
 *  free to disagree. */
function subscribeTheme(onChange: () => void): () => void {
  const observer = new MutationObserver(onChange);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  return () => observer.disconnect();
}

function readDark(): boolean {
  return document.documentElement.classList.contains("dark");
}

/** Saves a choice and tells every theme control in this tab. */
function commitChoice(choice: ThemeChoice) {
  chooseTheme(choice);
  window.dispatchEvent(new Event(THEME_CHOICE_EVENT));
}

function subscribeChoice(onChange: () => void): () => void {
  window.addEventListener("storage", onChange);
  window.addEventListener(THEME_CHOICE_EVENT, onChange);
  return () => {
    window.removeEventListener("storage", onChange);
    window.removeEventListener(THEME_CHOICE_EVENT, onChange);
  };
}

/** Light, dark or match the system, as three radios. The page that shows it
 *  (Settings, Appearance and language) says "Saved" through `onChosen`. */
export function ThemeChoiceControl({ onChosen }: { onChosen?: (choice: ThemeChoice) => void }) {
  const t = useT();
  const choice = useSyncExternalStore<ThemeChoice>(subscribeChoice, readThemeChoice, () => "system");
  return (
    <SegmentedControl<ThemeChoice>
      label={t("shell.theme")}
      value={choice}
      onValueChange={(next) => { commitChoice(next); onChosen?.(next); }}
      segments={[
        { value: "light", label: t("shell.light") },
        { value: "dark", label: t("shell.dark") },
        { value: "system", label: t("settings.appearance.themeSystem") },
      ]}
    />
  );
}

export function ThemeToggle({ compact = false }: { compact?: boolean }) {
  const t = useT();
  const dark = useSyncExternalStore(subscribeTheme, readDark, () => false);
  const toggle = () => {
    // A choice is saved here and on the Appearance page, nowhere else. Until
    // one is, the system decides (lib/theme.ts, ThemeSync); once it is, it wins.
    commitChoice(dark ? "light" : "dark");
  };
  return (
    <button
      type="button"
      onClick={toggle}
      title={t("shell.theme")}
      // The icon alone is a switch named Theme, pressed while it is dark. With
      // the word written beside it, the name starts with that word (WCAG
      // 2.5.3: "Theme" over a button that reads "Light" is a name that does
      // not match), and the word already says which theme is on.
      aria-label={compact ? t("shell.theme") : `${dark ? t("shell.dark") : t("shell.light")} · ${t("shell.theme")}`}
      aria-pressed={compact ? dark : undefined}
      className={cn(
        "inline-flex items-center gap-1.5 rounded text-xs text-[var(--color-muted-foreground)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--color-foreground)]",
        compact
          ? "size-9 justify-center rounded-md"
          : "min-h-11 px-2 py-0.5 sm:min-h-0 sm:px-1.5 sm:text-2xs",
      )}
    >
      {dark ? <MoonIcon aria-hidden className="h-3.5 w-3.5" /> : <SunIcon aria-hidden className="h-3.5 w-3.5" />}
      {!compact && (dark ? t("shell.dark") : t("shell.light"))}
    </button>
  );
}
