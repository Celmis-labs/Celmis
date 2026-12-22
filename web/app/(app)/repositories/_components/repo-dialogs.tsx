"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";

import { api, docsApi, llmApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { useRemoveRepo } from "./repo-actions";

/** Same set the settings page offers, so the dialog cannot present a language
 *  the workspace default could never be. Kept as a literal rather than fetched
 *  — it is a static list and a spinner here would be worse than a duplicate. */
const DOC_LANGS = [
  { value: "uk", label: "Українська" }, { value: "en", label: "English" },
  { value: "pl", label: "Polski" }, { value: "de", label: "Deutsch" },
  { value: "fr", label: "Français" }, { value: "es", label: "Español" },
  { value: "pt", label: "Português" }, { value: "it", label: "Italiano" },
  { value: "nl", label: "Nederlands" }, { value: "cs", label: "Čeština" },
  { value: "sk", label: "Slovenčina" }, { value: "ro", label: "Română" },
  { value: "hu", label: "Magyar" }, { value: "bg", label: "Български" },
  { value: "el", label: "Ελληνικά" }, { value: "tr", label: "Türkçe" },
  { value: "sv", label: "Svenska" }, { value: "no", label: "Norsk" },
  { value: "da", label: "Dansk" }, { value: "fi", label: "Suomi" },
  { value: "et", label: "Eesti" }, { value: "lv", label: "Latviešu" },
  { value: "lt", label: "Lietuvių" }, { value: "hr", label: "Hrvatski" },
  { value: "sr", label: "Srpski" }, { value: "ka", label: "ქართული" },
  { value: "he", label: "עברית" }, { value: "ar", label: "العربية" },
  { value: "hi", label: "हिन्दी" }, { value: "vi", label: "Tiếng Việt" },
  { value: "th", label: "ไทย" }, { value: "id", label: "Bahasa Indonesia" },
  { value: "ms", label: "Bahasa Melayu" }, { value: "ja", label: "日本語" },
  { value: "ko", label: "한국어" }, { value: "zh-CN", label: "简体中文" },
  { value: "zh-TW", label: "繁體中文" },
];

export type DocsTarget = { slugs: string[]; label: string };

/**
 * Generate documentation for one repository or for a selection.
 *
 * The language is seeded from the workspace setting and an override is
 * deliberately NOT persisted — "generate this one in English for the customer"
 * must not leave a setting somebody then has to change back.
 */
export function GenerateDocsDialog({
  target, onClose,
}: { target: DocsTarget | null; onClose: () => void }) {
  const t = useT();
  const token = useToken();
  const [lang, setLang] = useState<string | null>(null);
  const [engine, setEngine] = useState<string | null>(null);
  const open = target !== null;
  const llmConfig = useQuery({
    queryKey: ["llm-config"],
    queryFn: () => llmApi.getConfig(token!),
    enabled: !!token && open,
  });
  const wsLang = llmConfig.data?.docs_language ?? "uk";
  const effLang = lang ?? wsLang;
  const effEngine = engine ?? llmConfig.data?.docs_engine ?? "api";

  const generate = useMutation({
    mutationFn: async (slugs: string[]) => {
      if (slugs.length === 1) {
        const r = await api<{ detail: string; language?: string; queued?: boolean }>(
          `/api/repos/${slugs[0]}/generate-vault`,
          { method: "POST", token, json: { language: effLang, engine: effEngine } },
        );
        return { queued: r.queued !== false, detail: r.detail };
      }
      const r = await docsApi.generateBulk(token!, {
        repo_slugs: slugs, language: effLang, engine: effEngine,
      });
      return {
        queued: r.queued.length > 0,
        detail: t("repositories.docsBulkQueued", { queued: r.queued.length, skipped: r.skipped.length }),
      };
    },
    onSuccess: (r) => {
      // Only close on a build that actually started. A deduped request closed
      // the dialog and toasted success, so the second press looked identical
      // to the first.
      if (!r.queued) { toast.info(r.detail); return; }
      setLang(null); setEngine(null);
      toast.success(r.detail);
      onClose();
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const many = (target?.slugs.length ?? 0) > 1;
  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("repositories.docsDialogTitle")}</DialogTitle>
          <DialogDescription>
            {many
              ? t("repositories.docsDialogBodyMany", { count: target?.slugs.length ?? 0 })
              : t("repositories.docsDialogBody", { repo: target?.label ?? "" })}
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-2">
          {/* A group named by the visible label: the trigger keeps saying its
              value, and the label is said with it. */}
          <Label id="vault-lang-label">{t("repositories.vaultLanguageLabel")}</Label>
          <div role="group" aria-labelledby="vault-lang-label">
            <Select className="w-full" value={effLang} onChange={setLang} options={DOC_LANGS} />
          </div>
          <p className="text-xs text-[var(--color-muted-foreground)]">
            {lang && lang !== wsLang
              ? t("repositories.vaultLanguageOverride")
              : t("repositories.vaultLanguageDefault")}
          </p>
          <Label id="vault-engine-label" className="pt-2">{t("repositories.vaultEngineLabel")}</Label>
          <div role="group" aria-labelledby="vault-engine-label">
            <Select
              className="w-full"
              value={effEngine}
              onChange={setEngine}
              options={[
                { value: "api", label: t("repositories.vaultEngineApi") },
                { value: "claude_code", label: t("repositories.vaultEngineAgent") },
              ]}
            />
          </div>
          <p className="text-xs text-[var(--color-muted-foreground)]">
            {effEngine === "claude_code"
              ? t("repositories.vaultEngineAgentHint")
              : t("repositories.vaultEngineApiHint")}
          </p>
        </div>
        <DialogFooter>
          <Button type="button" variant="ghost" onClick={onClose}>{t("common.cancel")}</Button>
          <Button
            type="button"
            loading={generate.isPending}
            onClick={() => target && generate.mutate(target.slugs)}
          >
            {generate.isPending ? t("repositories.generatingVault") : t("repositories.vaultDialogConfirm")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export type RemoveTarget = { slug: string; name: string; purge: boolean };

/**
 * The two confirmations. "Remove" takes the repository off the workspace and
 * leaves the clone and the vectors on disk; "Purge all data" deletes those too
 * — two different outcomes, so two dialogs with their own words and a Danger
 * button each, never one switch hiding the difference.
 */
export function RemoveDialog({
  target, onClose, onChange,
}: { target: RemoveTarget | null; onClose: () => void; onChange: () => unknown }) {
  const t = useT();
  const remove = useRemoveRepo(onChange);
  const purge = target?.purge ?? false;
  return (
    <Dialog open={target !== null} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>
            {purge ? t("repositories.purgeLabel") : t("repositories.removeTitle")}
          </DialogTitle>
          <DialogDescription>
            {purge
              ? t("repositories.purgeQuestion", { name: target?.name ?? "" })
              : t("repositories.confirmRemove", { name: target?.name ?? "" })}
          </DialogDescription>
        </DialogHeader>
        <p className="rounded-lg border border-[var(--color-border)] bg-[var(--color-muted)] p-3 text-sm text-[var(--color-muted-foreground)]">
          {purge ? t("repositories.purgeBody") : t("repositories.removeKeepsData")}
        </p>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>{t("common.cancel")}</Button>
          <Button
            variant="destructive"
            loading={remove.isPending}
            onClick={() => {
              if (!target) return;
              remove.mutate({ slug: target.slug, purge: target.purge });
              onClose();
            }}
          >
            {purge ? t("repositories.purgeConfirmButton") : t("repositories.removeButton")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
