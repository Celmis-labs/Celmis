"use client";

import * as React from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { X } from "lucide-react";

import { focusReturnTarget, resolveOpener } from "@/components/ui/focus-return";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

const Dialog = DialogPrimitive.Root;
const DialogTrigger = DialogPrimitive.Trigger;
const DialogPortal = DialogPrimitive.Portal;
const DialogClose = DialogPrimitive.Close;

const DialogOverlay = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Overlay>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Overlay>
>(({ className, ...props }, ref) => (
  <DialogPrimitive.Overlay
    ref={ref}
    className={cn(
      "fixed inset-0 z-50 bg-[oklch(0.12_0.01_210/0.55)] backdrop-blur-[2px]",
      "data-[state=open]:animate-in data-[state=closed]:animate-out",
      "data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0",
      className,
    )}
    {...props}
  />
));
DialogOverlay.displayName = DialogPrimitive.Overlay.displayName;

/** `default` is the width every existing dialog has had (callers narrow or
 *  widen it with `className`). `sm` is the 480px dialog for a confirmation or
 *  a short form, `md` the 640px one for a form with steps; both fill the
 *  screen below 640px. */
export type DialogSize = "default" | "sm" | "md";

const SIZE_CLASS: Record<DialogSize, string> = {
  default: "",
  sm: "max-w-none sm:max-w-[480px]",
  md: "max-w-none sm:max-w-[640px]",
};

/** Below 640px a sized dialog is the whole screen, so a form has room and the
 *  footer sits where the thumb is. */
const FULL_SCREEN_CLASS =
  "left-0 top-0 h-dvh max-h-none -translate-x-0 -translate-y-0 border-0 sm:left-1/2 sm:top-1/2 sm:h-auto sm:max-h-[90dvh] sm:-translate-x-1/2 sm:-translate-y-1/2 sm:border";

const SURFACE_CLASS =
  "border border-[var(--color-border-strong)] bg-[var(--color-popover)] text-[var(--color-popover-foreground)] p-4 shadow-[var(--shadow-lg)] sm:rounded-xl sm:p-6";

type DialogContentProps = React.ComponentPropsWithoutRef<typeof DialogPrimitive.Content> & {
  size?: DialogSize;
  /** `false` for a dialog that must not be dismissed by accident (a secret
   *  shown once): Esc and a click outside do nothing and the corner X is not
   *  drawn. The dialog then needs its own way to close. */
  dismissible?: boolean;
  /** Draw in place instead of over the page: no portal, no overlay, no
   *  focus trap. For a gallery of dialog states; pair it with `modal={false}`
   *  on the Dialog. */
  inline?: boolean;
  /** Spoken name of the corner X; callers with a translation pass it. */
  closeLabel?: string;
};

/** Mounted inside the content, so it renders once per opening, before the
 *  dialog moves focus (an autoFocus child included): whatever has focus then
 *  is the opener. Render-phase read on purpose; the effect hands it up. */
