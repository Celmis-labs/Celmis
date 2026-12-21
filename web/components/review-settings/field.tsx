"use client";

/**
 * The building blocks every section is made of: a section frame, a group of
 * rows, and one row per setting that says whether this scope sets it or
 * inherits it, from where, and what resetting gives back.
 *
 * Inherited vs overridden is the whole point of this page, so it is decided
 * once, here, from the model — a row never works it out for itself.
 */

import { useId, useState } from "react";
import { RotateCcwIcon } from "lucide-react";

import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { Markdown } from "@/components/markdown";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CharCount } from "@/components/ui/char-count";
import { Field, InheritNote } from "@/components/ui/field";
import { FormSection, FormSections } from "@/components/ui/form-section";
import { OptionCard, OptionCardGroup } from "@/components/ui/option-card";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { useSettings } from "@/components/review-settings/context";
import {
  canonical, effective, isSet, type InheritableKey,
} from "@/components/review-settings/model";

// ─── frame ───────────────────────────────────────────────────────────

export function SectionFrame({
  id, title, description, children,
}: {
  id: string;
  /** Kept for the callers; the heading is the section's short name. */
  title: string;
  description: React.ReactNode;
  children: React.ReactNode;
}) {
  const t = useT();
  const name = t(`reviewSettings.nav.name.${id}`);
  return (
    <section aria-labelledby={`${id}-title`} className="space-y-8" data-tour={`settings-section:${id}`}>
      <header className="space-y-1">
        <h2 id={`${id}-title`} className="text-xl font-semibold tracking-tight">
          {name === `reviewSettings.nav.name.${id}` ? title : name}
        </h2>
        <p className="max-w-[70ch] text-sm text-[var(--color-muted-foreground)]">{description}</p>
      </header>
      <FormSections>{children}</FormSections>
    </section>
  );
}

/**
 * A group of settings: a FormSection, the group's name and one sentence at
 * the left, its rows at the right, divided by hairlines. A group without a
 * title (a section with one group) is the rows alone, in the same column.
 */
export function Group({
  title, description, children, className, action, tour,
}: {
  /** `data-tour` id (src/automation/ui_catalogue.py). */
  tour?: string;
  title?: string;
  description?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  action?: React.ReactNode;
}) {
  const rows = (
    <div className="divide-y divide-[var(--color-border)] rounded-[var(--radius)] border border-[var(--color-border)] bg-[var(--color-card)]">
      {children}
    </div>
  );
  if (!title) {
    return <div data-tour={tour} className={cn("min-w-0 max-w-[45rem]", className)}>{rows}</div>;
  }
  return (
    <div data-tour={tour} className="min-w-0">
      <FormSection
        title={title}
        help={description}
        // The heading column only sits beside the rows when the content column is
        // wide enough for both (the section list takes 13rem from it at 1280px).
        className={cn(
          "lg:grid-cols-1 @3xl:grid-cols-[280px_minmax(0,1fr)] [&>div:last-child]:max-w-[45rem]",
          className,
        )}
      >
        {action && <div className="flex justify-end">{action}</div>}
        {rows}
      </FormSection>
    </div>
  );
}

// ─── origin ──────────────────────────────────────────────────────────

/** A quiet marker beside a label, only where a value is set here ("Overridden"
 *  at a repository, "Workspace default" at Global). An inherited value shows
 *  nothing: inheriting is the normal state. The where-from and the way back
 *  are under the control (`OriginNote`). */
export function OriginBadge({ field, set: forced }: { field?: InheritableKey; set?: boolean }) {
  const t = useT();
  const { scope, draft } = useSettings();
  const set = forced ?? (field ? isSet(draft, field, scope.kind) : false);
  if (!set) return null;
  return (
    <Badge variant="outline" className="text-2xs font-normal text-[var(--color-muted-foreground)]">
      {scope.kind === "workspace"
        ? t("reviewSettings.origin.workspaceSet")
        : t("reviewSettings.origin.overridden")}
    </Badge>
  );
}

/** "Custom prompt", "Model set": a neutral marker that a value is set here.
 *  Plain muted text with an outline, not a warning colour. */
