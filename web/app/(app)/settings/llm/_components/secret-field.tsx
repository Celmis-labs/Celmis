"use client";

// Page-local until the shared Field (secret) (F3) lands; replace then.

import { useId, useState } from "react";
import { EyeIcon, EyeOffIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useT } from "@/lib/i18n";

/**
 * A field for typing a secret. The page never holds a saved secret, so a
 * saved one is shown only as "Saved · ends in xxxx" above the field; what is
 * typed is hidden until the eye is pressed.
 */
export function SecretField({
  label, value, onChange, savedTail, placeholder, disabled, hint, onSubmit,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  /** Last characters of the saved secret, when there is one. */
  savedTail?: string | null;
  placeholder?: string;
  disabled?: boolean;
  hint?: React.ReactNode;
  /** Enter inside the field. */
  onSubmit?: () => void;
}) {
  const t = useT();
  const id = useId();
  const [shown, setShown] = useState(false);
  // The saved tail and the hint are what the field is described by, while
  // they are on the page.
  const describedBy = [savedTail ? `${id}-saved` : null, hint ? `${id}-hint` : null]
    .filter(Boolean).join(" ") || undefined;
  return (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      {savedTail ? (
        <p id={`${id}-saved`} className="text-xs text-[var(--color-muted-foreground)]">
          {t("settings.llm.hub.keyEnds", { tail: savedTail })}
        </p>
      ) : null}
      <div className="flex items-center gap-1">
        <Input
          id={id}
          type={shown ? "text" : "password"}
          value={value}
          autoComplete="off"
          spellCheck={false}
          disabled={disabled}
          placeholder={placeholder}
          aria-describedby={describedBy}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && onSubmit) { e.preventDefault(); onSubmit(); }
          }}
          className="min-w-0 flex-1"
        />
        <Button
          type="button" variant="ghost" size="icon"
          // One name and a pressed state, not a name that flips: "Show the
          // key, pressed" says what is on screen; "Hide the key, pressed"
          // contradicts itself.
          aria-label={t("settings.llm.hub.showKey")}
          aria-pressed={shown}
          aria-controls={id}
          onClick={() => setShown((s) => !s)}
        >
          {shown ? <EyeOffIcon /> : <EyeIcon />}
        </Button>
      </div>
      {hint ? <p id={`${id}-hint`} className="text-2xs text-[var(--color-muted-foreground)]">{hint}</p> : null}
    </div>
  );
}
