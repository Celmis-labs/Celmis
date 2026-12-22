"use client";

import * as React from "react";
import { CircleAlertIcon, Loader2Icon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { differsFromInherited, fieldIds } from "@/components/ui/field-logic";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/** What a control needs to be part of a Field: its id, the sentence that
 *  describes it, and whether it is invalid. Safe to spread on an `Input`. */
export type FieldControlProps = {
  id: string;
  "aria-describedby"?: string;
  "aria-invalid"?: true;
};

/**
 * One labelled setting: label, control, hint, error, and an optional note
 * under it (`InheritNote`). The control is wired by id: the label points at
 * it, and the hint and error are what it is described by, but only while
 * they are on the page.
 *
 * `children` is either a function that receives the props to spread on the
 * control (and, second, the id of the label, for a control that is not a
 * native input and is named with `aria-labelledby`), or a single element that takes `id`, `aria-describedby` and
 * `aria-invalid` (an `Input`, a `Textarea`, `TagInput`).
 */
export function Field({
  label, hint, error, optional = false, note, id: idProp, children, className, labelAction,
}: {
  label: React.ReactNode;
  /** One short sentence of help, under the control. */
  hint?: React.ReactNode;
  /** What is wrong, in words that say what to do. */
  error?: React.ReactNode;
  /** Say the field may be left empty. */
  optional?: boolean;
  /** Under the control and above the hint: an `InheritNote`. */
  note?: React.ReactNode;
  id?: string;
  children: React.ReactNode | ((p: FieldControlProps, labelId: string) => React.ReactNode);
  className?: string;
  /** Right of the label (a "Generate" link). */
  labelAction?: React.ReactNode;
}) {
  const t = useT();
  const auto = React.useId();
  const base = idProp ?? `field-${auto}`;
  const ids = fieldIds(base, { hint: !!hint, error: !!error, note: !!note });
  const labelId = `${base}-label`;
  const props: FieldControlProps = {
    id: ids.control,
    "aria-describedby": ids.describedBy,
    "aria-invalid": error ? true : undefined,
  };
  let control: React.ReactNode;
  if (typeof children === "function") {
    control = children(props, labelId);
  } else if (React.isValidElement<Record<string, unknown>>(children)) {
    control = React.cloneElement(children, {
      id: children.props.id ?? props.id,
      "aria-describedby": children.props["aria-describedby"] ?? props["aria-describedby"],
      "aria-invalid": children.props["aria-invalid"] ?? props["aria-invalid"],
    });
  } else {
    control = children;
  }
  return (
    <div className={cn("space-y-1.5", className)}>
      <div className="flex items-baseline justify-between gap-2">
        <Label id={labelId} htmlFor={ids.control} className="text-sm font-medium leading-5">
          {label}
          {optional && (
            <span className="ml-1.5 font-normal text-[var(--color-muted-foreground)]">
              {t("ui.forms.field.optional")}
            </span>
          )}
        </Label>
        {labelAction}
      </div>
      {control}
      {note && <div id={ids.note}>{note}</div>}
      {hint && (
        <p id={ids.hint} className="text-xs text-[var(--color-muted-foreground)]">{hint}</p>
      )}
      {error && (
        <p id={ids.error} role="alert" className="flex items-start gap-1.5 text-xs text-[var(--color-destructive)]">
          <CircleAlertIcon aria-hidden className="mt-0.5 size-3.5 shrink-0" />
          <span>{error}</span>
        </p>
      )}
    </div>
  );
}

type FieldFrame = Pick<React.ComponentProps<typeof Field>, "label" | "hint" | "error" | "optional" | "note" | "labelAction" | "className">;

/** A single-line text field. */
export const TextField = React.forwardRef<
  HTMLInputElement,
  FieldFrame & Omit<React.InputHTMLAttributes<HTMLInputElement>, "className">
>(({ label, hint, error, optional, note, labelAction, className, id, ...input }, ref) => (
  <Field label={label} hint={hint} error={error} optional={optional} note={note} labelAction={labelAction} className={className} id={id}>
    {(p) => <Input ref={ref} {...input} id={p.id} aria-describedby={p["aria-describedby"]} aria-invalid={p["aria-invalid"]} />}
  </Field>
));
TextField.displayName = "TextField";

/** A number with its unit written inside the box, on the right ("30 days").
 *  The unit is read out with the value. */
export const NumberField = React.forwardRef<
  HTMLInputElement,
  FieldFrame & { unit: string } & Omit<React.InputHTMLAttributes<HTMLInputElement>, "className" | "type">
>(({ label, hint, error, optional, note, labelAction, className, id, unit, ...input }, ref) => {
  const unitId = React.useId();
  return (
    <Field label={label} hint={hint} error={error} optional={optional} note={note} labelAction={labelAction} className={className} id={id}>
      {(p) => (
        <div className="relative">
          <Input
            ref={ref}
            inputMode="decimal"
            {...input}
            type="number"
            id={p.id}
            aria-describedby={[unitId, p["aria-describedby"]].filter(Boolean).join(" ")}
            aria-invalid={p["aria-invalid"]}
            className="pr-16 tabular-nums"
          />
          <span
            id={unitId}
            className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-sm text-[var(--color-muted-foreground)]"
          >
            {unit}
          </span>
        </div>
      )}
    </Field>
  );
});
NumberField.displayName = "NumberField";

/** A multi-line text field. */
export const TextareaField = React.forwardRef<
  HTMLTextAreaElement,
  FieldFrame & Omit<React.TextareaHTMLAttributes<HTMLTextAreaElement>, "className">
>(({ label, hint, error, optional, note, labelAction, className, id, ...area }, ref) => (
  <Field label={label} hint={hint} error={error} optional={optional} note={note} labelAction={labelAction} className={className} id={id}>
    {(p) => <Textarea ref={ref} {...area} id={p.id} aria-describedby={p["aria-describedby"]} aria-invalid={p["aria-invalid"]} />}
  </Field>
));
TextareaField.displayName = "TextareaField";

/**
 * An on/off setting as a row: label and hint at the left, the switch at the
 * right. It saves itself: flipping it is the whole action, there is no
 * Save for it. `pending` shows a spinner while that save is in flight and
 * holds the switch; `error` is what to show when it failed (and the switch
 * is back where it was).
 */
export function SwitchRow({
  label, hint, checked, onCheckedChange, disabled, pending = false, error, id: idProp, className,
}: {
  label: React.ReactNode;
  hint?: React.ReactNode;
  checked: boolean;
  onCheckedChange?: (checked: boolean) => void;
  disabled?: boolean;
  pending?: boolean;
  error?: React.ReactNode;
  id?: string;
  className?: string;
}) {
  const auto = React.useId();
  const base = idProp ?? `switch-${auto}`;
  const ids = fieldIds(base, { hint: !!hint, error: !!error });
  // Switch takes only the props it declares and passes the rest on to its
  // button, which is how the description reaches the control.
  const describe = { "aria-describedby": ids.describedBy } as object;
  return (
    <div className={cn("space-y-1.5", className)}>
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <Label htmlFor={ids.control} className="text-sm font-medium leading-5">{label}</Label>
          {hint && <p id={ids.hint} className="mt-0.5 text-xs text-[var(--color-muted-foreground)]">{hint}</p>}
        </div>
        <div className="flex shrink-0 items-center gap-2 pt-0.5">
          {pending && <Loader2Icon aria-hidden className="size-3.5 animate-spin text-[var(--color-muted-foreground)]" />}
          <Switch
            id={ids.control}
            checked={checked}
            disabled={disabled || pending}
            onCheckedChange={onCheckedChange}
            {...describe}
          />
        </div>
      </div>
      {error && (
        <p id={ids.error} role="alert" className="flex items-start gap-1.5 text-xs text-[var(--color-destructive)]">
          <CircleAlertIcon aria-hidden className="mt-0.5 size-3.5 shrink-0" />
          <span>{error}</span>
        </p>
      )}
    </div>
  );
}

/**
 * Under a control, only when its value is not what it would inherit:
 * "Changed from the built-in default: Off", and a link that puts it back.
 * Renders nothing when the value is the inherited one, so a page can mount
 * one under every field.
 */
export function InheritNote({
  value, inherited, format, source = "builtin", onReset, className,
}: {
  value: unknown;
  inherited: unknown;
  /** The inherited value in words ("Off", "30 days"); the value as typed when absent. */
  format?: (v: unknown) => string;
  source?: "builtin" | "workspace";
  onReset: () => void;
  className?: string;
}) {
  const t = useT();
  if (!differsFromInherited(value, inherited)) return null;
  const shown = format ? format(inherited) : inherited == null || inherited === "" ? "—" : String(inherited);
  const from = t(`ui.forms.inherit.source.${source}`);
  return (
    <p className={cn("flex flex-wrap items-center gap-x-2 text-xs text-[var(--color-attention)]", className)}>
      <span>{t("ui.forms.inherit.changed", { source: from, value: shown })}</span>
      <Button
        type="button"
        variant="link"
        size="xs"
        onClick={onReset}
        aria-label={t("ui.forms.inherit.resetTo", { source: from })}
        // At least 24px tall (WCAG 2.5.8); a link-look button is otherwise
        // only as tall as its text.
        className="min-h-6 text-xs"
      >
        {t("ui.forms.inherit.reset")}
      </Button>
    </p>
  );
}
