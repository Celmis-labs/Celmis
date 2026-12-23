"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * The workspace's tracker connections and linked people
 * (`/api/factory/trackers`, `/api/factory/tracker-links`).
 *
 * Drawn only for the people who give access (the owner, the superadmin:
 * `can_grant`); the server decides again. A token and a webhook secret are
 * typed in and never shown: the server says only whether one is stored, and
 * an empty field keeps it. People are linked by their tracker account id,
 * never by e-mail.
 */

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LinkIcon } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import {
  factoryWriteApi, type TrackerConnection, type TrackerIn,
} from "@/ee/factory/factory-api";
import type { FactoryStatusDoc } from "@/lib/factory";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

/** Product names: the same in every language. */
const SOURCE_NAMES: Record<string, string> = {
  jira_cloud: "Jira Cloud",
  jira_dc: "Jira Data Center",
  linear: "Linear",
  github_issue: "GitHub",
  gitlab_issue: "GitLab",
};
const JIRA = new Set(["jira_cloud", "jira_dc"]);
const TRACKERS_KEY = ["factory-trackers"];
const LINKS_KEY = ["factory-tracker-links"];

function blank(c: TrackerConnection | undefined): TrackerIn {
  return {
    base_url: c?.base_url ?? "", site: c?.site ?? "", bot_account_id: c?.bot_account_id ?? "",
    bot_name: c?.bot_name ?? "", email: c?.email ?? "", trigger_label: c?.trigger_label ?? "celmis",
    repo_slugs: c?.repo_slugs ?? [], poll_minutes: c?.poll_minutes ?? 0, token: "",
    webhook_secret: "",
  };
}

export function TrackerSettings({ status }: { status: FactoryStatusDoc }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  if (!status.can_grant || !status.licensed) return null;
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <LinkIcon aria-hidden className="size-4" />
        {t("factory.trackers.open")}
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{t("factory.trackers.title")}</DialogTitle>
            <DialogDescription>{t("factory.trackers.intro")}</DialogDescription>
          </DialogHeader>
          {open && <TrackerForms />}
        </DialogContent>
      </Dialog>
    </>
  );
}

function TrackerForms() {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const trackers = useQuery({
    queryKey: TRACKERS_KEY, queryFn: () => factoryWriteApi.trackers(token!), enabled: !!token,
  });
  const sources = trackers.data?.sources ?? Object.keys(SOURCE_NAMES);
  const [source, setSource] = useState("jira_cloud");
  const current = trackers.data?.connections.find((c) => c.source === source);
  const ownSecrets = (trackers.data?.own_secrets ?? []).includes(source);
  const [form, setForm] = useState<TrackerIn>(blank(undefined));
  // The form follows the tracker picked and what the server last said of it.
  useEffect(() => setForm(blank(current)), [current, source]);
  const set = (k: keyof TrackerIn) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  const save = useMutation({
    mutationFn: () => factoryWriteApi.saveTracker(token!, source, {
      ...form,
      poll_minutes: Number(form.poll_minutes) || 0,
      repo_slugs: String(form.repo_slugs).split(",").map((s) => s.trim()).filter(Boolean),
    }),
    onSuccess: () => {
      toast.success(t("factory.trackers.saved"));
      qc.invalidateQueries({ queryKey: TRACKERS_KEY });
    },
    onError: (e: Error) => toast.error(e.message || t("factory.trackers.failed")),
  });
  const remove = useMutation({
    mutationFn: () => factoryWriteApi.removeTracker(token!, source),
    onSuccess: () => {
      toast.success(t("factory.trackers.removed"));
      qc.invalidateQueries({ queryKey: TRACKERS_KEY });
    },
    onError: (e: Error) => toast.error(e.message || t("factory.trackers.failed")),
  });

  const field = (id: keyof TrackerIn, label: string, type = "text", hint?: string) => (
    <div className="grid gap-1">
      <Label htmlFor={`tracker-${id}`}>{label}</Label>
      <Input id={`tracker-${id}`} type={type} value={String(form[id] ?? "")}
        onChange={set(id)} placeholder={hint} autoComplete="off" />
    </div>
  );
  const kept = t("factory.trackers.keep");

  return (
    <div className="grid gap-6">
      <section className="grid gap-3">
        <div className="grid gap-1">
          <Label id="tracker-source">{t("factory.trackers.source")}</Label>
          <Select aria-labelledby="tracker-source" value={source} onChange={setSource}
            options={sources.map((s) => ({
              value: s, label: SOURCE_NAMES[s] ?? s,
              hint: trackers.data?.connections.some((c) => c.source === s) ? "✓" : undefined,
            }))} />
        </div>
        {JIRA.has(source) && field("base_url", t("factory.trackers.siteUrl"), "url",
          "https://acme.atlassian.net")}
        {source === "linear" && field("site", t("factory.trackers.org"))}
        {field("bot_account_id", t("factory.trackers.botId"))}
        {source !== "jira_cloud" && field("bot_name", t("factory.trackers.botName"))}
        {source === "jira_cloud" && field("email", t("factory.trackers.email"), "email")}
        {field("trigger_label", t("factory.trackers.label"))}
        {(JIRA.has(source) || source === "linear") && field(
          "repo_slugs", t("factory.trackers.repos"), "text", "github_acme-shop, gitlab_acme-api")}
        {(JIRA.has(source) || source === "linear") &&
          field("poll_minutes", t("factory.trackers.poll"), "number")}
        {ownSecrets && field("token", t("factory.trackers.token"), "password",
          current?.has_token ? kept : undefined)}
        {ownSecrets && field("webhook_secret", t("factory.trackers.secret"), "password",
          current?.has_webhook_secret ? kept : undefined)}
        {current && (
          <p className="text-sm text-muted-foreground">
            {t("factory.trackers.webhook")}: <code>{current.webhook_path}</code>
          </p>
        )}
        <div className="flex gap-2">
          <Button onClick={() => save.mutate()} loading={save.isPending}>
            {t("factory.trackers.save")}
          </Button>
          {current && (
            <Button variant="outline" onClick={() => remove.mutate()} loading={remove.isPending}>
              {t("factory.trackers.remove")}
            </Button>
          )}
        </div>
      </section>
      <LinkedPeople source={source} site={current?.site ?? ""} />
    </div>
  );
}

