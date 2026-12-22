"use client";

// Page-local: no shared "pick several people from a searched list" component yet.

import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { XIcon } from "lucide-react";

import { teamsApi, type TeamCandidate } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { selectAllState, toggleAllVisible } from "@/lib/pickers";
import { roleLabel } from "@/lib/roles";
import { useToken } from "@/lib/use-token";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Tag } from "@/components/ui/badge";

/** How long typing pauses before the member list is asked again. */
const MEMBER_SEARCH_DEBOUNCE_MS = 250;

/**
 * Who to add: members of THIS workspace, found by name or email, several at once.
 *
 * What is typed is searched on the server (GET /api/teams/{id}/candidates: the
 * workspace's members not yet in the team), and the matches are ticked in the
 * list right under it. A large workspace is never shown as a silent first
 * slice: the list says how many more match. A tick survives a new search: the
 * people ticked so far stay above the field, each with a button that takes
 * them off. The text lives in this component and reaches the server after a
 * pause, never the URL.
 */
export function MemberPicker({
  teamId, picked, onChange,
}: {
  teamId: string;
  picked: TeamCandidate[];
  onChange: (people: TeamCandidate[]) => void;
}) {
  const t = useT();
  const token = useToken();
  const [term, setTerm] = useState("");
  const [debounced, setDebounced] = useState("");
  const allRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const handle = window.setTimeout(() => setDebounced(term.trim()), MEMBER_SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(handle);
  }, [term]);

  const candidates = useQuery({
    queryKey: ["teams", teamId, "candidates", debounced],
    queryFn: () => teamsApi.candidates(token!, teamId, debounced),
    enabled: !!token,
    placeholderData: (prev) => prev,
  });

  const rows = candidates.data?.members ?? [];
  const more = Math.max(0, (candidates.data?.total ?? 0) - rows.length);
  const pickedIds = picked.map((c) => c.user_id);
  const visible = rows.map((c) => c.user_id);
  const all = selectAllState(visible, pickedIds);

  useEffect(() => {
    if (allRef.current) allRef.current.indeterminate = all.state === "some";
  }, [all.state]);

  const known = new Map([...picked, ...rows].map((c) => [c.user_id, c]));
  const setIds = (ids: string[]) =>
    onChange(ids.flatMap((id) => { const c = known.get(id); return c ? [c] : []; }));
  const toggle = (id: string) =>
    setIds(pickedIds.includes(id) ? pickedIds.filter((x) => x !== id) : [...pickedIds, id]);
  const nameOf = (c: TeamCandidate) => c.name || c.email || c.user_id;

  return (
    <div className="space-y-2">
      {picked.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {picked.map((c) => (
            <Tag key={c.user_id} className="gap-1 pr-0.5">
              <span className="max-w-48 truncate">{nameOf(c)}</span>
              <Button
                type="button" variant="ghost" size="icon-sm"
                className="h-5 w-5 sm:h-5 sm:w-5"
                onClick={() => toggle(c.user_id)}
                aria-label={t("admin.teams.unpick", { name: nameOf(c) })}
              >
                <XIcon aria-hidden />
              </Button>
            </Tag>
          ))}
        </div>
      )}
      <Field label={t("admin.teams.addMembersHeading")}>
        <Input
          type="search"
          value={term}
          onChange={(e) => setTerm(e.target.value)}
          placeholder={t("admin.teams.memberSearchPlaceholder")}
          aria-label={t("admin.teams.memberSearchLabel")}
          autoComplete="off"
          spellCheck={false}
        />
      </Field>
      {rows.length > 0 && (
        <div className="space-y-1 rounded-md border border-[var(--color-border)] p-2">
          <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b border-[var(--color-border)] pb-1.5">
            <label className="flex cursor-pointer items-center gap-2 text-sm">
              <Checkbox
                ref={allRef}
                checked={all.state === "all"}
                aria-checked={all.state === "some" ? "mixed" : all.state === "all"}
                onChange={() => setIds(toggleAllVisible(visible, pickedIds))}
              />
              <span>{t("mcpTokens.selectAll")}</span>
            </label>
            <span className="text-xs text-[var(--color-muted-foreground)]" aria-live="polite">
              {t("mcpTokens.selectedOf", { count: String(all.ticked), total: String(all.total) })}
            </span>
          </div>
          <div className="max-h-56 space-y-1 overflow-y-auto">
            {rows.map((c) => (
              <label key={c.user_id} className="flex cursor-pointer items-center gap-2 py-1 text-sm">
                <Checkbox checked={pickedIds.includes(c.user_id)} onChange={() => toggle(c.user_id)} />
                <span className="min-w-0 truncate">{nameOf(c)}</span>
                {c.name && c.email && (
                  <span className="min-w-0 truncate text-xs text-[var(--color-muted-foreground)]">{c.email}</span>
                )}
                {c.workspace_role && (
                  <Tag className="ml-auto">{roleLabel(t, c.workspace_role)}</Tag>
                )}
              </label>
            ))}
          </div>
        </div>
      )}
      <div className="text-xs text-[var(--color-muted-foreground)]" aria-live="polite">
        {candidates.data && rows.length === 0 && (debounced
          ? <p>{t("admin.teams.noCandidateMatches", { q: debounced })}</p>
          : <p>{t("admin.teams.noCandidates")}</p>)}
        {more > 0 && <p>{t("admin.teams.moreCandidates", { count: more })}</p>}
      </div>
    </div>
  );
}
