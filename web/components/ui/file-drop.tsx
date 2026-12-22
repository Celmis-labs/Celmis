"use client";

import * as React from "react";
import { FileIcon, PaperclipIcon, UploadIcon, XIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  acceptExtensions, formatBytes, validateFile, type FileProblem,
} from "@/components/ui/file-drop-logic";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * Choose a file or drop one on the area. One file; it is checked against
 * `accept` (the same string `<input accept>` takes) and `maxSize` (bytes) the
 * moment it arrives, and a refusal is said under the area in words. After a
 * good choice the area shows the file's name and size and a way to take it
 * off. The component holds no upload: `onChange` hands over the `File`.
 *
 * `variant="button"` is the compact form for an attachment: a button and,
 * once chosen, the file's name beside it.
 *
 * It takes `id`, `aria-describedby` and `aria-invalid` on its button, so a
 * `Field` can wrap it.
 */
export function FileDrop({
  value, onChange, accept, maxSize, error, disabled, variant = "area", dragging: draggingProp,
  id, "aria-describedby": describedBy, "aria-invalid": invalid, className,
}: {
  /** The chosen file (a `File` has these two fields). */
  value: { name: string; size: number } | null;
  onChange: (file: File | null) => void;
  accept?: string;
  /** In bytes. */
  maxSize?: number;
  /** An error that is not about the file's own type or size (the server refused it). */
  error?: React.ReactNode;
  disabled?: boolean;
  variant?: "area" | "button";
  /** Force the "a file is over the area" look (for a gallery of states). */
  dragging?: boolean;
  id?: string;
  "aria-describedby"?: string;
  "aria-invalid"?: boolean | "true" | "false";
  className?: string;
}) {
  const t = useT();
  const input = React.useRef<HTMLInputElement>(null);
  const errorId = React.useId();
  const [over, setOver] = React.useState(false);
  const [problem, setProblem] = React.useState<FileProblem | null>(null);
  const dragging = draggingProp ?? over;

  const types = acceptExtensions(accept).join(", ");
  const say = (p: FileProblem): string => {
    if (p.code === "empty") return t("ui.forms.file.emptyError");
    if (p.code === "size") {
      return t("ui.forms.file.sizeError", { size: formatBytes(p.size), max: formatBytes(p.max) });
    }
    return types
      ? t("ui.forms.file.typeError", { types })
      : t("ui.forms.file.typeErrorAny");
  };

  const take = (file: File | undefined) => {
    if (!file) return;
    const found = validateFile(file, { accept, maxSize });
    setProblem(found);
    if (!found) onChange(file);
  };
  const message = error ?? (problem ? say(problem) : null);
  const open = () => input.current?.click();
  // Remove takes away the button that had focus; the file chooser that takes
  // its place gets it, not <body>. Focused after the parent has re-rendered
  // with no file, by the id of the chooser (the area's or the compact one's).
  const chooser = React.useRef<HTMLButtonElement>(null);
  const refocus = React.useRef(false);
  React.useEffect(() => {
    if (refocus.current && !value) {
      refocus.current = false;
      chooser.current?.focus();
    }
  }, [value]);
  const clear = () => { refocus.current = true; setProblem(null); onChange(null); };

  const hidden = (
    <input
      ref={input}
      type="file"
      hidden
      tabIndex={-1}
      accept={accept}
      disabled={disabled}
      onChange={(e) => {
        take(e.target.files?.[0]);
        // The same file chosen twice in a row must still fire.
        e.target.value = "";
      }}
    />
  );
  const described = [describedBy, message ? errorId : null].filter(Boolean).join(" ") || undefined;
  const messageEl = message && (
    <p id={errorId} role="alert" className="mt-1.5 text-xs text-[var(--color-destructive)]">{message}</p>
  );

  if (variant === "button") {
    return (
      <div className={cn("min-w-0", className)}>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            ref={chooser}
            variant="outline"
            id={id}
            disabled={disabled}
            aria-describedby={described}
            aria-invalid={invalid ?? (message ? true : undefined)}
            onClick={open}
          >
            <PaperclipIcon aria-hidden />
            {value ? t("ui.forms.file.replace") : t("ui.forms.file.attach")}
          </Button>
          {value && (
            <span className="flex min-w-0 items-center gap-1.5 text-sm">
              <span className="truncate">{value.name}</span>
              <span className="shrink-0 text-xs text-[var(--color-muted-foreground)]">{formatBytes(value.size)}</span>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                disabled={disabled}
                aria-label={t("ui.forms.file.removeNamed", { name: value.name })}
                onClick={clear}
              >
                <XIcon aria-hidden />
              </Button>
            </span>
          )}
        </div>
        {messageEl}
        {hidden}
      </div>
    );
  }

  return (
    <div className={cn("min-w-0", className)}>
      <div
        onDragEnter={(e) => { e.preventDefault(); if (!disabled) setOver(true); }}
        onDragOver={(e) => { e.preventDefault(); }}
        onDragLeave={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false);
        }}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          if (!disabled) take(e.dataTransfer.files?.[0]);
        }}
        className={cn(
          "rounded-lg border border-dashed px-4 py-5 transition-colors",
          dragging
            ? "border-[var(--color-primary)] bg-[var(--color-primary-soft)]"
            : message
              ? "border-[var(--color-destructive)]"
              : "border-[var(--color-input)] bg-[var(--color-card)]",
          disabled && "opacity-60",
        )}
      >
        {value ? (
          <div className="flex items-center gap-3">
            <FileIcon aria-hidden className="size-5 shrink-0 text-[var(--color-muted-foreground)]" />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium">{value.name}</p>
              <p className="text-xs text-[var(--color-muted-foreground)]">{formatBytes(value.size)}</p>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              id={id}
              disabled={disabled}
              aria-describedby={described}
              aria-invalid={invalid ?? (message ? true : undefined)}
              onClick={open}
            >
              {t("ui.forms.file.replace")}
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              disabled={disabled}
              aria-label={t("ui.forms.file.removeNamed", { name: value.name })}
              onClick={clear}
            >
              <XIcon aria-hidden />
            </Button>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-2 text-center">
            <UploadIcon aria-hidden className="size-5 text-[var(--color-muted-foreground)]" />
            <p className="text-sm">
              {dragging ? t("ui.forms.file.dropHere") : t("ui.forms.file.drag")}
            </p>
            <Button
              type="button"
              ref={chooser}
              variant="outline"
              id={id}
              disabled={disabled}
              aria-describedby={described}
              aria-invalid={invalid ?? (message ? true : undefined)}
              onClick={open}
            >
              {t("ui.forms.file.choose")}
            </Button>
            {(types || maxSize !== undefined) && (
              <p className="text-xs text-[var(--color-muted-foreground)]">
                {[
                  types && t("ui.forms.file.accepts", { types }),
                  maxSize !== undefined && t("ui.forms.file.upTo", { max: formatBytes(maxSize) }),
                ].filter(Boolean).join(" · ")}
              </p>
            )}
          </div>
        )}
      </div>
      {messageEl}
      {hidden}
    </div>
  );
}
