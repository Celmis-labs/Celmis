"use client";

// Page-local: no shared component for this yet (the side panel of one editor
// token: what it is, which repositories it reads, its recent calls, and the
// way to change the list or revoke it).

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { mcpTokensApi, type McpShare, type McpTokenRow } from "@/lib/api";
import { MAX_SHARES_PER_TOKEN, canTick, dayOf, sharesToSave } from "@/lib/sharing";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field } from "@/components/ui/field";
import { KeyValueList } from "@/components/ui/key-value";
import { SidePanel } from "@/components/ui/side-panel";
import { StatusPill } from "@/components/ui/status";
import { TagInput } from "@/components/ui/tag-input";
import { formatWhen, sentenceCase } from "../../_instance/format";
import { callStatusLabel, tokenPill } from "./token-logic";

/** Can this token carry shared repositories at all? Only a read-only developer
 *  token (`kind=pat`, `profile=dev`); the server ignores the list on any other. */
export const carriesShares = (row: McpTokenRow) =>
  row.kind === "pat" && row.profile === "dev" && !row.allow_write;

export function TokenPanel({
  row, workspaceName, held, startEditing, onClose, onRevoke, onPrevious, onNext,
}: {
  row: McpTokenRow | null;
  workspaceName: string;
  held: Set<string>;
  startEditing: boolean;
  onClose: () => void;
  onRevoke: (row: McpTokenRow) => void;
  onPrevious?: () => void;
  onNext?: () => void;
}) {
  const { t, locale } = useI18n();
  return (
    <SidePanel
      open={row !== null}
      onClose={onClose}
      title={row ? row.user_email || row.user_id : t("mcpTokens.pageTitle")}
      status={row && (
        <StatusPill
          status={tokenPill(row.status)}
          icon
          label={sentenceCase(t(`mcpTokens.status.${row.status}`), locale)}
        />
      )}
      state={row ? "ready" : "notFound"}
      onPrevious={onPrevious}
      onNext={onNext}
    >
      {row && (
        <TokenPanelBody
          key={`${row.id}:${startEditing}`}
          row={row}
          workspaceName={workspaceName}
          held={held}
          startEditing={startEditing}
          onRevoke={() => onRevoke(row)}
        />
      )}
    </SidePanel>
  );
}