export function SetMarker({ label, className }: { label: React.ReactNode; className?: string }) {
  return (
    <Badge variant="outline" className={cn("text-2xs font-normal text-[var(--color-muted-foreground)]", className)}>
      {label}
    </Badge>
  );
}

/** Under a control whose value is set here: the shared `InheritNote`, "Changed
 *  from the built-in default: Off" with a Reset link, and nothing when the
 *  value is the inherited one. A row that is not one inheritable field (the
 *  repository instructions) passes `set`, and what it inherits is "none". */
export function OriginNote({
  field, describeInherited, set: forcedSet, onReset,
}: {
  field?: InheritableKey;
  describeInherited?: (value: unknown) => string;
  set?: boolean;
  onReset?: () => void;
}) {
  const t = useT();
  const { scope, draft, inh, setOwn, canEdit } = useSettings();
  const own = field ? canonical(field, draft.own[field], scope.kind) : forcedSet ? true : null;
  const set = forcedSet ?? own !== null;
  if (!set || own === null) return null;
  const reset = onReset ?? (field ? () => setOwn(field, null) : undefined);
  if (!reset) return null;
  const source = scope.kind === "workspace" || (field && inh.sources[field] !== "workspace")
    ? "builtin" : "workspace";
  return (
    <InheritNote
      className={cn("mt-2", !canEdit && "[&_button]:hidden")}
      value={own}
      inherited={field ? inh.values[field] : null}
      format={(v) => (describeInherited ? describeInherited(v) : t("reviewSettings.value.none"))}
      source={source}
      onReset={reset}
    />
  );
}

/** The reset icon beside an overridden row. Named for what it does at this
 *  scope: "use the workspace value" is not "use the built-in". Rows reset
 *  through `OriginNote`; this stays for a row that draws its own controls. */
export function ResetButton({
  onClick, label, disabled,
}: {
  onClick: () => void;
  label?: string;
  disabled?: boolean;
}) {
  const t = useT();
  const { scope } = useSettings();
  const name = label ?? (scope.kind === "workspace"
    ? t("reviewSettings.reset.toBuiltin")
    : t("reviewSettings.reset.toInherited"));
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon-sm"
      onClick={onClick}
      disabled={disabled}
      aria-label={name}
      title={name}
      className="shrink-0"
    >
      <RotateCcwIcon className="h-3.5 w-3.5" aria-hidden />
    </Button>
  );
}

// ─── one setting ─────────────────────────────────────────────────────

/**
 * One setting: label, description, control, and under it where the value
 * comes from, only when it is set at this scope. `inline` puts the control on
 * the right (switches); otherwise it sits under the text.
 * `describeInherited` turns the inherited value into words for the note.
 */
export function SettingRow({
  field, label, description, control, inline = false, describeInherited, htmlFor, extra,
  set: forcedSet, onReset, tour,
}: {
  /** `data-tour` id for a row that is not one inheritable field. */
  tour?: string;
  field?: InheritableKey;
  label: string;
  description?: React.ReactNode;
  control: React.ReactNode;
  inline?: boolean;
  describeInherited?: (value: unknown) => string;
  htmlFor?: string;
  extra?: React.ReactNode;
  /** For rows that are not one inheritable field (a whole agent list). */
  set?: boolean;
  onReset?: () => void;
}) {
  const { scope, draft } = useSettings();
  const set = forcedSet ?? (field ? isSet(draft, field, scope.kind) : false);
  const labelId = useId();
  const note = (
    <OriginNote field={field} set={forcedSet} onReset={onReset} describeInherited={describeInherited} />
  );
  const tourId = tour ?? (field ? `setting:${field}` : undefined);
  // A row whose control is wired by id is the shared Field: label, control,
  // the origin note, then the help line. The switch rows below stay bespoke
  // (label and help at the left, the switch at the right).
  if (htmlFor && !inline) {
    return (
      <div className="px-4 py-4" data-field={field} data-set={set ? "" : undefined} data-tour={tourId}>
        <Field label={label} hint={description} note={set ? note : undefined} id={htmlFor}>
          {() => control}
        </Field>
        {extra}
      </div>
    );
  }
  return (
    <div className="px-4 py-4" data-field={field} data-set={set ? "" : undefined} data-tour={tourId}>
      <div className={cn("flex gap-4", inline ? "items-start justify-between" : "flex-col gap-2")}>
        <div className="min-w-0 flex-1">
          <div className="flex min-h-8 flex-wrap items-center gap-x-2 gap-y-1">
            {htmlFor ? (
              <label id={labelId} htmlFor={htmlFor} className="text-sm font-medium">{label}</label>
            ) : (
              <span id={labelId} className="text-sm font-medium">{label}</span>
            )}
          </div>
          {description && (
            <p className="mt-0.5 max-w-[70ch] text-xs text-[var(--color-muted-foreground)]">{description}</p>
          )}
          {inline && note}
        </div>
        {inline ? <div className="shrink-0 pt-1.5">{control}</div> : null}
      </div>
      {!inline && <div className="mt-2">{control}</div>}
      {!inline && note}
      {extra}
    </div>
  );
}

