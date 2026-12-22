"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { RefreshCwIcon, SearchIcon } from "lucide-react";

import { modelsApi, type ModelInfo } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";

import { isSlashShortcut } from "./a11y-keys";

const PAGE = 50;
const ALL = "__all__";

const money = (v: number) => `$${v.toFixed(2)}`;

export function CatalogueTab({ isAdmin }: { isAdmin: boolean }) {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  const [search, setSearch] = useState("");
  const [provider, setProvider] = useState(ALL);
  const [showAll, setShowAll] = useState(false);
  const [limit, setLimit] = useState(PAGE);
  const searchRef = useRef<HTMLInputElement>(null);

  // `/` focuses the search, as on every list page. The tab is only mounted
  // while it is the open one, so the key belongs to it while it exists.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target instanceof HTMLElement ? e.target : null;
      if (!isSlashShortcut(e, el ? { tag: el.tagName, editable: el.isContentEditable } : null)) return;
      // A dialog or menu on top owns the keyboard.
      if (document.querySelector('[role="dialog"], [role="menu"]')) return;
      e.preventDefault();
      searchRef.current?.focus();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const catalog = useQuery({
    queryKey: ["models", "available", showAll ? "all" : "connected"],
    queryFn: () => modelsApi.available(token!, { allProviders: showAll }),
    enabled: !!token,
  });

  const refresh = useMutation({
    mutationFn: () => modelsApi.refreshPricing(token!),
    onSuccess: (r) => {
      toast.success(t("settings.models.overlayRefreshed", { count: r.overlay_entries }));
      qc.invalidateQueries({ queryKey: ["models"] });
    },
    onError: (e) => toast.error(t("settings.models.refreshFailed", { error: (e as Error).message })),
  });

  const providers = useMemo(
    () => Array.from(new Set((catalog.data?.models ?? []).map((m) => m.provider))).sort(),
    [catalog.data],
  );
  const filtered = useMemo(() => {
    const q = search.toLowerCase().trim();
    return (catalog.data?.models ?? []).filter((m) =>
      (provider === ALL || m.provider === provider) && (
        !q
        || m.id.toLowerCase().includes(q)
        || m.provider.toLowerCase().includes(q)
        || (m.recommended_for ?? "").toLowerCase().includes(q)
      ));
  }, [catalog.data, search, provider]);
  const shown = filtered.slice(0, limit);

  const note = (m: ModelInfo) => (
    <span className="flex flex-wrap items-center gap-1">
      {m.recommended_for && <Badge variant="outline">{m.recommended_for}</Badge>}
      {!m.available && <Badge variant="outline">{t("settings.models.noKey")}</Badge>}
    </span>
  );
  const context = (m: ModelInfo) =>
    m.max_context ? t("settings.models.contextK", { k: (m.max_context / 1000).toFixed(0) }) : "—";

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <h2 className="text-lg font-semibold tracking-tight">{t("settings.llm.hub.catalogue.title")}</h2>
          <p className="text-sm text-[var(--color-muted-foreground)]">
            {catalog.data
              ? t("settings.llm.hub.catalogue.count", { shown: filtered.length, providers: providers.length })
              : t("settings.models.loadingCatalog")}
            {catalog.data?.pricing_last_refreshed && (
              <> · {t("settings.models.lastRefreshed", {
                date: new Date(catalog.data.pricing_last_refreshed).toLocaleString(),
              })}</>
            )}
          </p>
        </div>
        <Button variant="outline" loading={refresh.isPending} onClick={() => refresh.mutate()}>
          <RefreshCwIcon />
          {refresh.isPending ? t("settings.models.refreshing") : t("settings.models.refreshPricing")}
        </Button>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <div className="relative min-w-0 flex-1 basis-56">
          <SearchIcon aria-hidden className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-[var(--color-muted-foreground)]" />
          <Input
            ref={searchRef}
            className="pl-9" type="search"
            aria-label={t("settings.llm.hub.catalogue.searchPlaceholder")}
            aria-keyshortcuts="/"
            placeholder={t("settings.llm.hub.catalogue.searchPlaceholder")}
            value={search}
            onChange={(e) => { setSearch(e.target.value); setLimit(PAGE); }}
          />
        </div>
        <Label htmlFor="catalogue-provider" className="sr-only">
          {t("settings.llm.hub.catalogue.provider")}
        </Label>
        <Select
          id="catalogue-provider"
          className="w-full sm:w-52"
          value={provider}
          onChange={(v) => { setProvider(v); setLimit(PAGE); }}
          options={[
            { value: ALL, label: t("settings.llm.hub.catalogue.allProviders") },
            ...providers.map((p) => ({ value: p, label: p })),
          ]}
        />
        <label className="flex items-center gap-2 text-sm">
          <Switch
            checked={showAll}
            onCheckedChange={(v) => { setShowAll(v); setProvider(ALL); setLimit(PAGE); }}
            aria-label={t("settings.models.showAllProviders")}
          />
          {t("settings.models.showAllProviders")}
        </label>
      </div>

      {/* How many models the search and filters leave, said once they settle
          on a number; the visible count above also carries the refresh date. */}
      <p role="status" className="sr-only">
        {catalog.data
          ? catalog.data.models.length > 0 && filtered.length === 0
            ? t("settings.models.noModelsMatch", { query: search })
            : t("settings.llm.hub.catalogue.count", { shown: filtered.length, providers: providers.length })
          : ""}
      </p>

      {catalog.isError && (
        <Callout tone="danger">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{t("common.loadError")}: {(catalog.error as Error).message}</span>
            <Button size="sm" variant="outline" onClick={() => catalog.refetch()}>{t("common.retry")}</Button>
          </div>
        </Callout>
      )}
      {catalog.isPending && !catalog.isError && <SkeletonRows rows={8} />}

      {catalog.data && catalog.data.models.length === 0 && (
        <div className="rounded-lg border border-dashed border-[var(--color-border-strong)]">
          <EmptyState
            title={t("settings.llm.hub.catalogue.emptyTitle")}
            description={isAdmin ? t("settings.llm.hub.catalogue.emptyBody") : undefined}
          />
        </div>
      )}
      {catalog.data && catalog.data.models.length > 0 && filtered.length === 0 && (
        <p className="text-sm text-[var(--color-muted-foreground)]">
          {t("settings.models.noModelsMatch", { query: search })}
        </p>
      )}

      {shown.length > 0 && (
        <>
          <div className="hidden rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] md:block">
            <Table>
              <THead>
                <TR>
                  <TH>{t("settings.llm.hub.catalogue.col.model")}</TH>
                  <TH>{t("settings.llm.hub.catalogue.col.provider")}</TH>
                  <TH className="text-right">{t("settings.llm.hub.catalogue.col.input")}</TH>
                  <TH className="text-right">{t("settings.llm.hub.catalogue.col.output")}</TH>
                  <TH className="text-right">{t("settings.llm.hub.catalogue.col.context")}</TH>
                  <TH>{t("settings.llm.hub.catalogue.col.note")}</TH>
                </TR>
              </THead>
              <TBody>
                {shown.map((m) => (
                  <TR key={`${m.provider}/${m.id}`} className={m.available ? undefined : "text-[var(--color-muted-foreground)]"}>
                    <TD className="break-all font-mono">{m.id}</TD>
                    <TD>{m.provider}</TD>
                    <TD className="text-right tabular-nums">{money(m.input_per_m)}</TD>
                    <TD className="text-right tabular-nums">{money(m.output_per_m)}</TD>
                    <TD className="text-right tabular-nums">{context(m)}</TD>
                    <TD>{note(m)}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </div>
          <ul className="divide-y divide-[var(--color-border)] rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] md:hidden">
            {shown.map((m) => (
              <li key={`${m.provider}/${m.id}`} className="space-y-1 px-3 py-2.5">
                <div className="break-all font-mono text-dense">{m.id}</div>
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[var(--color-muted-foreground)]">
                  <span>{m.provider}</span>
                  <span>· {money(m.input_per_m)} / {money(m.output_per_m)}</span>
                  <span>· {context(m)}</span>
                  {note(m)}
                </div>
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-[var(--color-muted-foreground)]">
            <span>{t("settings.llm.hub.catalogue.showing", { shown: shown.length, total: filtered.length })}</span>
            {filtered.length > shown.length && (
              <Button variant="outline" onClick={() => setLimit((l) => l + PAGE)}>
                {t("settings.llm.hub.catalogue.showMore", { count: Math.min(PAGE, filtered.length - shown.length) })}
              </Button>
            )}
          </div>
        </>
      )}
    </div>
  );
}
