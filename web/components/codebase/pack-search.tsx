"use client";

/**
 * The Packs scope of the Search page: what it asks the server, how a hit is
 * drawn as a row, and what its preview shows.
 *
 * It searches exactly the packs this person may see, the same ones an agent
 * connected with their token sees. The `where` filter is the front-matter
 * mini language (`status=verified lang=uk`) typed as before; the server reads
 * it, this only passes it on.
 */

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { PlugIcon } from "lucide-react";

import { codebaseApi, type PackSearchHit } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { CodeViewer } from "@/components/code-viewer";
import { Tag } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import type { DataTableColumn } from "@/components/ui/data-table";
import { Input } from "@/components/ui/input";
import { KeyValueList } from "@/components/ui/key-value";

/** The sentence shown while the box holds less than the two characters a search needs. */
export const MIN_QUERY_HINT_KEY = "codebase.search.hint";
export const WHERE_MAX = 300;
export const PACK_QUERY_MAX = 300;

/** The pack hits for a query already known to be long enough; `enabled` is false until then. */
export function usePackHits(query: string, where: string, enabled: boolean) {
  const token = useToken();
  return useQuery({
    queryKey: ["codebase", "search", query, where.trim()],
    queryFn: () => codebaseApi.search(token!, query.slice(0, PACK_QUERY_MAX), 20, where.trim()),
    enabled: !!token && enabled && query.length > 0,
  });
}

export const packHitId = (hit: PackSearchHit) => `p:${hit.item_id}`;
export const packHitPath = (hit: PackSearchHit) => `${hit.pack_slug}/${hit.path}`;

/** The mono "key=value" box that narrows a pack search by front matter. */
export function PackWhereField({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const t = useT();
  return (
    <Input
      value={value}
      maxLength={WHERE_MAX}
      onChange={(e) => onChange(e.target.value)}
      placeholder={t("codebase.search.wherePlaceholder")}
      aria-label={t("codebase.search.where")}
      className="font-mono text-xs md:max-w-xs"
    />
  );
}

export function packHitColumns(t: ReturnType<typeof useT>, labels: { name: string; kind: string; file: string }): DataTableColumn<PackSearchHit>[] {
  return [
    { id: "name", header: labels.name, cell: (h) => h.name, priority: 1, className: "min-w-[10rem]" },
    { id: "kind", header: labels.kind, cell: (h) => <Tag>{t(`codebase.kind.${h.kind}`)}</Tag>, priority: 2, cards: "hide", className: "w-32" },
    { id: "file", header: labels.file, cell: (h) => h.path, mono: true, priority: 3 },
  ];
}

/** The search was cut short by the server: some pack files could not be read. */
export function PackTruncatedNotice() {
  const t = useT();
  return <Callout tone="warning">{t("codebase.search.truncated")}</Callout>;
}

/** The body of the preview of one pack hit. */
export function PackHitPreview({ hit }: { hit: PackSearchHit }) {
  const t = useT();
  return (
    <div className="space-y-4">
      <KeyValueList
        items={[
          { key: t("codebase.pack.title"), value: hit.pack_title },
          { key: t("codebase.col.file"), value: packHitPath(hit), mono: true, copy: true },
          { key: t("codebase.col.kind"), value: t(`codebase.kind.${hit.kind}`) },
        ]}
      />
      {hit.snippet && <CodeViewer code={hit.snippet} path={hit.path} wrap maxHeightClass="max-h-72" />}
    </div>
  );
}

/** The footer of the preview: the one action, opening the file in its pack. */
export function PackHitOpen({ hit }: { hit: PackSearchHit }) {
  const t = useT();
  return (
    <Link
      href={`/codebase/packs/${hit.pack_id}?item=${encodeURIComponent(hit.item_id)}`}
      className={buttonVariants({ variant: "default" })}
    >
      {t("codebase.search.openInPack")}
    </Link>
  );
}

/** A line under the results: how to get the packs into an editor. */
export function ConnectAgentHint() {
  const t = useT();
  return (
    <p className="flex items-start gap-1.5 text-xs text-[var(--color-muted-foreground)]">
      <PlugIcon aria-hidden className="mt-0.5 size-3.5 shrink-0" />
      <span>
        {t("codebase.brief.connectHint")}{" "}
        <Link href="/settings/mcp" className="underline">{t("codebase.brief.connectLink")}</Link>
      </span>
    </p>
  );
}
