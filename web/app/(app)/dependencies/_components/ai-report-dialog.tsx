// Page-local: no shared component for this yet.
"use client";

/**
 * The written report over an audit's facts, asked for after the fact.
 *
 * The audit never calls a model; this is the one place a person asks one to
 * write prose over the numbers. It used to be a card in the middle of the
 * page; it is a dialog now because most visits never open it.
 */

import { FileTextIcon, RefreshCwIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { InlineHelp } from "@/components/ui/inline-help";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Tooltip } from "@/components/ui/tooltip";
import { useT } from "@/lib/i18n";

export function AiReportDialog({
  open, onOpenChange, engine, onEngineChange, temperature, onTemperatureChange,
  pending, elapsed, onGenerate, report, reportEngine, reportError, canGenerate,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  engine: "api" | "claude_code";
  onEngineChange: (v: "api" | "claude_code") => void;
  temperature: string;
  onTemperatureChange: (v: string) => void;
  pending: boolean;
  elapsed: number;
  onGenerate: () => void;
  report?: string;
  reportEngine?: string;
  reportError?: string;
  canGenerate: boolean;
}) {
  const t = useT();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="md" className="flex flex-col">
        <DialogHeader className="text-left">
          <DialogTitle>{t("deps.reportTitle")}</DialogTitle>
          <DialogDescription>{t("deps.reportDesc")}</DialogDescription>
          {/* Beside the picker itself: "does a model decide which CVEs I
              have" is the doubt that makes people distrust the whole page,
              and the answer is no — it writes prose over facts already
              collected. */}
          <InlineHelp className="mt-1" question={t("deps.helpEngineTitle")}>
            {t("deps.helpEngineBody")}
          </InlineHelp>
        </DialogHeader>

        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-0 flex-1 sm:flex-none">
            <Label htmlFor="deps-report-engine" className="text-xs">{t("deps.reportEngineLabel")}</Label>
            <Select
              id="deps-report-engine"
              className="w-full sm:min-w-48"
              value={engine}
              onChange={(v) => onEngineChange(v as "api" | "claude_code")}
              options={[
                { value: "api", label: t("deps.reportEngineApi") },
                { value: "claude_code", label: t("deps.reportEngineClaude") },
              ]}
            />
          </div>
          {/* The bare "0.2" box used to sit unlabelled next to the engine
              picker — nobody could tell what it controlled. */}
          {engine === "api" && (
            <div>
              <Tooltip label={t("deps.temperatureHint")} side="right">
                <Label htmlFor="deps-report-temp" tabIndex={0}
                  className="cursor-help text-xs text-[var(--color-muted-foreground)] underline decoration-dotted underline-offset-4">
                  {t("deps.temperature")}
                </Label>
              </Tooltip>
              <Input id="deps-report-temp" className="h-11 w-20 text-base sm:h-9 sm:text-sm" type="number"
                min={0} max={2} step={0.1}
                value={temperature} onChange={(e) => onTemperatureChange(e.target.value)}
                title={t("deps.reportTempTitle")} />
            </div>
          )}
          <Button type="button" disabled={pending || !canGenerate} onClick={onGenerate}>
            {pending
              ? <RefreshCwIcon aria-hidden className="mr-1 h-3.5 w-3.5 animate-spin" />
              : <FileTextIcon aria-hidden className="mr-1 h-3.5 w-3.5" />}
            {t("deps.reportButton")}
          </Button>
        </div>

        {/* A spinner with no elapsed time and no expectation reads as
            "broken" after ninety seconds. It is not: the run takes minutes
            and the result is written to the run before the reply. */}
        {pending && (
          <div role="status" className="flex items-start gap-2 rounded-md border border-[var(--color-border)] bg-[var(--color-muted)]/20 px-3 py-2 text-xs">
            <RefreshCwIcon aria-hidden className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin text-[var(--color-primary)]" />
            <span>
              {t("deps.reportRunning", { elapsed })}
              {" "}
              {engine === "claude_code" ? t("deps.reportRunningClaude") : t("deps.reportRunningApi")}
              {" "}
              {t("deps.reportRunningSafe")}
            </span>
          </div>
        )}

        {report && (
          <div>
            <div className="rounded-md border border-[var(--color-border)] bg-[var(--color-muted)]/20 p-4">
              {/* Attribution inside the box, not under it: this text gets
                  copied into tickets and pasted into mail, and a report that
                  arrives without a source reads as somebody's opinion. */}
              <p className="mb-3 border-b border-[var(--color-border)] pb-2 text-xs font-medium tracking-wide text-[var(--color-primary)]">
                {t("deps.reportStamp")}
              </p>
              <div className="whitespace-pre-wrap wrap-anywhere text-sm leading-relaxed">{report}</div>
            </div>
            <p className="mt-1 text-xs text-[var(--color-muted-foreground)]">
              {t("deps.reportBy", { engine: reportEngine ?? "api" })}
            </p>
          </div>
        )}
        {reportError && (
          <p role="alert" className="wrap-anywhere text-xs text-[var(--color-destructive)]">
            {t("deps.reportFailed", { error: reportError })}
          </p>
        )}
      </DialogContent>
    </Dialog>
  );
}
