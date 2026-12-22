// Page-local: no shared component for this yet.
"use client";

/**
 * "Export": every file a buyer, an auditor or a ticket asks for, in one menu.
 *
 * The SBOM, the evidence pack and the documentation vault used to be three
 * cards in an accent-outlined box above the audit; the audit as a Word,
 * Markdown or PDF document was a fourth card below it. They are all
 * downloads of the same finished run, so they are one menu.
 *
 * Not plain `<a href download>`: the endpoints read the Authorization header
 * and nothing else, so a browser navigation saved a 401 body under a button
 * labelled "Download SBOM". The documents are fetched with the token and
 * handed to the browser as a blob.
 */

import { Fragment, useState } from "react";
import Link from "next/link";
import { ChevronDownIcon, DownloadIcon } from "lucide-react";
import { toast } from "sonner";

import type { PageHeaderMenuItem } from "@/components/page-shell";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { API_BASE, depsApi, downloadWithAuth, requestHeaders } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

type Format = "md" | "docx" | "pdf";

export function useAuditExports(runId: string | undefined) {
  const t = useT();
  const token = useToken();
  const [exporting, setExporting] = useState<Format | null>(null);
  // The SBOM and the evidence pack: true while one of them is being fetched.
  const [fetchingFile, setFetchingFile] = useState(false);

  // The audit as a file someone can send on.
  const exportRun = async (format: Format) => {
    if (!runId) return;
    setExporting(format);
    try {
      const resp = await fetch(
        `${API_BASE}/api/deps/${runId}/export?format=${format}`,
        // requestHeaders, not a hand-rolled bearer: without the workspace hint
        // the download resolves to the account's DEFAULT workspace, so a member
        // looking at a different one exports the wrong audit or gets a 404.
        { headers: requestHeaders(token) },
      );
      if (!resp.ok) throw new Error(await resp.text());
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `celmis-dependency-audit.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setExporting(null);
    }
  };

  // The SBOM and the evidence pack.
  const downloadExport = async (url: string, name: string) => {
    if (fetchingFile) return;
    setFetchingFile(true);
    const id = toast.loading(t("deps.artifactsPreparing"));
    try {
      await downloadWithAuth(url, name, token);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      toast.dismiss(id);
      setFetchingFile(false);
    }
  };

  const downloadSbom = () => {
    if (runId) void downloadExport(depsApi.sbomUrl(runId), `celmis-sbom-${runId}.cdx.json`);
  };
  const downloadEvidence = () => {
    if (runId) void downloadExport(depsApi.evidenceUrl(runId), `celmis-evidence-${runId}.zip`);
  };

  return { exporting, fetchingFile, exportRun, downloadSbom, downloadEvidence };
}

export type AuditExports = ReturnType<typeof useAuditExports>;

type Item = PageHeaderMenuItem & { group: "files" | "documents" | "help" };

/** The menu's entries as plain data, so the header's overflow menu (a phone)
 *  and the Export button (a desktop) cannot drift apart. */
export function exportItems(
  t: (key: string) => string,
  ex: AuditExports,
  hasRun: boolean,
  onWhy: () => void,
): Item[] {
  const busy = ex.exporting !== null;
  const fileBusy = ex.fetchingFile;
  return [
    { group: "files", key: "sbom", label: t("deps.downloadSbom"), disabled: !hasRun || fileBusy, onSelect: ex.downloadSbom },
    { group: "files", key: "evidence", label: t("deps.downloadEvidence"), disabled: !hasRun || fileBusy, onSelect: ex.downloadEvidence },
    { group: "files", key: "docs", label: t("deps.artifactsOpenVault"), href: "/docs" },
    { group: "documents", key: "docx", label: t("deps.exportDocx"), disabled: !hasRun || busy, onSelect: () => void ex.exportRun("docx") },
    { group: "documents", key: "md", label: t("deps.exportMd"), disabled: !hasRun || busy, onSelect: () => void ex.exportRun("md") },
    { group: "documents", key: "pdf", label: t("deps.exportPdf"), disabled: !hasRun || busy, onSelect: () => void ex.exportRun("pdf") },
    { group: "help", key: "why", label: t("deps.artifactsWhyAsk"), onSelect: onWhy },
  ];
}

export function ExportMenu({
  items, hasRun,
}: {
  items: Item[];
  hasRun: boolean;
}) {
  const t = useT();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="outline"
          disabled={!hasRun}
          title={hasRun ? undefined : t("deps.exportNeedRun")}
        >
          <DownloadIcon aria-hidden />
          {t("deps.exportMenu")}
          <ChevronDownIcon aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="min-w-56">
        {items.map((item, i) => (
          <Fragment key={item.key}>
            {i > 0 && items[i - 1].group !== item.group && <DropdownMenuSeparator />}
            {item.href ? (
              <DropdownMenuItem asChild>
                <Link href={item.href}>{item.label}</Link>
              </DropdownMenuItem>
            ) : (
              <DropdownMenuItem disabled={item.disabled} onSelect={() => item.onSelect?.()}>
                {item.label}
              </DropdownMenuItem>
            )}
          </Fragment>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** "Who asks for these, and why?" — the answer, in a dialog of its own. */
export function WhyExportDialog({
  open, onOpenChange, repoCount,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  repoCount: number;
}) {
  const t = useT();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="sm">
        <DialogHeader className="text-left">
          <DialogTitle>{t("deps.artifactsWhyAsk")}</DialogTitle>
          <DialogDescription>{t("deps.artifactsDesc")}</DialogDescription>
        </DialogHeader>
        <div className="space-y-3 text-sm">
          <p>{t("deps.artifactsWhyAskBody", { repos: String(repoCount) })}</p>
          <ul className="space-y-2 text-xs text-[var(--color-muted-foreground)]">
            <li><span className="font-medium text-[var(--color-foreground)]">{t("deps.downloadSbom")}.</span> {t("deps.artifactsSbomWhat")}</li>
            <li><span className="font-medium text-[var(--color-foreground)]">{t("deps.downloadEvidence")}.</span> {t("deps.artifactsEvidenceWhat")}</li>
            <li><span className="font-medium text-[var(--color-foreground)]">{t("deps.artifactsVault")}.</span> {t("deps.artifactsVaultWhat")}</li>
            <li>{t("deps.exportHelpDocuments")}</li>
          </ul>
        </div>
      </DialogContent>
    </Dialog>
  );
}
