"use client";

import * as React from "react";
import { PlusIcon, XIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  addTags, removeLast, removeTag, tagKeyAction,
} from "@/components/ui/tag-input-logic";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * A list of short strings typed into one box: path patterns, labels. Enter
 * or a comma turns what is typed into a chip, Backspace in an empty box takes
 * the last one off, a paste with commas becomes several, a repeat is ignored
 * (and said so), and what is half typed when the box loses focus is kept
 * rather than lost. `presets` are ghost buttons under the box that add a
 * ready-made value and disappear once it is in.
 *
 * The chip is drawn here, in the look of the shared Tag (sunken ground,
 * caption size, small radius); it should switch to `Tag` from `badge.tsx`
 * once that lands.
 *
 * Takes `id`, `aria-describedby` and `aria-invalid` on its text box, so a
 * `Field` can wrap it.
 */
export function TagInput({
  value, onChange, presets = [], placeholder, disabled, caseInsensitive, max, mono = false,
  id, "aria-describedby": describedBy, "aria-invalid": invalid, "aria-label": ariaLabel, className,
}: {
  value: string[];
  onChange: (tags: string[]) => void;
  presets?: string[];
  placeholder?: string;
  disabled?: boolean;
  caseInsensitive?: boolean;
  max?: number;
  /** Chips in the mono face (path patterns). */
  mono?: boolean;
  id?: string;
  "aria-describedby"?: string;
  "aria-invalid"?: boolean | "true" | "false";
  "aria-label"?: string;
  className?: string;
}) {
  const t = useT();
  const [typed, setTyped] = React.useState("");
  const [said, setSaid] = React.useState("");
  const box = React.useRef<HTMLInputElement>(null);

  const commit = (raw: string) => {
    const r = addTags(value, raw, { caseInsensitive, max });
    if (r.added.length) {
      onChange(r.tags);
      setSaid(t("ui.forms.tags.added", { tag: r.added.join(", ") }));
    } else if (r.duplicates.length) {
      setSaid(t("ui.forms.tags.duplicate", { tag: r.duplicates[0] }));
    } else if (r.overflow.length) {
      setSaid(t("ui.forms.tags.full", { max: max ?? 0 }));
    }
    setTyped("");
  };
  const drop = (tag: string) => {
    onChange(removeTag(value, tag));
    setSaid(t("ui.forms.tags.removed", { tag }));
    box.current?.focus();
  };
  const keyOf = (s: string) => (caseInsensitive ? s.toLowerCase() : s);
  const taken = new Set(value.map(keyOf));
  const offered = presets.filter((p) => !taken.has(keyOf(p)));

  return (
    <div className={cn("space-y-2", className)}>
      <div
        onClick={() => box.current?.focus()}
        className={cn(
          "flex min-h-11 flex-wrap items-center gap-1.5 rounded-lg border border-[var(--color-input)] bg-[var(--color-card)] px-2 py-1.5 shadow-[var(--shadow-xs)] sm:min-h-9",
          "transition-[border-color,box-shadow] duration-150 hover:border-[var(--color-muted-foreground)]",
          "focus-within:border-[var(--color-ring)] focus-within:ring-[3px] focus-within:ring-[var(--color-ring)]/25",
          invalid && invalid !== "false" && "border-[var(--color-destructive)]",
          disabled && "opacity-60",
        )}
      >
        {value.map((tag) => (
          <span
            key={tag}
            className={cn(
              "inline-flex max-w-full items-center gap-1 rounded-sm bg-[var(--color-muted)] py-0.5 pl-2 pr-0.5 text-xs text-[var(--color-foreground)] ring-1 ring-inset ring-[var(--color-border)]",
              mono && "font-mono",
            )}
          >
            <span className="min-w-0 break-all">{tag}</span>
            <button
              type="button"
              disabled={disabled}
              aria-label={t("ui.forms.tags.removeNamed", { tag })}
              onClick={(e) => { e.stopPropagation(); drop(tag); }}
              className="grid size-5 shrink-0 place-items-center rounded-sm text-[var(--color-muted-foreground)] hover:bg-[var(--color-accent)] hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] disabled:pointer-events-none"
            >
              <XIcon aria-hidden className="size-3" />
            </button>
          </span>
        ))}
        <Input
          ref={box}
          id={id}
          value={typed}
          disabled={disabled}
          placeholder={value.length === 0 ? placeholder : undefined}
          aria-label={ariaLabel}
          aria-describedby={describedBy}
          aria-invalid={invalid}
          autoComplete="off"
          autoCapitalize="off"
          spellCheck={false}
          onChange={(e) => {
            const text = e.target.value;
            if (/[,\n]/.test(text)) commit(text);
            else setTyped(text);
          }}
          onKeyDown={(e) => {
            const action = tagKeyAction(e.key, typed, e.nativeEvent.isComposing);
            if (action === "add") {
              e.preventDefault();
              commit(typed);
            } else if (action === "removeLast" && value.length > 0) {
              e.preventDefault();
              onChange(removeLast(value));
              setSaid(t("ui.forms.tags.removed", { tag: value[value.length - 1] }));
            }
          }}
          onBlur={() => { if (typed.trim()) commit(typed); }}
          className={cn(
            "h-7 min-w-24 flex-1 border-0 bg-transparent px-1 shadow-none hover:border-0 focus-visible:border-0 focus-visible:ring-0 sm:h-7",
            mono && "font-mono",
          )}
        />
      </div>
      {offered.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          {offered.map((p) => (
            <Button
              key={p}
              type="button"
              variant="ghost"
              size="xs"
              disabled={disabled || (max !== undefined && value.length >= max)}
              aria-label={t("ui.forms.tags.addNamed", { tag: p })}
              onClick={() => { commit(p); box.current?.focus(); }}
              className={cn("border border-dashed border-[var(--color-border-strong)]", mono && "font-mono")}
            >
              <PlusIcon />
              {p}
            </Button>
          ))}
        </div>
      )}
      <span role="status" aria-live="polite" className="sr-only">{said}</span>
    </div>
  );
}