/** A boolean setting as a switch row. Flipping always writes this scope's
 *  own value; the reset icon is how it goes back to inheriting. */
export function BooleanRow({
  field, label, description, disabled,
}: {
  field: InheritableKey;
  label: string;
  description?: React.ReactNode;
  disabled?: boolean;
}) {
  const t = useT();
  const { scope, draft, inh, setOwn, canEdit } = useSettings();
  const id = useId();
  const on = Boolean(effective(draft, field, scope.kind, inh));
  return (
    <SettingRow
      field={field}
      label={label}
      description={description}
      htmlFor={id}
      inline
      describeInherited={(v) => (v ? t("reviewSettings.value.on") : t("reviewSettings.value.off"))}
      control={(
        <Switch
          id={id}
          checked={on}
          disabled={!canEdit || disabled}
          onCheckedChange={(v) => setOwn(field, v)}
        />
      )}
    />
  );
}

// ─── choice cards ────────────────────────────────────────────────────

/**
 * One of a closed set, as selectable cards — native radios underneath, so
 * arrow keys move between them and a screen reader says "3 of 3".
 */
export function ChoiceCards({
  name, value, options, onChange, disabled, columns = 3, label,
}: {
  name: string;
  value: string;
  options: { value: string; title: string; body: string; badge?: string }[];
  onChange: (v: string) => void;
  disabled?: boolean;
  columns?: 2 | 3;
  label: string;
}) {
  return (
    <OptionCardGroup label={label} columns={columns}>
      {options.map((o) => (
        <OptionCard
          key={o.value}
          type="radio"
          name={name}
          value={o.value}
          checked={o.value === value}
          disabled={disabled}
          onCheckedChange={() => onChange(o.value)}
          title={o.title}
          description={o.body}
          meta={o.badge ? (
            <Badge variant="outline" className="text-2xs font-normal text-[var(--color-muted-foreground)]">
              {o.badge}
            </Badge>
          ) : undefined}
        />
      ))}
    </OptionCardGroup>
  );
}

/** A closed-choice setting as a row of cards. */
export function ChoiceRow({
  field, label, description, options, disabled, columns,
}: {
  field: InheritableKey;
  label: string;
  description?: React.ReactNode;
  options: { value: string; title: string; body: string }[];
  disabled?: boolean;
  columns?: 2 | 3;
}) {
  const t = useT();
  const { scope, draft, inh, setOwn, canEdit } = useSettings();
  const id = useId();
  const current = String(effective(draft, field, scope.kind, inh) ?? options[0]?.value ?? "");
  const builtin = String(inh.values[field] ?? "");
  return (
    <SettingRow
      field={field}
      label={label}
      description={description}
      describeInherited={(v) => options.find((o) => o.value === v)?.title ?? String(v ?? "")}
      control={(
        <div id={id}>
          <ChoiceCards
            name={`${field}-${id}`}
            value={current}
            label={label}
            columns={columns}
            disabled={!canEdit || disabled}
            onChange={(v) => setOwn(field, v)}
            options={options.map((o) => ({
              ...o,
              badge: o.value === builtin ? t("reviewSettings.value.inheritedChoice") : undefined,
            }))}
          />
        </div>
      )}
    />
  );
}

