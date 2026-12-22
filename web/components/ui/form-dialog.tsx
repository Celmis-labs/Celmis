"use client";

import * as React from "react";

import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
  type DialogSize,
} from "@/components/ui/dialog";
import { useT } from "@/lib/i18n";

/** The footer of a one-time secret: Close works once it is acknowledged. Its
 *  own component, so the box is empty again the next time the dialog opens. */
function SecretFooter({ onClose, defaultAcknowledged }: { onClose: () => void; defaultAcknowledged: boolean }) {
  const t = useT();
  const [copied, setCopied] = React.useState(defaultAcknowledged);
  return (
    <div className="space-y-3">
      <label className="flex cursor-pointer items-center gap-2 text-sm">
        <Checkbox checked={copied} onChange={(e) => setCopied(e.target.checked)} />
        {t("ui.forms.dialog.copiedAck")}
      </label>
      <DialogFooter>
        <Button type="button" disabled={!copied} onClick={onClose}>
          {t("ui.forms.dialog.close")}
        </Button>
      </DialogFooter>
    </div>
  );
}

/**
 * A dialog with a form in it, in the states every one of them has:
 *
 *   resting      Cancel at the left of the primary button
 *   submitting   the primary shows its spinner, every field is disabled
 *                (they sit in a disabled <fieldset>), Cancel and Esc wait
 *   error        a danger Callout above the footer, where the buttons are
 *   one-time     `oneTimeSecret`: shows something that cannot be seen again
 *   secret       (a token). Esc and a click outside do nothing, there is no
 *                corner X, and Close stays off until "I have copied it" is
 *                ticked.
 *
 * Width is `sm` (480px: a confirmation or a short form) or `md` (640px: a
 * form with a Stepper); below 640px the dialog is the screen. For a stepped
 * form pass `onBack` and make `submitLabel` "Next" until the last step; the
 * Back and Next buttons live in the footer, the step list in the body.
 */
export function FormDialog({
  open, onOpenChange, title, description, size = "sm", children, error, submitting = false,
  submitLabel, onSubmit, submitDisabled = false, danger = false, cancelLabel, onBack, backLabel,
  oneTimeSecret = false, defaultAcknowledged = false, inline = false,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  /** One line under the title. */
  description?: string;
  size?: Exclude<DialogSize, "default">;
  children: React.ReactNode;
  /** Why it failed, in a sentence that says what to do. */
  error?: React.ReactNode;
  submitting?: boolean;
  submitLabel: string;
  onSubmit: () => void;
  submitDisabled?: boolean;
  danger?: boolean;
  cancelLabel?: string;
  onBack?: () => void;
  backLabel?: string;
  /** The body shows a secret once; see above. `onSubmit` is not used. */
  oneTimeSecret?: boolean;
  /** Start with "I have copied it" ticked (for a gallery of states). */
  defaultAcknowledged?: boolean;
  /** Draw in place, not over the page (a gallery). */
  inline?: boolean;
}) {
  const t = useT();

  const close = () => onOpenChange(false);
  return (
    <Dialog
      open={open}
      modal={!inline}
      onOpenChange={(o) => {
        // A request in flight is not abandoned by Esc or a stray click.
        if (!o && submitting) return;
        onOpenChange(o);
      }}
    >
      <DialogContent
        inline={inline}
        closeLabel={t("ui.forms.dialog.close")}
        size={size}
        dismissible={!oneTimeSecret}
        className="flex flex-col"
        // No description: the dialog is described by nothing, rather than by
        // a hidden copy of its title that a screen reader would say twice.
        {...(description ? {} : { "aria-describedby": undefined })}
      >
        <DialogHeader className="text-left">
          <DialogTitle>{title}</DialogTitle>
          {description && <DialogDescription>{description}</DialogDescription>}
        </DialogHeader>
        <form
          className="flex min-h-0 flex-1 flex-col gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (oneTimeSecret || submitting || submitDisabled) return;
            onSubmit();
          }}
        >
          <fieldset disabled={submitting} className="m-0 min-w-0 flex-1 space-y-4 border-0 p-0">
            {children}
          </fieldset>
          {error && (
            <div role="alert">
              <Callout tone="danger">{error}</Callout>
            </div>
          )}
          {oneTimeSecret ? (
            <SecretFooter onClose={close} defaultAcknowledged={defaultAcknowledged} />
          ) : (
            <DialogFooter>
              <Button
                type="button"
                variant="ghost"
                disabled={submitting}
                onClick={close}
                className="sm:mr-auto"
              >
                {cancelLabel ?? t("common.cancel")}
              </Button>
              {onBack && (
                <Button type="button" variant="outline" disabled={submitting} onClick={onBack}>
                  {backLabel ?? t("ui.forms.dialog.back")}
                </Button>
              )}
              <Button
                type="submit"
                variant={danger ? "destructive" : "default"}
                loading={submitting}
                disabled={submitDisabled}
              >
                {submitLabel}
              </Button>
            </DialogFooter>
          )}
        </form>
      </DialogContent>
    </Dialog>
  );
}
