"use client";

import * as React from "react";
import { ChevronRightIcon } from "lucide-react";

import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export type TokenScope = {
  /** The permission as the provider names it ("repo:status"). */
  scope: string;
  required: boolean;
  /** What Celmis uses it for. */
  purpose: string;
};

/**
 * The permissions a token needs, as a table behind a disclosure, closed by
 * default: Setup and Connections show the same list from one source. The
 * scope is in mono, "Required" or "Optional" is a word (not a colour), and the
 * purpose says what would stop working without it.
 */
export function TokenScopes({
  scopes, title, defaultOpen = false, className,
}: {
  scopes: TokenScope[];
  /** The disclosure's label: "Permissions this token needs". */
  title: string;
  defaultOpen?: boolean;
  className?: string;
}) {
  const t = useT();
  const [open, setOpen] = React.useState(defaultOpen);
  const panel = React.useId();
  const required = scopes.filter((s) => s.required).length;
  return (
    <div className={cn("rounded-lg border border-[var(--color-border)] bg-[var(--color-card)]", className)}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panel}
        onClick={() => setOpen((o) => !o)}
        className="flex min-h-11 w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-sm font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] sm:min-h-10"
      >
        <ChevronRightIcon
          aria-hidden
          className={cn("size-4 shrink-0 text-[var(--color-muted-foreground)] transition-transform duration-150 motion-reduce:transition-none", open && "rotate-90")}
        />
        <span className="min-w-0 flex-1">{title}</span>
        <span className="shrink-0 text-xs font-normal text-[var(--color-muted-foreground)]">
          {t("ui.forms.scopes.count", { required, optional: scopes.length - required })}
        </span>
      </button>
      <div id={panel} hidden={!open} className="border-t border-[var(--color-border)] px-1 pb-1">
        <Table>
          <THead>
            <TR>
              <TH scope="col">{t("ui.forms.scopes.permission")}</TH>
              <TH scope="col">{t("ui.forms.scopes.needed")}</TH>
              <TH scope="col">{t("ui.forms.scopes.purpose")}</TH>
            </TR>
          </THead>
          <TBody>
            {scopes.map((s) => (
              <TR key={s.scope}>
                <TD className="font-mono text-xs break-all">{s.scope}</TD>
                <TD className="whitespace-nowrap">
                  <span className={cn("text-xs", s.required ? "font-semibold" : "text-[var(--color-muted-foreground)]")}>
                    {s.required ? t("ui.forms.scopes.required") : t("ui.forms.scopes.optional")}
                  </span>
                </TD>
                <TD className="min-w-48 text-[var(--color-muted-foreground)]">{s.purpose}</TD>
              </TR>
            ))}
          </TBody>
        </Table>
      </div>
    </div>
  );
}
