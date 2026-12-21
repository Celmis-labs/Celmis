"use client";

// Page-local: no shared component for this yet (the "Issue a token" form: a
// person, a workspace, the repositories they may read, how long, and whether
// the editor may write).

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { adminUsersApi, mcpTokensApi, type McpTokenIssued, type McpTokenRow } from "@/lib/api";
import { MAX_SHARES_PER_TOKEN, canTick, hasPlace, heldBy } from "@/lib/sharing";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { type PickerOption } from "@/lib/pickers";
import { CheckList } from "@/components/check-list";
import { Combobox } from "@/components/combobox";
import { Callout } from "@/components/ui/callout";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, SwitchRow } from "@/components/ui/field";
import { FormDialog } from "@/components/ui/form-dialog";
import { Input } from "@/components/ui/input";
import { TagInput } from "@/components/ui/tag-input";
import { useDebounced } from "../../_instance/use-debounced";
import { sentenceCase } from "../../_instance/format";

/** The same matching the server does (case-sensitive fnmatch): `*` any run,
 *  `?` one character. Used only for the live preview. */
function globMatches(pattern: string, name: string): boolean {
  const re = pattern
    .replace(/[.+^${}()|\\]/g, "\\$&")
    .replace(/\*/g, ".*")
    .replace(/\?/g, ".");
  try {
    return new RegExp(`^${re}$`).test(name);
  } catch {
    return false;
  }
}

