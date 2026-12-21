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
  return (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      {savedTail ? (
        <p className="text-xs text-[var(--color-muted-foreground)]">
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
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && onSubmit) { e.preventDefault(); onSubmit(); }
          }}
          className="min-w-0 flex-1"
        />
        <Button
          type="button" variant="ghost" size="icon"
          aria-label={shown ? t("settings.llm.hub.hideKey") : t("settings.llm.hub.showKey")}
          aria-pressed={shown}
          onClick={() => setShown((s) => !s)}
        >
          {shown ? <EyeOffIcon /> : <EyeIcon />}
        </Button>
      </div>
      {hint ? <p className="text-2xs text-[var(--color-muted-foreground)]">{hint}</p> : null}
    </div>
  );
}
