"use client";

import { GlobeIcon } from "lucide-react";
import { useState } from "react";

import { Select } from "@/components/ui/select";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuRadioGroup, DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { LOCALES, LOCALE_NAMES, useI18n, type Locale } from "@/lib/i18n";

/**
 * The language menu, on the same Radix menu every other menu uses: `role="menu"`
 * with one `menuitemradio` per language, arrow keys and type-ahead, Escape to
 * close, focus back on the button. It replaced a hand-made list over a
 * full-screen click-away layer that had none of those.
 *
 * The menu is mounted inside this component's own box and not in the document
 * body. The rail's account menu (app-shell) closes on any press outside its own
 * element, and a menu in the body is outside it: choosing a language there
 * would close the account menu, and this component with it, before the choice
 * registered.
 *
 * And it is not modal. A modal Radix menu sets `pointer-events: none` on the
 * body while it is open; in the rail's account menu (also in the body) a press
 * on that menu then lands on the page root, which the account menu counts as
 * outside, and the whole account menu closes instead of only this list.
 * Escape, the arrow keys, type-ahead and focus going back to the button after
 * Escape or a choice are the same either way. What changes: focus is not
 * trapped in the list, and a press outside closes it and also reaches what
 * was pressed (focus then stays there).
 */
export function LanguageSwitcher({ direction = "up" }: { direction?: "up" | "down" }) {
  const { locale, setLocale, t } = useI18n();
  // State, not a ref: the menu needs the element on the render that opens it.
  const [box, setBox] = useState<HTMLDivElement | null>(null);
  return (
    <div ref={setBox} className="relative">
      <DropdownMenu modal={false}>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            title={t("shell.language")}
            aria-label={`${t("shell.language")}: ${LOCALE_NAMES[locale]}`}
            className="flex items-center gap-1.5 min-h-11 rounded px-2 py-0.5 text-xs text-[var(--color-muted-foreground)] sm:min-h-6 sm:px-1.5 sm:text-2xs transition-colors hover:bg-[var(--color-accent)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--color-background)]"
          >
            <GlobeIcon aria-hidden className="h-3.5 w-3.5" />
            {LOCALE_NAMES[locale]}
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent
          container={box}
          side={direction === "up" ? "top" : "bottom"}
          align="start"
          // Escape closes this menu and only this one. Without it the same
          // press also reaches the account menu around it, which listens on
          // the document, and both would close at once.
          onEscapeKeyDown={(e) => e.stopPropagation()}
          className="max-h-72 w-40 overflow-y-auto border-[var(--color-border)] bg-[var(--color-card)] py-1 shadow-[var(--shadow-lg)]"
        >
          <DropdownMenuRadioGroup value={locale} onValueChange={(l) => setLocale(l as Locale)}>
            {LOCALES.map((l) => (
              <DropdownMenuRadioItem
                key={l}
                value={l}
                lang={l}
                className="px-2.5 text-xs data-[state=checked]:font-medium data-[state=checked]:text-[var(--color-primary)]"
              >
                {LOCALE_NAMES[l]}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}

/**
 * The same choice as a form control, for the Appearance and language page:
 * a Select over the 16 languages (arrow keys, type-ahead, Escape, focus back
 * on the button, all from the shared menu). Each language is named in itself.
 * `id` binds a <label htmlFor>; `onChosen` lets the page say "Saved".
 */
export function LanguageSelect({
  id, onChosen, className,
}: { id?: string; onChosen?: (locale: Locale) => void; className?: string }) {
  const { locale, setLocale } = useI18n();
  return (
    <Select
      id={id}
      className={className}
      value={locale}
      onChange={(l) => { setLocale(l as Locale); onChosen?.(l as Locale); }}
      options={LOCALES.map((l) => ({ value: l, label: LOCALE_NAMES[l] }))}
    />
  );
}
