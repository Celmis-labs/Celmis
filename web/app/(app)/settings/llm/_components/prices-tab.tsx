"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { CoinsIcon, PencilIcon, RefreshCwIcon, TriangleAlertIcon } from "lucide-react";

import {
  llmApi, type LLMConfig, type ModelPriceRow, type ModelPriceSource, type ModelPricesUpdate,
} from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";

import { SaveBar } from "./save-bar";

const MAX_PER_MTOK = 1000;

type Draft = { input: string; output: string; remove: boolean; orig: { input: string; output: string } };

const SOURCE_VARIANT: Record<ModelPriceSource, "brand" | "outline" | "default" | "warning"> = {
  manual: "brand",
  proxy: "outline",
  litellm: "default",
  unknown: "warning",
};

function fmt(v: number | null): string {
  if (v === null || v === undefined) return "—";
  return `$${Number(v.toFixed(6))}`;
}

/** A typed value as a price, or null when it is not one. */
function parsePrice(raw: string): number | null {
  const s = raw.trim().replace(",", ".");
  if (!s) return null;
  const n = Number(s);
  return Number.isFinite(n) && n >= 0 && n <= MAX_PER_MTOK ? n : null;
}

/** An opened editor is a change only when it differs from what is saved: an
 *  empty one, or a manual price opened and left as it is, is not. */
const isChange = (d: Draft) =>
  d.remove || d.input.trim() !== d.orig.input || d.output.trim() !== d.orig.output;
const isValid = (d: Draft) => d.remove || (parsePrice(d.input) !== null && parsePrice(d.output) !== null);

/** An alias as a piece of an element id (no spaces: ids are listed in aria-describedby). */
const idPart = (alias: string) => alias.replace(/\s+/g, "_");

/** The one of a model's two copies (table from 768px, list below) that is on screen. */
function visible(selector: string): HTMLElement | undefined {
  return Array.from(document.querySelectorAll<HTMLElement>(selector))
    .find((el) => el.getClientRects().length > 0);
}

