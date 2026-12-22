"use client";

// Page-local until the shared DataTable (F2) lands; replace then.

import Link from "next/link";
import { useRouter } from "next/navigation";
import { MoreHorizontalIcon, TrashIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { StatusPill } from "@/components/ui/status";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useFormatWhen } from "./format-when";
import { useT } from "@/lib/i18n";
import type { ProjectOut } from "@/lib/api";

/** Projects as one table: name, repositories, documentation, chats, updated, row menu. */
export function ProjectsTable({
  projects, docsReady, onDelete,
}: {
  projects: ProjectOut[];
  /** True when the repository has generated documentation; undefined while unknown. */
  docsReady: (slug: string) => boolean | undefined;
  onDelete: (p: ProjectOut) => void;
}) {
  const t = useT();
  const formatDateTime = useFormatWhen();
  const router = useRouter();
  return (
    <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-card)]">
      <Table>
        <THead>
          <TR>
            <TH scope="col" className="px-4">{t("projects.ask.colName")}</TH>
            <TH scope="col" className="hidden md:table-cell">{t("projects.ask.colRepos")}</TH>
            <TH scope="col" className="hidden md:table-cell">{t("projects.ask.colDocs")}</TH>
            <TH scope="col" className="hidden md:table-cell">{t("projects.ask.colChats")}</TH>
            <TH scope="col" className="hidden lg:table-cell">{t("projects.ask.colUpdated")}</TH>
            <TH scope="col" className="w-12 px-4"><span className="sr-only">{t("projects.ask.rowActions")}</span></TH>
          </TR>
        </THead>
        <TBody>
          {projects.map((p) => {
            const known = p.repos.filter((r) => docsReady(r.repo_slug) !== undefined);
            const ready = known.filter((r) => docsReady(r.repo_slug)).length;
            const total = p.repos.length;
            const allReady = total > 0 && ready === total;
            const docsLabel = t("projects.ask.docsOf", { ready, total });
            return (
              <TR
                key={p.id}
                className="h-14 cursor-pointer md:h-12"
                onClick={() => router.push(`/projects/${p.id}`)}
              >
                <TD className="px-4 align-middle">
                  <Link
                    href={`/projects/${p.id}`}
                    onClick={(e) => e.stopPropagation()}
                    className="block truncate text-sm font-medium text-[var(--color-foreground)] hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] rounded-sm"
                  >
                    {p.name}
                  </Link>
                  {/* Second line on a phone, where the columns are dropped. */}
                  <span className="block truncate text-xs text-[var(--color-muted-foreground)] md:hidden">
                    {t("projects.ask.rowMeta", { repos: total, docs: docsLabel, chats: p.chats_count })}
                  </span>
                  {p.description && (
                    <span className="hidden truncate text-xs text-[var(--color-muted-foreground)] md:block md:max-w-md">
                      {p.description}
                    </span>
                  )}
                </TD>
                <TD className="hidden align-middle tabular-nums md:table-cell">{total}</TD>
                <TD className="hidden align-middle md:table-cell">
                  {total === 0 ? (
                    <span className="text-[var(--color-muted-foreground)]">—</span>
                  ) : (
                    <StatusPill status={allReady ? "success" : "partial"} label={docsLabel} />
                  )}
                </TD>
                <TD className="hidden align-middle tabular-nums md:table-cell">{p.chats_count}</TD>
                <TD className="hidden align-middle text-[var(--color-muted-foreground)] lg:table-cell">
                  {formatDateTime(p.updated_at)}
                </TD>
                <TD className="px-4 text-right align-middle" onClick={(e) => e.stopPropagation()}>
                  <DropdownMenu modal={false}>
                    <DropdownMenuTrigger asChild>
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        aria-label={t("projects.ask.rowActionsFor", { name: p.name })}
                      >
                        <MoreHorizontalIcon aria-hidden />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      <DropdownMenuItem
                        className="gap-2 text-[var(--color-destructive)] focus:text-[var(--color-destructive)]"
                        onSelect={() => onDelete(p)}
                      >
                        <TrashIcon aria-hidden className="size-4" />
                        {t("common.delete")}
                      </DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
                </TD>
              </TR>
            );
          })}
        </TBody>
      </Table>
    </div>
  );
}