function TokenPanelBody({
  row, workspaceName, held, startEditing, onRevoke,
}: {
  row: McpTokenRow;
  workspaceName: string;
  held: Set<string>;
  startEditing: boolean;
  onRevoke: () => void;
}) {
  const { t, locale } = useI18n();
  const token = useToken();
  const qc = useQueryClient();
  const active = row.status === "active";
  const [editing, setEditing] = useState(startEditing && active);
  const [tags, setTags] = useState<string[]>(row.repos);
  const listed = row.shares ?? [];
  const [picked, setPicked] = useState<string[]>(listed.map((s) => s.share_id));
  const canShare = carriesShares(row);

  // The shares of the token's workspace, asked for only while the list is being
  // edited: a page of many tokens does not ask once per row.
  const offered = useQuery({
    queryKey: ["mcp-shares", row.workspace_id],
    queryFn: () => mcpTokensApi.shares(token!, row.workspace_id),
    enabled: !!token && editing && canShare,
  });
  const calls = useQuery({
    queryKey: ["mcp-calls", "", ""],
    queryFn: () => mcpTokensApi.calls(token!, {}),
    enabled: !!token,
  });
  const recent = (calls.data ?? []).filter((c) => c.token_id === row.id).slice(0, 5);

  // What can be ticked: the live shares of the workspace, and every share the token
  // already lists (an ended one stays visible so it can be removed).
  const choices: Array<{ id: string; slug: string; owner: string; until: string; status: string;
                         share?: McpShare }> = [
    ...listed.map((s) => ({
      id: s.share_id, slug: s.slug, owner: s.owner_name, until: s.expires_at, status: s.status,
      share: (offered.data ?? []).find((o) => o.share_id === s.share_id),
    })),
    ...(offered.data ?? []).filter((o) => !listed.some((s) => s.share_id === o.share_id)).map((o) => ({
      id: o.share_id, slug: o.slug, owner: o.owner_name, until: o.expires_at, status: o.status, share: o,
    })),
  ];

  const save = useMutation({
    mutationFn: () => {
      const shares = sharesToSave(listed.map((s) => s.share_id), picked);
      return mcpTokensApi.patch(token!, row.id, {
        repos: tags,
        ...(shares ? { shares } : {}),
      });
    },
    onSuccess: () => {
      toast.success(t("mcpTokens.saved"));
      setEditing(false);
      qc.invalidateQueries({ queryKey: ["mcp-tokens"] });
      qc.invalidateQueries({ queryKey: ["mcp-shares"] });
    },
    onError: (e: Error) => toast.error(e.message),
  });
  const toggle = (id: string) =>
    setPicked((cur) => cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]);

  const facts = [
    { key: t("mcpTokens.workspace"), value: workspaceName || row.workspace_id },
    {
      key: t("mcpTokens.colAccess"),
      value: `${row.allow_write ? t("mcpTokens.canWrite") : t("mcpTokens.readOnly")} · ${row.kind}`,
    },
    { key: t("mcpTokens.colExpires"), value: formatWhen(row.expires_at, locale) },
    {
      key: t("mcpTokens.colLastUsed"),
      value: row.last_used_at ? formatWhen(row.last_used_at, locale) : t("mcpTokens.neverUsed"),
    },
  ];

  return (
    <div className="flex min-h-full flex-col gap-6">
      <KeyValueList items={facts} />

      <section className="space-y-3" aria-labelledby={`tok-repos-${row.id}`}>
        <h3 id={`tok-repos-${row.id}`} className="text-sm font-semibold">{t("mcpTokens.repos")}</h3>
        {editing ? (
          <div className="space-y-4">
            <Field label={t("mcpTokens.editRepos")} hint={t("mcpTokens.globsPlaceholder")}>
              <TagInput value={tags} onChange={setTags} mono />
            </Field>
            {canShare && choices.length > 0 && (
              <div className="space-y-1">
                <div className="text-sm font-medium">{t("mcpTokens.shared.title")}</div>
                <div className="max-h-44 space-y-1 overflow-y-auto rounded-lg border border-[var(--color-border)] p-2">
                  {choices.map((c) => {
                    const ticked = picked.includes(c.id);
                    // A share that has ended can only be removed; a live one is judged by
                    // its places, and a person who already holds it keeps theirs.
                    const open = c.status === "active" && (c.share
                      ? canTick(c.share, picked, held.has(c.id)) : true);
                    return (
                      <label key={c.id} className="flex cursor-pointer flex-wrap items-center gap-2 text-sm">
                        <Checkbox checked={ticked} disabled={!ticked && !open}
                                  onChange={() => toggle(c.id)} />
                        <code className="font-mono text-xs">{c.slug}</code>
                        <span className="text-xs text-[var(--color-muted-foreground)]">
                          {t("mcpTokens.shared.from", { name: c.owner })}
                          {" · "}
                          {t("mcpTokens.shared.until", { date: dayOf(c.until) })}
                        </span>
                        {c.status !== "active" && (
                          <span className="rounded-sm bg-[var(--color-muted)] px-1.5 py-0.5 text-xs">
                            {t(`mcpTokens.status.${c.status}`)}
                          </span>
                        )}
                      </label>
                    );
                  })}
                </div>
                {picked.length >= MAX_SHARES_PER_TOKEN && (
                  <p className="text-xs text-[var(--color-muted-foreground)]">
                    {t("mcpTokens.shared.tooMany", { max: MAX_SHARES_PER_TOKEN })}
                  </p>
                )}
              </div>
            )}
          </div>
        ) : (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-1">
              {row.repos.length === 0 && listed.length === 0 && (
                <span className="text-sm text-[var(--color-muted-foreground)]">—</span>
              )}
              {row.repos.map((r) => (
                <code key={r} className="break-all rounded-sm bg-[var(--color-muted)] px-1.5 py-0.5 font-mono text-xs">{r}</code>
              ))}
              {listed.map((s) => (
                <span key={s.share_id} className="inline-flex flex-wrap items-center gap-1">
                  <code className="break-all rounded-sm bg-[var(--color-info-soft)] px-1.5 py-0.5 font-mono text-xs">
                    {s.slug}@{s.owner_name}
                  </code>
                  {s.status !== "active" ? (
                    <span className="rounded-sm bg-[var(--color-muted)] px-1.5 py-0.5 text-xs">
                      {t(`mcpTokens.status.${s.status}`)}
                    </span>
                  ) : s.expires_at < row.expires_at ? (
                    // The token outlives the share: after this date it no longer reads it.
                    <span className="text-xs text-[var(--color-muted-foreground)]">
                      {t("mcpTokens.shared.until", { date: dayOf(s.expires_at) })}
                    </span>
                  ) : null}
                </span>
              ))}
            </div>
            <p className="text-xs text-[var(--color-muted-foreground)]">
              {t("mcpTokens.matches", { count: String(row.matched_repos.length) })}
            </p>
          </div>
        )}
      </section>

      {!editing && (
        <section className="space-y-2" aria-labelledby={`tok-calls-${row.id}`}>
          <h3 id={`tok-calls-${row.id}`} className="text-sm font-semibold">{t("mcpTokens.recentCalls")}</h3>
          {calls.isLoading ? (
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("mcpTokens.loading")}</p>
          ) : recent.length === 0 ? (
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("mcpTokens.noCalls")}</p>
          ) : (
            <ul className="space-y-1">
              {recent.map((c, i) => (
                <li key={`${c.ts}-${i}`} className="flex items-baseline justify-between gap-3 text-sm">
                  <span className="min-w-0 truncate font-mono text-xs">{c.tool}</span>
                  <span className="shrink-0 text-xs text-[var(--color-muted-foreground)]">
                    {callStatusLabel(t, c.status)} · {formatWhen(c.ts, locale)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {active && (
        <div className="mt-auto flex flex-wrap gap-2 border-t border-[var(--color-border)] pt-4">
          {editing ? (
            <>
              <Button loading={save.isPending} onClick={() => save.mutate()}>{t("mcpTokens.save")}</Button>
              <Button variant="ghost" disabled={save.isPending} onClick={() => {
                setEditing(false);
                setTags(row.repos);
                setPicked(listed.map((s) => s.share_id));
              }}>
                {t("mcpTokens.cancel")}
              </Button>
            </>
          ) : (
            <>
              <Button onClick={() => setEditing(true)}>{t("mcpTokens.editRepos")}</Button>
              <Button variant="outline" onClick={onRevoke}>{t("mcpTokens.revoke")}</Button>
            </>
          )}
        </div>
      )}
    </div>
  );
}
