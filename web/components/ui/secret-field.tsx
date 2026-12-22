"use client";

import * as React from "react";
import { CircleCheckIcon, EyeIcon, EyeOffIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { secretMode, showRevealToggle } from "@/components/ui/field-logic";
import { Input } from "@/components/ui/input";
import { useT } from "@/lib/i18n";

/**
 * A key or token the server keeps. When one is saved the field says so
 * ("Saved · ends in ab12") and offers Replace and Remove; it never has the
 * secret, only its last characters, so there is nothing to reveal. Typing a
 * new value shows an input, and only then a reveal toggle, for checking what
 * was pasted.
 *
 * `value` is the new value being typed; `onChange("")` clears it. Removing is
 * the page's to carry out (and usually to confirm) in `onRemove`.
 */
export function SecretField({
  label, savedLast4, value, onChange, onRemove, hint, error, placeholder, disabled, id,
  defaultReplacing = false, defaultRevealed = false, className,
}: {
  label: string;
  /** The last characters of the saved secret; absent when none is saved. */
  savedLast4?: string | null;
  value: string;
  onChange: (value: string) => void;
  onRemove?: () => void;
  hint?: React.ReactNode;
  error?: React.ReactNode;
  placeholder?: string;
  disabled?: boolean;
  id?: string;
  /** Start in the "type a new value" face (for a gallery of states). */
  defaultReplacing?: boolean;
  defaultRevealed?: boolean;
  className?: string;
}) {
  const t = useT();
  const [replacing, setReplacing] = React.useState(defaultReplacing);
  const [revealed, setRevealed] = React.useState(defaultRevealed);
  const hasSaved = !!savedLast4;
  const mode = secretMode(hasSaved, replacing);
  const toggle = showRevealToggle(mode, value);
  // A new saved value (a Replace that was saved, or Remove and a later save)
  // brings the field back to its "Saved" face. Adjusted while rendering, the
  // way React advises for state that follows a prop.
  const [seenLast4, setSeenLast4] = React.useState(savedLast4);
  if (seenLast4 !== savedLast4) {
    setSeenLast4(savedLast4);
    setReplacing(false);
    setRevealed(false);
  }
  const inputRef = React.useRef<HTMLInputElement>(null);
  const focusInput = React.useRef(false);
  const focusReplace = React.useRef(false);
  const replaceRef = React.useRef<HTMLButtonElement>(null);
  React.useEffect(() => {
    if (focusInput.current && mode === "entering") {
      focusInput.current = false;
      inputRef.current?.focus();
    }
    // Cancel removes the button that had focus; the Replace button it gives
    // way to is where the keyboard user was.
    if (focusReplace.current && mode === "saved") {
      focusReplace.current = false;
      replaceRef.current?.focus();
    }
  }, [mode]);

  return (
    <Field label={label} hint={hint} error={error} id={id} className={className}>
      {(p, labelId) => mode === "saved" ? (
        <div
          role="group"
          aria-labelledby={labelId}
          aria-describedby={p["aria-describedby"]}
          className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-[var(--color-border-strong)] bg-[var(--color-muted)] px-3 py-2"
        >
          <span className="flex min-w-0 flex-1 items-center gap-2 text-sm">
            <CircleCheckIcon aria-hidden className="size-4 shrink-0 text-[var(--color-success)]" />
            <span id={p.id}>{t("ui.forms.secret.saved", { last4: savedLast4 ?? "" })}</span>
          </span>
          <span className="flex items-center gap-1">
            <Button
              ref={replaceRef}
              type="button"
              variant="outline"
              size="xs"
              disabled={disabled}
              aria-label={t("ui.forms.secret.replaceNamed", { label })}
              onClick={() => { focusInput.current = true; setReplacing(true); }}
            >
              {t("ui.forms.secret.replace")}
            </Button>
            {onRemove && (
              <Button
                type="button"
                variant="ghost"
                size="xs"
                disabled={disabled}
                aria-label={t("ui.forms.secret.removeNamed", { label })}
                onClick={onRemove}
                className="text-[var(--color-destructive)] hover:text-[var(--color-destructive)]"
              >
                {t("ui.forms.secret.remove")}
              </Button>
            )}
          </span>
        </div>
      ) : (
        <div className="flex items-start gap-2">
          <div className="relative min-w-0 flex-1">
            <Input
              ref={inputRef}
              id={p.id}
              type={revealed && toggle ? "text" : "password"}
              value={value}
              disabled={disabled}
              placeholder={placeholder}
              autoComplete="new-password"
              autoCapitalize="off"
              spellCheck={false}
              aria-describedby={p["aria-describedby"]}
              aria-invalid={p["aria-invalid"]}
              onChange={(e) => onChange(e.target.value)}
              className={toggle ? "pr-12 font-mono" : "font-mono"}
            />
            {toggle && (
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-pressed={revealed}
                aria-label={revealed ? t("ui.forms.secret.hide") : t("ui.forms.secret.show")}
                onClick={() => setRevealed((r) => !r)}
                className="absolute right-0.5 top-1/2 -translate-y-1/2"
              >
                {revealed ? <EyeOffIcon aria-hidden /> : <EyeIcon aria-hidden />}
              </Button>
            )}
          </div>
          {hasSaved && (
            <Button
              type="button"
              variant="ghost"
              disabled={disabled}
              onClick={() => { focusReplace.current = true; setReplacing(false); setRevealed(false); onChange(""); }}
            >
              {t("ui.forms.secret.cancelReplace")}
            </Button>
          )}
        </div>
      )}
    </Field>
  );
}
