"use client";

import { useCallback, useId, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { confirmInitialFocus, typedConfirmationMatches } from "@/components/ui/confirm-logic";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useT } from "@/lib/i18n";

export type ConfirmOptions = {
  title: string;
  description?: string;
  confirmLabel?: string;
  /** Renders the confirm button in the destructive variant. */
  danger?: boolean;
  /** The thing being acted on, by name (`acme/api`), set apart under the
   *  description so it is read before the button is pressed. */
  subject?: string;
  /** What will happen, one short line each. */
  consequences?: string[];
  /** Ask for this text to be typed before the button works. Use the object's
   *  name; for something that cannot be undone. */
  typedConfirmation?: string;
};

/** The body of a confirmation. Mounted inside a dialog, so what was typed is
 *  forgotten when the dialog closes. */
function ConfirmBody({
  options, onConfirm, onCancel, inline,
}: {
  options: ConfirmOptions | null;
  onConfirm: () => void;
  onCancel: () => void;
  inline: boolean;
}) {
  const t = useT();
  const [typed, setTyped] = useState("");
  const typedId = useId();
  const needsTyping = options?.typedConfirmation !== undefined;
  const ready = typedConfirmationMatches(typed, options?.typedConfirmation);
  const focus = confirmInitialFocus(options, inline);
  return (
    <>
      <DialogHeader>
        <DialogTitle>{options?.title}</DialogTitle>
        {options?.description && <DialogDescription>{options.description}</DialogDescription>}
      </DialogHeader>
      {options?.subject && (
        <p className="break-all rounded-lg bg-[var(--color-muted)] px-3 py-2 font-mono text-dense text-[var(--color-foreground)]">
          {options.subject}
        </p>
      )}
      {options?.consequences && options.consequences.length > 0 && (
        <ul className="list-disc space-y-1 pl-5 text-sm text-[var(--color-muted-foreground)]">
          {options.consequences.map((c) => <li key={c}>{c}</li>)}
        </ul>
      )}
      {needsTyping && (
        <form
          className="space-y-2"
          onSubmit={(e) => { e.preventDefault(); if (ready) onConfirm(); }}
        >
          <Label htmlFor={typedId}>
            {t("ui.forms.confirm.typePrompt", { text: options?.typedConfirmation ?? "" })}
          </Label>
          <Input
            id={typedId}
            value={typed}
            autoFocus={focus === "typed"}
            autoComplete="off"
            autoCapitalize="off"
            spellCheck={false}
            onChange={(e) => setTyped(e.target.value)}
            className="font-mono"
          />
        </form>
      )}
      <DialogFooter>
        <Button variant="ghost" autoFocus={focus === "cancel"} onClick={onCancel}>
          {t("common.cancel")}
        </Button>
        <Button
          autoFocus={focus === "confirm"}
          disabled={!ready}
          variant={options?.danger ? "destructive" : "default"}
          onClick={onConfirm}
        >
          {options?.confirmLabel ?? t("common.confirm")}
        </Button>
      </DialogFooter>
    </>
  );
}

/**
 * The confirmation dialog, controlled. `useConfirm` below is how a page
 * normally asks; this is for a place that already holds the open state, and
 * for the gallery (`inline` draws it in place).
 */
export function ConfirmDialog({
  open, options, onConfirm, onCancel, inline = false,
}: {
  open: boolean;
  options: ConfirmOptions | null;
  onConfirm: () => void;
  onCancel: () => void;
  inline?: boolean;
}) {
  const t = useT();
  // A plain question keeps the width it always had; the longer form (a named
  // object, consequences, typing) gets the 480px dialog.
  const extended = !!(options?.subject || options?.consequences?.length || options?.typedConfirmation !== undefined);
  return (
    <Dialog open={open} modal={!inline} onOpenChange={(o) => { if (!o) onCancel(); }}>
      <DialogContent
        inline={inline}
        closeLabel={t("ui.forms.dialog.close")}
        size={extended ? "sm" : "default"}
        className={extended ? undefined : "max-w-md"}
        // Without a description the dialog must not point at one that is
        // not there.
        {...(options?.description ? {} : { "aria-describedby": undefined })}
      >
        <ConfirmBody options={options} onConfirm={onConfirm} onCancel={onCancel} inline={inline} />
      </DialogContent>
    </Dialog>
  );
}

/**
 * Promise-based replacement for window.confirm.
 *
 * Usage:
 *   const { confirm, dialog } = useConfirm();
 *   ...
 *   if (await confirm({ title: t("..."), danger: true })) mut.mutate(id);
 *   ...
 *   return <div>...{dialog}</div>;   // render once per page
 *
 * For something that cannot be undone, name it and ask for it to be typed:
 *   confirm({ title, description, subject: repo.full_name,
 *             consequences: [t("...")], typedConfirmation: repo.full_name,
 *             danger: true })
 */
export function useConfirm(): {
  confirm: (opts: ConfirmOptions) => Promise<boolean>;
  dialog: React.ReactNode;
} {
  const [opts, setOpts] = useState<ConfirmOptions | null>(null);
  const resolver = useRef<((v: boolean) => void) | null>(null);

  const confirm = useCallback((o: ConfirmOptions) => {
    return new Promise<boolean>((resolve) => {
      // If a previous dialog is somehow still open, treat it as cancelled.
      resolver.current?.(false);
      resolver.current = resolve;
      setOpts(o);
    });
  }, []);

  const close = (result: boolean) => {
    resolver.current?.(result);
    resolver.current = null;
    setOpts(null);
  };

  const dialog = (
    <ConfirmDialog
      open={!!opts}
      options={opts}
      onConfirm={() => close(true)}
      onCancel={() => close(false)}
    />
  );

  return { confirm, dialog };
}