export function PricesTab({
  config, isAdmin, onGoProviders, onDirtyChange, active = true,
}: {
  config: LLMConfig; isAdmin: boolean; onGoProviders: () => void; active?: boolean;
  /** Tells the page how many prices are edited and unsaved (the tab shows a dot). */
  onDirtyChange?: (count: number) => void;
}) {
  const token = useToken();
  const t = useT();
  const qc = useQueryClient();
  const connected = Boolean(config.litellm?.connected);
  const fingerprint = config.litellm?.fingerprint ?? "";
  const queryKey = ["litellm-prices", fingerprint];
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  // Opening an editor removes the Edit button that was pressed, and Cancel
  // removes the editor: focus goes to what took their place.
  const focusNext = useRef<{ alias: string; to: "input" | "edit" } | null>(null);
  useEffect(() => {
    const f = focusNext.current;
    if (!f) return;
    focusNext.current = null;
    const attr = f.to === "input" ? "data-price-input" : "data-price-edit";
    visible(`[${attr}="${CSS.escape(f.alias)}"]`)?.focus();
  });

  const prices = useQuery({
    queryKey,
    queryFn: () => llmApi.litellmPrices(token!),
    enabled: !!token && connected,
    staleTime: 60_000,
  });

  const save = useMutation({
    mutationFn: (body: ModelPricesUpdate) => llmApi.saveLitellmPrices(token!, body),
    onSuccess: (data) => {
      qc.setQueryData(queryKey, data);
      setDrafts({});
      toast.success(t("llm.litellm.prices.saved"));
    },
    onError: (e) => toast.error(t("settings.llm.error", { message: (e as Error).message })),
  });

  const refresh = useMutation({
    mutationFn: () => llmApi.litellmPrices(token!, true),
    onSuccess: (data) => qc.setQueryData(queryKey, data),
    onError: (e) => toast.error(t("llm.litellm.prices.loadError", { message: (e as Error).message })),
  });

  const changed = useMemo(
    () => Object.entries(drafts).filter(([, d]) => isChange(d)),
    [drafts],
  );
  const allValid = changed.every(([, d]) => isValid(d));
  const canSave = changed.length > 0 && allValid && !save.isPending;

  const doSave = () => {
    if (!canSave) return;
    const body: ModelPricesUpdate = { prices: {} };
    for (const [alias, d] of changed) {
      body.prices[alias] = d.remove
        ? null
        : { input_per_mtok: parsePrice(d.input)!, output_per_mtok: parsePrice(d.output)! };
    }
    save.mutate(body);
  };

  // ⌘S / Ctrl+S saves the tab while it has changes.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (active && (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s" && changed.length > 0) {
        e.preventDefault();
        doSave();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const changedCount = changed.length;
  useEffect(() => {
    onDirtyChange?.(changedCount);
    return () => onDirtyChange?.(0);
  }, [changedCount, onDirtyChange]);

  // Leaving the page with unsaved prices asks first.
  const dirty = changed.length > 0;
  useEffect(() => {
    if (!dirty) return;
    const onLeave = (e: BeforeUnloadEvent) => { e.preventDefault(); };
    window.addEventListener("beforeunload", onLeave);
    return () => window.removeEventListener("beforeunload", onLeave);
  }, [dirty]);

  if (!connected) {
    return (
      <div className="rounded-lg border border-dashed border-[var(--color-border-strong)]">
        <EmptyState
          icon={CoinsIcon}
          title={t("settings.llm.hub.prices.noProxyTitle")}
          description={t("settings.llm.hub.prices.noProxyBody")}
          action={<Button variant="outline" onClick={onGoProviders}>{t("settings.llm.hub.prices.goProviders")}</Button>}
        />
      </div>
    );
  }

  const data = prices.data;
  const canEdit = Boolean(data?.can_edit) && isAdmin;

  const openRow = (r: ModelPriceRow) => {
    if (!canEdit || r.stale) return;
    if (!drafts[r.alias]) focusNext.current = { alias: r.alias, to: "input" };
    setDrafts((d) => d[r.alias] ? d : ({
      ...d,
      [r.alias]: {
        input: r.manual ? String(r.manual.input_per_mtok) : "",
        output: r.manual ? String(r.manual.output_per_mtok) : "",
        remove: false,
        orig: {
          input: r.manual ? String(r.manual.input_per_mtok) : "",
          output: r.manual ? String(r.manual.output_per_mtok) : "",
        },
      },
    }));
  };
  const closeRow = (alias: string) => {
    focusNext.current = { alias, to: "edit" };
    setDrafts((d) => { const n = { ...d }; delete n[alias]; return n; });
  };
  const patchRow = (alias: string, patch: Partial<Draft>) =>
    setDrafts((d) => ({ ...d, [alias]: { ...d[alias], ...patch } }));

  const sourcePill = (r: ModelPriceRow) => r.price_source === "unknown" ? (
    <Badge variant="warning"><TriangleAlertIcon aria-hidden />{t("settings.llm.hub.prices.unknown")}</Badge>
  ) : (
    <Badge variant={SOURCE_VARIANT[r.price_source]}>{t(`llm.litellm.prices.source.${r.price_source}`)}</Badge>
  );

  // Rendered twice (table and list, one of them hidden), so ids carry `where`.
  const editor = (r: ModelPriceRow, d: Draft, where: "table" | "list") => {
    const invalid = isChange(d) && !isValid(d);
    const errorId = `price-${where}-${idPart(r.alias)}-error`;
    const removeId = `price-${where}-${idPart(r.alias)}-remove`;
    const describedBy = invalid ? errorId : undefined;
    return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <Input
          className="w-24 sm:h-8" inputMode="decimal"
          data-price-input={r.alias}
          aria-invalid={invalid && parsePrice(d.input) === null ? true : undefined}
          aria-describedby={describedBy}
          aria-label={t("llm.litellm.prices.inputLabel", { alias: r.alias })}
          placeholder={r.input_per_mtok !== null ? String(r.input_per_mtok) : t("llm.litellm.prices.col.input")}
          value={d.input} disabled={d.remove}
          onChange={(e) => patchRow(r.alias, { input: e.target.value })}
        />
        <Input
          className="w-24 sm:h-8" inputMode="decimal"
          aria-invalid={invalid && parsePrice(d.output) === null ? true : undefined}
          aria-describedby={describedBy}
          aria-label={t("llm.litellm.prices.outputLabel", { alias: r.alias })}
          placeholder={r.output_per_mtok !== null ? String(r.output_per_mtok) : t("llm.litellm.prices.col.output")}
          value={d.output} disabled={d.remove}
          onChange={(e) => patchRow(r.alias, { output: e.target.value })}
        />
        {r.manual && (
          <Button
            // The label says what pressing does next ("Reset" / "Keep"), so no
            // pressed state on top of it; the line below says what will happen.
            size="xs" variant={d.remove ? "secondary" : "ghost"}
            aria-describedby={d.remove ? removeId : undefined}
            title={t("llm.litellm.prices.resetHint")}
            onClick={() => patchRow(r.alias, { remove: !d.remove })}
          >
            {d.remove ? t("settings.llm.hub.prices.keepManual") : t("llm.litellm.prices.reset")}
          </Button>
        )}
        <Button size="xs" variant="ghost" onClick={() => closeRow(r.alias)}>{t("common.cancel")}</Button>
      </div>
      {invalid && (
        <div id={errorId} role="alert" className="text-2xs text-[var(--color-destructive)]">
          {t("llm.litellm.prices.invalid", { max: MAX_PER_MTOK })}
        </div>
      )}
      {d.remove && (
        <div id={removeId} className="text-2xs text-[var(--color-muted-foreground)]">{t("settings.llm.hub.prices.willRemove")}</div>
      )}
    </div>
    );
  };

  const rows = data?.prices ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <h2 className="text-lg font-semibold tracking-tight">{t("llm.litellm.prices.title")}</h2>
          <p className="max-w-2xl text-sm text-[var(--color-muted-foreground)]">
            {t("llm.litellm.prices.intro")}
          </p>
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("llm.litellm.prices.unit")}</p>
        </div>
        <Button
          variant="outline" loading={refresh.isPending}
          disabled={prices.isFetching && !refresh.isPending}
          title={t("llm.litellm.prices.refreshHint")}
          onClick={() => refresh.mutate()}
        >
          <RefreshCwIcon /> {t("settings.llm.hub.prices.refresh")}
        </Button>
      </div>

      {prices.isError && (
        <Callout tone="danger">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{t("llm.litellm.prices.loadError", { message: (prices.error as Error)?.message ?? "" })}</span>
            <Button size="sm" variant="outline" onClick={() => prices.refetch()}>
              {t("llm.litellm.prices.retry")}
            </Button>
          </div>
        </Callout>
      )}
      {!data && !prices.isError && <SkeletonRows rows={5} />}
      {data?.detail && <Callout tone="warning">{data.detail}</Callout>}

      {data && rows.length === 0 && (
        <p className="text-sm text-[var(--color-muted-foreground)]">{t("llm.litellm.prices.empty")}</p>
      )}

      {rows.length > 0 && (
        <>
          {/* From 768px: one table. */}
          <div className="hidden rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] md:block">
            <Table>
              <THead>
                <TR>
                  <TH>{t("llm.litellm.prices.col.alias")}</TH>
                  <TH>{t("llm.litellm.prices.col.mode")}</TH>
                  <TH>{t("llm.litellm.prices.col.underlying")}</TH>
                  <TH>{t("llm.litellm.prices.col.input")}</TH>
                  <TH>{t("llm.litellm.prices.col.output")}</TH>
                  <TH>{t("llm.litellm.prices.col.source")}</TH>
                  {canEdit && <TH><span className="sr-only">{t("settings.llm.hub.prices.edit")}</span></TH>}
                </TR>
              </THead>
              <TBody>
                {rows.map((r) => {
                  const d = drafts[r.alias];
                  return (
                    <TR
                      key={r.alias}
                      className={canEdit && !r.stale && !d ? "cursor-pointer" : undefined}
                      onClick={(e) => {
                        if ((e.target as HTMLElement).closest("button,input,a")) return;
                        openRow(r);
                      }}
                    >
                      <TD className="font-mono break-all">
                        {r.alias}
                        {r.stale && (
                          <div className="text-2xs text-[var(--color-muted-foreground)]">
                            {t("llm.litellm.prices.stale")}
                          </div>
                        )}
                      </TD>
                      <TD>{r.mode ?? "—"}</TD>
                      <TD className="font-mono break-all">{r.underlying ?? "—"}</TD>
                      {d ? (
                        <TD colSpan={2}>{editor(r, d, "table")}</TD>
                      ) : (
                        <>
                          <TD>{fmt(r.input_per_mtok)}</TD>
                          <TD>{fmt(r.output_per_mtok)}</TD>
                        </>
                      )}
                      <TD>{sourcePill(r)}</TD>
                      {canEdit && (
                        <TD className="text-right">
                          {!d && !r.stale && (
                            <Button
                              size="xs" variant="ghost"
                              data-price-edit={r.alias}
                              aria-label={t("settings.llm.hub.prices.editFor", { alias: r.alias })}
                              onClick={() => openRow(r)}
                            >
                              <PencilIcon /> {t("settings.llm.hub.prices.edit")}
                            </Button>
                          )}
                        </TD>
                      )}
                    </TR>
                  );
                })}
              </TBody>
            </Table>
          </div>

          {/* Below 768px: two lines per model. */}
          <ul className="divide-y divide-[var(--color-border)] rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] md:hidden">
            {rows.map((r) => {
              const d = drafts[r.alias];
              return (
                <li key={r.alias} className="space-y-1.5 px-3 py-3">
                  <div className="flex items-start justify-between gap-2">
                    <span className="min-w-0 break-all font-mono text-dense">{r.alias}</span>
                    {sourcePill(r)}
                  </div>
                  {d ? editor(r, d, "list") : (
                    <div className="flex items-center justify-between gap-2 text-xs text-[var(--color-muted-foreground)]">
                      <span>
                        {t("llm.litellm.prices.col.input")} {fmt(r.input_per_mtok)} · {t("llm.litellm.prices.col.output")} {fmt(r.output_per_mtok)}
                        {r.stale ? ` · ${t("llm.litellm.prices.stale")}` : ""}
                      </span>
                      {canEdit && !r.stale && (
                        <Button
                          size="xs" variant="outline"
                          data-price-edit={r.alias}
                          aria-label={t("settings.llm.hub.prices.editFor", { alias: r.alias })}
                          onClick={() => openRow(r)}
                        >
                          <PencilIcon /> {t("settings.llm.hub.prices.edit")}
                        </Button>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      )}

      {rows.some((r) => r.price_source === "unknown" && !r.stale) && (
        <p className="text-xs text-[var(--color-warning)]">{t("llm.litellm.prices.unknownHint")}</p>
      )}
      {data && (
        <p className="text-xs text-[var(--color-muted-foreground)]">
          {canEdit ? t("llm.litellm.prices.appliesForward") : t("llm.litellm.prices.readOnly")}
        </p>
      )}

      <SaveBar
        dirty={changed.length > 0}
        saving={save.isPending}
        canSave={canSave}
        count={changed.length}
        note={!allValid ? t("llm.litellm.prices.invalid", { max: MAX_PER_MTOK }) : undefined}
        onSave={doSave}
        onDiscard={() => setDrafts({})}
      />
    </div>
  );
}