function OpenerCapture({ onCapture }: { onCapture: (el: HTMLElement | null) => void }) {
  const [opener] = React.useState<HTMLElement | null>(() => {
    if (typeof document === "undefined") return null;
    const active = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    // Opened from a menu item: the menu's trigger is the opener (resolveOpener).
    return resolveOpener<HTMLElement>(
      active,
      (el) => el.closest('[role="menu"]')?.getAttribute("aria-labelledby") ?? null,
      (id) => document.getElementById(id),
    );
  });
  React.useEffect(() => {
    // Not cleared on unmount: Radix reads onCloseAutoFocus after the content
    // is gone. The next opening overwrites it.
    onCapture(opener);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return null;
}

const DialogContent = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Content>,
  DialogContentProps
>(({
  className, children, size = "default", dismissible = true, inline = false, closeLabel,
  onEscapeKeyDown, onPointerDownOutside, onInteractOutside, onOpenAutoFocus, onCloseAutoFocus, ...props
}, ref) => {
  const t = useT();
  const openerRef = React.useRef<HTMLElement | null>(null);
  const setOpener = React.useCallback((el: HTMLElement | null) => { openerRef.current = el; }, []);
  const content = (
    <DialogPrimitive.Content
      ref={ref}
      onEscapeKeyDown={(e) => {
        onEscapeKeyDown?.(e);
        if (!dismissible || inline) e.preventDefault();
      }}
      onPointerDownOutside={(e) => {
        onPointerDownOutside?.(e);
        if (!dismissible || inline) e.preventDefault();
      }}
      onInteractOutside={(e) => {
        onInteractOutside?.(e);
        if (!dismissible || inline) e.preventDefault();
      }}
      onOpenAutoFocus={(e) => {
        onOpenAutoFocus?.(e);
        if (inline) e.preventDefault();
      }}
      onCloseAutoFocus={(e) => {
        onCloseAutoFocus?.(e);
        if (e.defaultPrevented || inline) return;
        const target = focusReturnTarget(openerRef.current);
        if (target) {
          e.preventDefault();
          target.focus();
        }
      }}
      className={cn(
        inline
          ? "relative grid w-full max-w-lg gap-4"
          : "fixed left-1/2 top-1/2 z-50 grid w-full max-w-lg -translate-x-1/2 -translate-y-1/2 gap-4",
        // A tall dialog on a short screen used to run off both ends with no way
        // to reach the buttons: nothing capped its height and the page behind
        // it does not scroll while it is open. dvh, not vh, so the iOS URL bar
        // collapsing does not leave the footer under the fold.
        "max-h-[90dvh] overflow-y-auto overscroll-contain",
        // Full-bleed padding is wasted width at 390px.
        SURFACE_CLASS,
        !inline && [
          "data-[state=open]:animate-in data-[state=closed]:animate-out",
          "data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0",
          "data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95",
        ],
        SIZE_CLASS[size],
        size !== "default" && !inline && FULL_SCREEN_CLASS,
        className,
      )}
      {...props}
    >
      {!inline && <OpenerCapture onCapture={setOpener} />}
      {children}
      {dismissible && (
        <DialogPrimitive.Close className="absolute right-3 top-3 grid size-8 place-items-center rounded-md text-[var(--color-muted-foreground)] transition-colors hover:bg-[var(--color-accent)] hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]">
          <X aria-hidden className="h-4 w-4" />
          <span className="sr-only">{closeLabel ?? t("ui.forms.dialog.close")}</span>
        </DialogPrimitive.Close>
      )}
    </DialogPrimitive.Content>
  );
  if (inline) return content;
  return (
    <DialogPortal>
      <DialogOverlay />
      {content}
    </DialogPortal>
  );
});
DialogContent.displayName = DialogPrimitive.Content.displayName;

const DialogHeader = ({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) => (
  <div
    className={cn("flex flex-col space-y-1.5 text-center sm:text-left", className)}
    {...props}
  />
);
DialogHeader.displayName = "DialogHeader";

const DialogFooter = ({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) => (
  <div
    className={cn(
      "flex flex-col-reverse gap-2 sm:flex-row sm:justify-end",
      className,
    )}
    {...props}
  />
);
DialogFooter.displayName = "DialogFooter";

const DialogTitle = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Title>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Title>
>(({ className, ...props }, ref) => (
  <DialogPrimitive.Title
    ref={ref}
    className={cn("text-lg font-semibold leading-none tracking-tight", className)}
    {...props}
  />
));
DialogTitle.displayName = DialogPrimitive.Title.displayName;

const DialogDescription = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Description>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Description>
>(({ className, ...props }, ref) => (
  <DialogPrimitive.Description
    ref={ref}
    className={cn("text-sm leading-relaxed text-[var(--color-muted-foreground)]", className)}
    {...props}
  />
));
DialogDescription.displayName = DialogPrimitive.Description.displayName;

export {
  Dialog,
  DialogPortal,
  DialogOverlay,
  DialogTrigger,
  DialogClose,
  DialogContent,
  DialogHeader,
  DialogFooter,
  DialogTitle,
  DialogDescription,
};