// ─── text ────────────────────────────────────────────────────────────

/** "123 / 2000" near a limit. It lives with the shared form components now
 *  (`components/ui/char-count.tsx`); re-exported so importers keep working. */
export { CharCount };

/**
 * Markdown text with Write / Preview, and a character count. The preview
 * renders what the agents are handed; it is not a second editor.
 */
export function MarkdownEditor({
  id, value, onChange, max, placeholder, disabled, rows = 8, describedBy,
}: {
  id: string;
  value: string;
  onChange: (v: string) => void;
  max: number;
  placeholder?: string;
  disabled?: boolean;
  rows?: number;
  describedBy?: string;
}) {
  const t = useT();
  const [mode, setMode] = useState<"write" | "preview">("write");
  return (
    <div className="rounded-md border border-[var(--color-input)] focus-within:ring-2 focus-within:ring-[var(--color-ring)]">
      <div className="flex items-center justify-between gap-2 border-b border-[var(--color-border)] px-2 py-1">
        <SegmentedControl
          label={t("reviewSettings.editor.mode")}
          semantics="tabs"
          size="sm"
          value={mode}
          onValueChange={setMode}
          segments={[
            { value: "write", label: t("reviewSettings.editor.write") },
            { value: "preview", label: t("reviewSettings.editor.preview") },
          ]}
        />
        <CharCount count={value.length} max={max} />
      </div>
      {mode === "write" ? (
        <Textarea
          id={id}
          aria-describedby={describedBy}
          rows={rows}
          value={value}
          maxLength={max}
          placeholder={placeholder}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value)}
          className="rounded-none border-0 font-mono text-xs leading-relaxed focus-visible:ring-0 focus-visible:ring-offset-0"
        />
      ) : (
        <div id={`${id}-preview`} className="min-h-32 px-3 py-2">
          {value.trim() ? (
            <Markdown text={value} />
          ) : (
            <p className="text-xs text-[var(--color-muted-foreground)]">{t("reviewSettings.editor.empty")}</p>
          )}
        </div>
      )}
    </div>
  );
}

/** A free-text setting (blank = inherit) as a markdown editor row. */
export function TextRow({
  field, label, description, max, placeholder, rows,
}: {
  field: InheritableKey;
  label: string;
  description?: React.ReactNode;
  max: number;
  placeholder?: string;
  rows?: number;
}) {
  const t = useT();
  const { scope, draft, inh, setOwn, canEdit } = useSettings();
  const id = useId();
  const own = (draft.own[field] as string | null) ?? "";
  const inherited = typeof inh.values[field] === "string" ? (inh.values[field] as string) : "";
  return (
    <SettingRow
      field={field}
      label={label}
      htmlFor={id}
      description={description}
      control={(
        <MarkdownEditor
          id={id}
          value={own}
          max={max}
          rows={rows}
          disabled={!canEdit}
          placeholder={inherited
            ? (scope.kind === "repo"
              ? t("reviewSettings.text.inheritsPlaceholder", { text: inherited.slice(0, 160) })
              : inherited)
            : placeholder}
          onChange={(v) => setOwn(field, v.trim() ? v : null)}
        />
      )}
    />
  );
}

/** A value read for "Workspace default: …" lines. */
export function useDescribe() {
  const t = useT();
  return {
    bool: (v: unknown) => (v ? t("reviewSettings.value.on") : t("reviewSettings.value.off")),
    list: (v: unknown, empty: string) => {
      const list = Array.isArray(v) ? (v as string[]) : [];
      return list.length ? list.join(", ") : empty;
    },
  };
}

/** Whether a field's draft differs from what was loaded — for a row that
 *  wants to say "unsaved". */
export function useFieldChanged(field: InheritableKey): boolean {
  const { scope, draft, original } = useSettings();
  return JSON.stringify(canonical(field, draft.own[field], scope.kind))
    !== JSON.stringify(canonical(field, original.own[field], scope.kind));
}