function LinkedPeople({ source, site }: { source: string; site: string }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const links = useQuery({
    queryKey: LINKS_KEY, queryFn: () => factoryWriteApi.links(token!), enabled: !!token,
  });
  const people = useQuery({
    queryKey: ["factory-people"], queryFn: () => factoryWriteApi.people(token!), enabled: !!token,
  });
  const [account, setAccount] = useState("");
  const [member, setMember] = useState("");
  const done = (key: string) => () => {
    toast.success(t(key));
    setAccount("");
    qc.invalidateQueries({ queryKey: LINKS_KEY });
  };
  const fail = (e: Error) => toast.error(e.message || t("factory.trackers.failed"));
  const link = useMutation({
    mutationFn: () => factoryWriteApi.link(token!, { source, site, account_id: account,
      user_id: member }),
    onSuccess: done("factory.trackers.linked"), onError: fail,
  });
  const unlink = useMutation({
    mutationFn: (account_id: string) =>
      factoryWriteApi.unlink(token!, { source, site, account_id }),
    onSuccess: done("factory.trackers.unlinked"), onError: fail,
  });
  const here = (links.data?.links ?? []).filter((l) => l.source === source && l.site === site);

  return (
    <section className="grid gap-3">
      <h3 className="text-sm font-semibold">{t("factory.trackers.people")}</h3>
      <p className="text-sm text-muted-foreground">{t("factory.trackers.peopleIntro")}</p>
      {here.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("factory.trackers.noLinks")}</p>
      ) : (
        <ul className="grid gap-1 text-sm">
          {here.map((l) => (
            <li key={l.account_id} className="flex items-center justify-between gap-2">
              <span><code>{l.account_id}</code> → {l.user?.name ?? "—"}</span>
              <Button size="sm" variant="ghost" onClick={() => unlink.mutate(l.account_id)}>
                {t("factory.trackers.unlink")}
              </Button>
            </li>
          ))}
        </ul>
      )}
      <div className="grid gap-2 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
        <div className="grid gap-1">
          <Label htmlFor="tracker-account">{t("factory.trackers.account")}</Label>
          <Input id="tracker-account" value={account} autoComplete="off"
            onChange={(e) => setAccount(e.target.value)} />
        </div>
        <div className="grid gap-1">
          <Label id="tracker-member">{t("factory.trackers.member")}</Label>
          <Select aria-labelledby="tracker-member" value={member} onChange={setMember}
            options={(people.data?.people ?? []).map((p) => ({ value: p.id, label: p.name }))} />
        </div>
        <Button onClick={() => link.mutate()} loading={link.isPending}
          disabled={!site || !account.trim() || !member}>
          {t("factory.trackers.link")}
        </Button>
      </div>
    </section>
  );
}
