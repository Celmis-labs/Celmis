"use client";

/**
 * /admin/logs — live server log tail + one-shot state dump.
 *
 * The box is not always SSH-reachable, so this is how an operator (or the
 * person helping them) sees what the API is actually doing: the in-memory
 * ring buffer from src/ops/logbuf.py, plus a queue/audit/session snapshot.
 *
 * The tail fills the page (the Log and stream template): a toolbar, then the
 * viewer. The snapshot is a panel opened from the header, not a second card.
 */

import { useEffect, useMemo, useState } from "react";
import { useSession } from "next-auth/react";
import { useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { CopyIcon, PauseIcon, PlayIcon, StethoscopeIcon, WrapTextIcon } from "lucide-react";

import { opsApi } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { PageHeader, PageShell } from "@/components/page-shell";
import { SectionTabs } from "@/components/section-tabs";
import { LogViewer, type LogLine } from "@/components/log-viewer";
import { isPauseKey, linesToText, withStableIds } from "@/components/log-viewer-logic";
import { Button } from "@/components/ui/button";
import { CodeBlock } from "@/components/ui/code-block";
import { ErrorState } from "@/components/ui/error-state";
import { LockedState } from "@/components/ui/locked-state";
import { SearchField } from "@/components/ui/search-field";
import { Select } from "@/components/ui/select";
import { SidePanel } from "@/components/ui/side-panel";
import { StatusPill } from "@/components/ui/status";
import { copyText } from "@/components/ui/copy-text";
import { useDebounced } from "../_instance/use-debounced";

/** Elements that use Space themselves: it must not also pause the stream. */
const USES_SPACE =
  'input,textarea,select,button,a,summary,[contenteditable="true"],[role="button"],[role="combobox"],[role="menuitem"],[role="option"],[role="tab"],[role="switch"],[role="checkbox"],[role="radio"],[role="dialog"]';

export default function LogsPage() {
  const t = useT();
  const token = useToken();
  const { data: session } = useSession();
  const locked = Boolean(session) && !session?.isAdmin;

  const [level, setLevel] = useState("");
  const [typed, setTyped] = useState("");
  const contains = useDebounced(typed.trim(), 250);
  const [live, setLive] = useState(true);
  const [wrap, setWrap] = useState(true);
  const [snapshotOpen, setSnapshotOpen] = useState(false);

  const logs = useQuery({
    queryKey: ["ops", "logs", level, contains],
    queryFn: () => opsApi.logs(token!, { limit: 500, level: level || undefined,
                                          contains: contains || undefined }),
    enabled: !!token && !locked,
    refetchInterval: live ? 5000 : false,
    placeholderData: (prev) => prev,
  });

  const diag = useQuery({
    queryKey: ["ops", "diag"],
    queryFn: () => opsApi.diag(token!),
    enabled: !!token && !locked && snapshotOpen,
  });

  // Space pauses and resumes, unless it is meant for the control that has the focus.
  useEffect(() => {
    if (locked) return;
    const onKey = (e: KeyboardEvent) => {
      const el = e.target instanceof Element ? e.target : null;
      const targetUsesSpace = Boolean(el?.closest(USES_SPACE))
        || (el instanceof HTMLElement && el.isContentEditable);
      if (!isPauseKey({
        key: e.key, ctrlKey: e.ctrlKey, metaKey: e.metaKey, altKey: e.altKey, shiftKey: e.shiftKey,
        defaultPrevented: e.defaultPrevented, repeat: e.repeat, targetUsesSpace,
      })) return;
      e.preventDefault();
      setLive((v) => !v);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [locked]);

  const lines = useMemo<LogLine[]>(
    () => withStableIds((logs.data?.records ?? []).map((r) => ({
      ts: r.ts,
      level: r.level,
      source: r.logger,
      module: r.module,
      message: r.message,
      detail: r.exc,
    }))),
    [logs.data],
  );

  const copy = async (text: string) => {
    if (await copyText(text)) toast.success(t("admin.logs.copied"));
    else toast.error(t("ui.forms.code.failed"));
  };

  const header = (
    <PageHeader
      variant="current"
      title={t("admin.logs.title")}
      description={t("admin.logs.shortDescription")}
      tabs={<SectionTabs set="monitoring" />}
      status={locked ? undefined : (
        <StatusPill
          status={live ? "running" : "skipped"}
          icon
          label={live ? t("admin.logs.resume") : t("admin.logs.paused")}
        />
      )}
      secondary={locked ? undefined : [
        <Button key="snapshot" variant="outline" onClick={() => setSnapshotOpen(true)}>
          <StethoscopeIcon aria-hidden /> {t("admin.logs.diagTitle")}
        </Button>,
      ]}
    />
  );

  if (locked) {
    return (
      <PageShell width="wide">
        {header}
        <LockedState
          title={t("admin.logs.title")}
          description={t("admin.logs.lockedWhat")}
          role={t("ui.frame.locked.roleGlobalAdmin")}
        />
      </PageShell>
    );
  }

  return (
    <PageShell width="wide">
      {header}

      <div className="flex h-[calc(100dvh-17rem)] min-h-[24rem] flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <Select
            className="w-40"
            value={level}
            onChange={setLevel}
            placeholder={t("admin.logs.levelAll")}
            options={[
              { value: "", label: t("admin.logs.levelAll") },
              { value: "INFO", label: "INFO+" },
              { value: "WARNING", label: "WARNING+" },
              { value: "ERROR", label: "ERROR+" },
            ]}
          />
          <SearchField
            className="w-full min-w-0 sm:w-64"
            value={typed}
            onChange={setTyped}
            placeholder={t("admin.logs.filterPlaceholder")}
            label={t("admin.logs.filterPlaceholder")}
          />
          <Button variant="outline" onClick={() => setLive((v) => !v)} aria-keyshortcuts="Space">
            {live ? <PauseIcon aria-hidden /> : <PlayIcon aria-hidden />}
            {live ? t("admin.logs.pause") : t("admin.logs.resume")}
          </Button>
          <Button variant="outline" aria-pressed={wrap} onClick={() => setWrap((v) => !v)}>
            <WrapTextIcon aria-hidden /> {t("admin.logs.wrap")}
          </Button>
          <Button variant="ghost" onClick={() => void copy(linesToText(lines))} disabled={lines.length === 0}>
            <CopyIcon aria-hidden /> {t("admin.logs.copy")}
          </Button>
          {logs.data && (
            <span className="ml-auto text-xs tabular-nums text-[var(--color-muted-foreground)]">
              {t("admin.logs.buffered", { n: logs.data.stats.buffered, cap: logs.data.stats.capacity })}
            </span>
          )}
        </div>

        {logs.isError && !logs.data ? (
          <ErrorState error={logs.error} onRetry={() => logs.refetch()} retrying={logs.isFetching} />
        ) : (
          <LogViewer
            className="flex-1"
            lines={lines}
            wrap={wrap}
            label={t("admin.logs.tailTitle")}
            emptyText={logs.isLoading ? t("admin.logs.connecting") : t("admin.logs.empty")}
            jumpLabel={t("admin.logs.jumpLatest")}
          />
        )}
      </div>

      <SidePanel
        open={snapshotOpen}
        onClose={() => setSnapshotOpen(false)}
        title={t("admin.logs.diagTitle")}
        state={diag.isLoading ? "loading" : diag.isError ? "error" : "ready"}
        errorContent={
          <ErrorState error={diag.error} onRetry={() => diag.refetch()} retrying={diag.isFetching} />
        }
      >
        {diag.data && (
          <div className="space-y-3">
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("admin.logs.diagSubtitle")}</p>
            <ul className="flex flex-wrap gap-1">
              {Object.entries((diag.data.jobs_by_status ?? {}) as Record<string, number>).map(([k, v]) => (
                <li key={k} className="rounded-sm bg-[var(--color-muted)] px-1.5 py-0.5 font-mono text-xs">
                  {k}: {v}
                </li>
              ))}
            </ul>
            <div className="max-h-[60vh] overflow-auto rounded-lg">
              <CodeBlock code={JSON.stringify(diag.data, null, 2)} label={t("admin.logs.diagTitle")} />
            </div>
          </div>
        )}
      </SidePanel>
    </PageShell>
  );
}