export function IssueDialog({
  open, onOpenChange, tokens, onIssued,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The tokens already issued: a person who holds a share keeps their place in it. */
  tokens: McpTokenRow[];
  onIssued: (r: McpTokenIssued, askedDays: number) => void;
}) {
  const { t, locale } = useI18n();
  const token = useToken();
  const qc = useQueryClient();
  // What is typed in the person field, and the person chosen (kept here so a new
  // search, which replaces the matches, cannot lose them).
  const [q, setQ] = useState("");
  const [person, setPerson] = useState<PickerOption | null>(null);
  const [wsOpt, setWsOpt] = useState<PickerOption | null>(null);
  const userRef = person?.value ?? "";
  const workspace = wsOpt?.value ?? "";
  const asked = useDebounced(q.trim(), 250);
  const [picked, setPicked] = useState<string[]>([]);
  const [globs, setGlobs] = useState<string[]>([]);
  const [days, setDays] = useState("30");
  const [write, setWrite] = useState(false);
  // Shares are ticked one by one and nothing is ticked to begin with: they belong
  // to no preset and no pattern.
  const [sharePicked, setSharePicked] = useState<string[]>([]);
  const [failure, setFailure] = useState("");

  const users = useQuery({
    queryKey: ["mcp-token-users", asked],
    queryFn: () => adminUsersApi.search(token!, asked),
    enabled: !!token && open,
    placeholderData: (prev) => prev,
  });
  const workspaces = useQuery({
    queryKey: ["mcp-token-workspaces"],
    queryFn: () => adminUsersApi.workspaces(token!),
    enabled: !!token && open,
  });
  const personOptions: PickerOption[] = useMemo(
    () => (users.data ?? []).filter((u) => u.is_active)
      .map((u) => ({ value: u.id, label: u.email, hint: u.name })),
    [users.data],
  );
  const workspaceOptions: PickerOption[] = useMemo(
    () => (workspaces.data ?? []).map((w) => ({
      value: w.id, label: w.name,
      hint: w.kind === "personal" ? t("mcpTokens.workspacePersonal") : w.slug,
      keywords: [w.slug],
    })),
    [workspaces.data, t],
  );
  const repos = useQuery({
    queryKey: ["mcp-token-repos", workspace],
    queryFn: () => mcpTokensApi.repos(token!, workspace),
    enabled: !!token && !!workspace && open,
  });
  const offered = useQuery({
    queryKey: ["mcp-shares", workspace],
    queryFn: () => mcpTokensApi.shares(token!, workspace),
    enabled: !!token && !!workspace && open,
  });
  // Shared repositories are read-only, so the section goes with the write switch.
  const shares = offered.data ?? [];
  const showShares = !write && shares.length > 0;
  const held = useMemo(() => heldBy(tokens, userRef, workspace), [tokens, userRef, workspace]);

  const patterns = useMemo(() => [...picked, ...globs], [picked, globs]);
  const matched = useMemo(
    () => (repos.data ?? []).filter((r) =>
      patterns.some((p) => globMatches(p, r.slug) || (r.full_name && globMatches(p, r.full_name)))),
    [repos.data, patterns],
  );
  const toggle = (slug: string) =>
    setPicked((cur) => cur.includes(slug) ? cur.filter((x) => x !== slug) : [...cur, slug]);
  const toggleShare = (id: string) =>
    setSharePicked((cur) => cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]);

  // Only what is ticked AND still offered goes out: a share that ended while the form
  // was open is not sent, and the server would refuse it with the same sentence anyway.
  const wantedShares = showShares
    ? sharePicked.filter((id) => shares.some((s) => s.share_id === id)) : [];

  const issue = useMutation({
    mutationFn: () => mcpTokensApi.issue(token!, {
      user_ref: userRef, workspace_id: workspace, repos: patterns,
      ...(wantedShares.length ? { shares: wantedShares } : {}),
      allow_write: write, expires_in_days: Number(days) || 30,
      profile: write ? "full" : "dev",
    }),
    onSuccess: (r) => {
      onIssued(r, Number(days) || 30);
      setPicked([]); setGlobs([]); setWrite(false); setSharePicked([]); setFailure("");
      qc.invalidateQueries({ queryKey: ["mcp-shares"] });
    },
    onError: (e: Error) => { setFailure(e.message); toast.error(e.message); },
  });

  const ready = !!userRef && !!workspace && (patterns.length > 0 || wantedShares.length > 0);

  return (
    <FormDialog
      open={open}
      onOpenChange={(o) => { if (o) setFailure(""); onOpenChange(o); }}
      size="md"
      title={t("mcpTokens.issueTitle")}
      submitLabel={issue.isPending ? t("mcpTokens.issuing") : t("mcpTokens.issue")}
      submitting={issue.isPending}
      submitDisabled={!ready}
      error={failure || undefined}
      onSubmit={() => issue.mutate()}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t("mcpTokens.person")}>
          {(p) => (
            <Combobox id={p.id} options={personOptions} selected={person}
                      onSelect={setPerson} onQueryChange={setQ} filterLocally={false}
                      loading={users.isFetching || q.trim() !== asked}
                      format={(o) => (o.hint ? `${o.hint} · ${o.label}` : o.label)}
                      placeholder={t("mcpTokens.personSearch")}
                      emptyText={t("mcpTokens.personNone")} clearLabel={t("mcpTokens.clear")}
                      moreText={(n) => t("mcpTokens.moreMatches", { count: String(n) })} />
          )}
        </Field>
        <Field label={t("mcpTokens.workspace")}>
          {(p) => (
            <Combobox id={p.id} options={workspaceOptions} selected={wsOpt}
                      onSelect={(o) => { setWsOpt(o); setPicked([]); setSharePicked([]); }}
                      loading={workspaces.isLoading}
                      placeholder={t("mcpTokens.workspacePick")}
                      emptyText={t("mcpTokens.workspaceNone")} clearLabel={t("mcpTokens.clear")}
                      moreText={(n) => t("mcpTokens.moreMatches", { count: String(n) })} />
          )}
        </Field>
      </div>

      <div className="space-y-2">
        <p className="text-sm font-medium">{t("mcpTokens.repos")}</p>
        {!workspace && (
          <p className="rounded-lg border border-[var(--color-border)] p-2 text-xs text-[var(--color-muted-foreground)]">
            {t("mcpTokens.pickWorkspaceFirst")}
          </p>
        )}
        <CheckList
          items={repos.data ?? []}
          getId={(r) => r.slug}
          searchText={(r) => `${r.full_name || ""} ${r.slug}`}
          picked={picked}
          onChange={setPicked}
          selectAllLabel={t("mcpTokens.selectAll")}
          counterLabel={(n, m) => t("mcpTokens.selectedOf", { count: String(n), total: String(m) })}
          filterPlaceholder={t("mcpTokens.filterRepos")}
          noMatchText={t("mcpTokens.noRepoMatch")}
          renderItem={(r) => (
            <label className="flex cursor-pointer items-center gap-2 text-sm">
              <Checkbox checked={picked.includes(r.slug)} onChange={() => toggle(r.slug)} />
              <code className="font-mono text-xs">{r.full_name || r.slug}</code>
            </label>
          )}
        />
        <TagInput
          value={globs}
          onChange={setGlobs}
          mono
          aria-label={t("mcpTokens.globsPlaceholder")}
          placeholder={t("mcpTokens.globsPlaceholder")}
        />
        <p className="text-xs text-[var(--color-muted-foreground)]">
          {t("mcpTokens.preview", { count: String(matched.length) })}
          {matched.length > 0 && ": " + matched.slice(0, 8).map((r) => r.slug).join(", ")
            + (matched.length > 8 ? " …" : "")}
        </p>
      </div>

      {showShares && (
        <div className="space-y-2">
          <p className="text-sm font-medium">{t("mcpTokens.shared.title")}</p>
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("mcpTokens.shared.hint")}</p>
          <CheckList
            items={shares}
            getId={(s) => s.share_id}
            searchText={(s) => `${s.full_name || s.slug} ${s.owner_name}`}
            picked={sharePicked}
            onChange={setSharePicked}
            canAdd={(s, cur) => canTick(s, cur, held.has(s.share_id))}
            maxHeightClass="max-h-56"
            selectAllLabel={t("mcpTokens.selectAll")}
            counterLabel={(n, m) => t("mcpTokens.selectedOf", { count: String(n), total: String(m) })}
            filterPlaceholder={t("mcpTokens.filterRepos")}
            noMatchText={t("mcpTokens.noRepoMatch")}
            renderItem={(s) => {
              const ticked = sharePicked.includes(s.share_id);
              const openToTick = canTick(s, sharePicked, held.has(s.share_id));
              return (
                <label key={s.share_id} className="flex cursor-pointer items-start gap-2 text-sm">
                  <Checkbox className="mt-0.5" checked={ticked} disabled={!openToTick}
                            onChange={() => toggleShare(s.share_id)} />
                  <span className="min-w-0 space-y-0.5">
                    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      <code className="font-mono text-xs">{s.full_name || s.slug}</code>
                      <span className="text-xs text-[var(--color-muted-foreground)]">
                        {t("mcpTokens.shared.from", { name: s.owner_name })}
                        {" · "}
                        {t("mcpTokens.shared.until", { date: s.expires_at.slice(0, 10) })}
                      </span>
                    </span>
                    <span className="flex flex-wrap items-center gap-1 text-xs">
                      <span className="rounded-sm bg-[var(--color-muted)] px-1.5 py-0.5">
                        {s.allow_ask ? t("mcpTokens.shared.askOn") : t("mcpTokens.shared.askOff")}
                      </span>
                      <span className="rounded-sm bg-[var(--color-muted)] px-1.5 py-0.5">
                        {t("mcpTokens.shared.places", { count: s.holders, max: s.max_people })}
                      </span>
                      {!hasPlace(s, held.has(s.share_id)) && (
                        <span className="rounded-sm bg-[var(--color-destructive-soft)] px-1.5 py-0.5 font-medium">
                          {t("mcpTokens.shared.full")}
                        </span>
                      )}
                      {s.deny_count > 0 && (
                        <span className="rounded-sm bg-[var(--color-muted)] px-1.5 py-0.5">
                          {t("mcpTokens.shared.hidden", { count: s.deny_count })}
                        </span>
                      )}
                    </span>
                  </span>
                </label>
              );
            }}
          />
          {sharePicked.length >= MAX_SHARES_PER_TOKEN && (
            <p className="text-xs text-[var(--color-muted-foreground)]">
              {t("mcpTokens.shared.tooMany", { max: MAX_SHARES_PER_TOKEN })}
            </p>
          )}
          <Callout variant="soft" tone="info">{t("mcpTokens.shared.untrusted")}</Callout>
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("mcpTokens.shared.audit")}</p>
          {patterns.includes("*") && <Callout variant="soft" tone="warning">{t("mcpTokens.shared.warnStar")}</Callout>}
        </div>
      )}
      {write && shares.length > 0 && (
        <p className="text-xs text-[var(--color-muted-foreground)]">{t("mcpTokens.shared.readOnlyOnly")}</p>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t("mcpTokens.days")} hint={t("mcpTokens.daysHint")}>
          <Input type="number" min={1} value={days} onChange={(e) => setDays(e.target.value)} />
        </Field>
        <div className="space-y-2">
          <SwitchRow
            label={sentenceCase(t("mcpTokens.allowWrite"), locale)}
            checked={write}
            onCheckedChange={(on) => { setWrite(on); if (on) setSharePicked([]); }}
          />
          {write && <Callout variant="soft" tone="warning">{t("mcpTokens.writeWarning")}</Callout>}
        </div>
      </div>
    </FormDialog>
  );
}

export type { McpTokenIssued };
