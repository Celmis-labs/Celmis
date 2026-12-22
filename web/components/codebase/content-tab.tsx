"use client";

/**
 * What a pack holds, as one table: a row per file, skills first (a skill's
 * SKILL.md and the files that belong to it together), then API examples,
 * checklists, notes and other documents. A row opens the file in the reader.
 * A skill's rows carry "Copy agent call".
 */

import { useMemo, useState } from "react";
import { UploadIcon } from "lucide-react";
import { toast } from "sonner";

import type { PackDetail, PackItemRow } from "@/lib/api";
import { formatBytes, groupItems, KIND_ORDER } from "@/lib/codebase";
import { copyText } from "@/lib/copy";
import { useT } from "@/lib/i18n";
import { Tag } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DataTable, type DataTableColumn, type RowMenuItem } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { FilterBar } from "@/components/ui/filter-bar";

/** Past this many files a filter box and the groups are worth their room. */
const FILTER_FROM = 8;

const KNOWN_KINDS: readonly string[] = KIND_ORDER;

export function ContentTab({
  pack,
  onOpen,
  onUpload,
}: {
  pack: PackDetail;
  onOpen: (itemId: string) => void;
  /** Present for maintainers: the empty state offers the first upload. */
  onUpload?: () => void;
}) {
  const t = useT();
  const [filter, setFilter] = useState("");

  const needle = filter.trim().toLowerCase();
  const rows: PackItemRow[] = useMemo(() => {
    const items = needle
      ? pack.items.filter((i) => `${i.path} ${i.name} ${i.description}`.toLowerCase().includes(needle))
      : pack.items;
    const { skills, others } = groupItems(items);
    return [...skills.flatMap((g) => g.items), ...others.flatMap((g) => g.items)];
  }, [pack.items, needle]);

  if (!pack.current_version || pack.items.length === 0) {
    return (
      <EmptyState
        variant="first-use"
        icon={UploadIcon}
        title={t("codebase.content.emptyTitle")}
        description={onUpload ? t("codebase.content.emptyMaintainer") : t("codebase.content.emptyReader")}
        action={onUpload && (
          <Button onClick={onUpload}><UploadIcon />{t("codebase.upload.open")}</Button>
        )}
      />
    );
  }

  const grouped = pack.items.length > FILTER_FROM;
  const kindLabel = (i: PackItemRow) => {
    const kind = i.kind === "file" ? "doc" : i.kind;
    return kind === "skill" || KNOWN_KINDS.includes(kind) ? t(`codebase.kind.${kind}`) : kind;
  };
  const kindPlural = (kind: string) => (KNOWN_KINDS.includes(kind) ? t(`codebase.kindPlural.${kind}`) : kind);

  const columns: DataTableColumn<PackItemRow>[] = [
    { id: "file", header: t("codebase.col.file"), cell: (i) => i.path, mono: true, priority: 1, className: "min-w-[12rem]" },
    { id: "kind", header: t("codebase.col.kind"), cell: (i) => <Tag>{kindLabel(i)}</Tag>, priority: 3, className: "w-36", cards: "hide" },
    {
      id: "summary", header: t("codebase.col.summary"), priority: 4, cards: "hide",
      cell: (i) => <span className="block max-w-[28rem] truncate text-[var(--color-muted-foreground)]">{i.description}</span>,
    },
    { id: "size", header: t("codebase.col.size"), cell: (i) => formatBytes(i.size_bytes), numeric: true, priority: 2, className: "w-24" },
  ];

  const menu = (i: PackItemRow): RowMenuItem[] => {
    const items: RowMenuItem[] = [{ id: "open", label: t("codebase.content.open"), onSelect: () => onOpen(i.id) }];
    if (i.kind === "skill" && i.skill) {
      items.push({
        id: "call",
        label: t("codebase.content.copyCall"),
        onSelect: () => {
          void copyText(`skills name="${pack.slug}/${i.skill}"`).then((ok) =>
            ok ? toast.success(t("codebase.copied")) : toast.error(t("codebase.copyFailed")));
        },
      });
    }
    return items;
  };

  return (
    <div className="space-y-3">
      {grouped && (
        <FilterBar search={{ value: filter, onChange: setFilter, placeholder: t("codebase.content.filter"), label: t("codebase.content.filter") }} />
      )}
      <DataTable<PackItemRow>
        label={t("codebase.pack.tab.content")}
        columns={columns}
        rows={rows}
        rowId={(i) => i.id}
        rowLabel={(i) => i.path}
        onOpen={(i) => onOpen(i.id)}
        rowMenu={menu}
        groupBy={grouped && !needle ? (i) => (i.skill ? `skill:${i.skill}` : `kind:${i.kind === "skill" || i.kind === "file" ? "doc" : i.kind}`) : undefined}
        groupLabel={(key, list) => (
          <span>
            {key.startsWith("skill:")
              ? <span className="font-mono">{key.slice(6)}</span>
              : kindPlural(key.slice(5))}
            {" "}<span className="text-[var(--color-muted-foreground)]">({list.length})</span>
          </span>
        )}
        filtered={needle.length > 0}
        filteredEmpty={<EmptyState variant="compact" title={t("codebase.content.noMatch")} onClearFilters={() => setFilter("")} />}
      />
    </div>
  );
}
