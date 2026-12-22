"use client";

import Link from "next/link";
import { useId } from "react";
import { LockIcon } from "lucide-react";

import { buttonVariants } from "@/components/ui/button";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * A page the signed-in person may not open. It replaces the page's content,
 * never its header: render it under the `PageHeader`, so the person still sees
 * where they are.
 *
 * Two variants, one shape (a centred block, 420px at most, no card):
 *
 *   role    the page needs a role: says what the page is and which role opens
 *           it. `role` is the role in words ("a global administrator").
 *   module  the module is not part of the licence: says what the module does.
 *
 * The lock is in the muted text colour. Amber means "a warning", and a locked
 * page is not one; it is how the product is set up.
 *
 * One way back, always: a link, default the Overview.
 */
export function LockedState({
  variant = "role",
  title,
  description,
  role,
  moduleName,
  backHref = "/dashboard",
  backLabel,
  action,
  reason: reasonOverride,
  className,
}: {
  variant?: "role" | "module";
  /** What the page is, e.g. "Server logs". Falls back to a generic line. */
  title?: string;
  /** What the page or module does, one sentence. */
  description?: React.ReactNode;
  /** `role` variant: the role that opens it, in words, e.g. "global administrators". */
  role?: string;
  /** `module` variant: the module's name. */
  moduleName?: string;
  backHref?: string;
  /** Label of the way back. Default: "Go to Overview". */
  backLabel?: string;
  /** Something to do about it instead of, or beside, the way back
   *  (e.g. a link to the licence page). */
  action?: React.ReactNode;
  /** Replaces the generic line that says whom to ask: a page's own words for
   *  it, or what to do for the person who is the one to ask (the
   *  installation's administrator, told where to add a licence). */
  reason?: React.ReactNode;
  className?: string;
}) {
  const t = useT();
  const titleId = useId();
  const isModule = variant === "module";

  const heading = isModule
    ? t("ui.frame.locked.moduleTitle", { module: moduleName ?? title ?? "" })
    : (title ?? t("ui.frame.locked.defaultTitle"));
  const reason = reasonOverride ?? (isModule
    ? t("ui.frame.locked.moduleReason")
    : role
      ? t("ui.frame.locked.roleOnly", { role })
      : t("ui.frame.locked.askAdmin"));

  return (
    <section
      aria-labelledby={titleId}
      data-state="locked"
      data-variant={variant}
      className={cn("mx-auto flex w-full max-w-[420px] flex-col items-center gap-3 px-4 py-12 text-center", className)}
    >
      <span className="grid size-11 place-items-center rounded-xl border border-[var(--color-border)] bg-[var(--color-muted)] text-[var(--color-subtle-foreground)]">
        <LockIcon aria-hidden className="size-5" />
      </span>
      <div className="space-y-1.5">
        <h2 id={titleId} className="text-base font-semibold tracking-tight text-[var(--color-foreground)]">
          {heading}
        </h2>
        {description && (
          <p className="text-sm leading-relaxed text-[var(--color-muted-foreground)]">{description}</p>
        )}
        <p className="text-sm leading-relaxed text-[var(--color-muted-foreground)]">{reason}</p>
      </div>
      <div className="mt-1 flex flex-wrap justify-center gap-2">
        {action}
        <Link href={backHref} className={buttonVariants({ variant: "outline" })}>
          {backLabel ?? t("ui.frame.locked.back")}
        </Link>
      </div>
    </section>
  );
}
