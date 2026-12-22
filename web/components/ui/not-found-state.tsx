"use client";

import Link from "next/link";
import { useId } from "react";
import { SearchXIcon } from "lucide-react";

import { buttonVariants } from "@/components/ui/button";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * "This <object> does not exist or you cannot see it." One sentence for both
 * cases on purpose: telling them apart would tell a stranger which ids exist.
 *
 * Render it in the region the object would have filled, under the page
 * header. `object` is the noun in the interface language ("repository"); the
 * link goes back to the list.
 */
export function NotFoundState({
  object,
  backHref = "/dashboard",
  backLabel,
  titleAs: Title = "h2",
  className,
}: {
  /** The thing that was not found, as a translated noun. */
  object?: string;
  backHref?: string;
  /** Label of the link back to the list. Default: "Go to Overview". */
  backLabel?: string;
  /** "h1" when this is the whole page (an unknown address), not a region
   *  under a page header that already has the h1. */
  titleAs?: "h1" | "h2";
  className?: string;
}) {
  const t = useT();
  const titleId = useId();
  return (
    <section
      aria-labelledby={titleId}
      data-state="not-found"
      className={cn("mx-auto flex w-full max-w-[420px] flex-col items-center gap-3 px-4 py-12 text-center", className)}
    >
      <span className="grid size-11 place-items-center rounded-xl border border-[var(--color-border)] bg-[var(--color-muted)] text-[var(--color-subtle-foreground)]">
        <SearchXIcon aria-hidden className="size-5" />
      </span>
      <div className="space-y-1.5">
        <Title id={titleId} className="text-base font-semibold tracking-tight text-[var(--color-foreground)]">
          {t("ui.frame.notFound.title")}
        </Title>
        <p className="text-sm leading-relaxed text-[var(--color-muted-foreground)]">
          {object ? t("ui.frame.notFound.body", { object }) : t("ui.frame.notFound.bodyGeneric")}
        </p>
      </div>
      <Link href={backHref} className={cn(buttonVariants({ variant: "outline" }), "mt-1")}>
        {backLabel ?? t("ui.frame.locked.back")}
      </Link>
    </section>
  );
}
