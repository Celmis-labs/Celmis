"use client";

/**
 * How to actually connect auto-review.
 *
 * The feature had two undiscoverable values — the URL to POST to and the
 * shared secret — and no screen said either. So it did not look unconfigured,
 * it looked broken: every delivery, correct ones included, came back 500
 * "Webhook secret not configured", and the only place that said so was a
 * server log.
 *
 * The other half of why this page exists: the alternative, polling, cannot
 * work here. It reads the token owner's GitHub notification INBOX, which
 * fine-grained tokens cannot access at all (403), and which never reports
 * your own pull requests. That is stated plainly below rather than left for
 * somebody to rediscover.
 *
 * Everything shown comes from the server: the URL is built from the request
 * the browser made, so it is right on a bare IP and behind a domain without
 * anybody configuring a base URL.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckIcon, CopyIcon, KeyIcon, RefreshCwIcon, TriangleAlertIcon } from "lucide-react";
import { toast } from "sonner";

import Link from "next/link";
import { api, reviewDefaultsApi, type RepoOut } from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { copyText } from "@/components/ui/copy-text";
import { StatusPill } from "@/components/ui/status";
import {
  Card, CardContent, CardDescription, CardHeader, CardTitle,
} from "@/components/ui/card";
import { InlineHelp } from "@/components/ui/inline-help";

type Setup = {
  provider: string;
  url: string;
  configured: boolean;
  events: string[];
  header: string;
  scheme: string;
};

const LABEL: Record<string, string> = {
  github: "GitHub",
  gitlab: "GitLab",
  bitbucket: "Bitbucket",
};

/** Where each provider hides the webhook form. Saves a search every time. */
const WHERE: Record<string, string> = {
  github: "Settings → Webhooks → Add webhook",
  gitlab: "Settings → Webhooks → Add new webhook",
  bitbucket: "Repository settings → Webhooks → Add webhook",
};

/** What the secret field is called there — it differs, and guessing wastes a try. */
const FIELD: Record<string, string> = {
  github: "Secret",
  gitlab: "Secret token",
  bitbucket: "Secret",
};

/** Copies `value`, and says whether it worked: the tick on the button is
 *  not seen by everyone, so the result is also put in a live region. */
function useCopy(value: string) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const copy = async () => {
    const ok = await copyText(value);
    setState(ok ? "copied" : "failed");
    setTimeout(() => setState("idle"), ok ? 1500 : 4000);
  };
  return { copied: state === "copied", failed: state === "failed", copy };
}

/** Always on the page, so a change to it is spoken. */
function CopyStatus({ copied, failed }: { copied: boolean; failed: boolean }) {
  const t = useT();
  return (
    <span role="status" className="sr-only">
      {copied ? t("ui.forms.code.copied") : failed ? t("ui.forms.code.failed") : ""}
    </span>
  );
}

function Copyable({ value, label }: { value: string; label: string }) {
  const { copied, failed, copy } = useCopy(value);
  return (
    <div className="flex items-center gap-2">
      <code className="min-w-0 flex-1 truncate rounded-md border border-[var(--color-border)] bg-[var(--color-muted)]/30 px-2 py-1.5 text-xs">
        {value}
      </code>
      <Button
        size="sm" variant="outline" className="h-8 shrink-0"
        title={label} aria-label={label}
        onClick={() => void copy()}
      >
        {copied ? <CheckIcon aria-hidden className="h-3.5 w-3.5" /> : <CopyIcon aria-hidden className="h-3.5 w-3.5" />}
      </Button>
      <CopyStatus copied={copied} failed={failed} />
    </div>
  );
}

/** The setups for the three code hosts, as the server describes them. Shared
 *  with the Connections rows, which show whether auto-review has a webhook. */
export function useWebhookSetups() {
  const token = useToken();
  return useQuery({
    queryKey: ["webhook-setup"],
    queryFn: () => api<Setup[]>("/api/webhooks", { token }),
    enabled: !!token,
  });
}

/** A value that is to be pasted somewhere else: wraps instead of cutting off,
 *  and copies with one press. */
function CodeBlock({ value, label }: { value: string; label: string }) {
  const { copied, failed, copy } = useCopy(value);
  return (
    <div className="flex items-start gap-2">
      <code className="min-w-0 flex-1 break-all rounded-md border border-[var(--color-border)] bg-[var(--color-muted)] px-2.5 py-2 text-xs leading-5">
        {value}
      </code>
      <Button
        size="icon-sm" variant="outline" className="shrink-0"
        title={label} aria-label={label}
        onClick={() => void copy()}
      >
        {copied ? <CheckIcon aria-hidden /> : <CopyIcon aria-hidden />}
      </Button>
      <CopyStatus copied={copied} failed={failed} />
    </div>
  );
}

/**
 * Auto-review setup for ONE code host, for a side panel: generate (or rotate)
 * the secret, the payload URL, what to subscribe to, and how a delivery is
 * checked. The secret is shown in full exactly once, held here until the panel
 * is closed.
 */
export function WebhookPanel({ provider }: { provider: string }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const [secret, setSecret] = useState<string | null>(null);
  const setups = useWebhookSetups();
  const s = (setups.data ?? []).find((x) => x.provider === provider);

  const defaults = useQuery({
    queryKey: ["review-defaults"],
    queryFn: () => reviewDefaultsApi.get(token!),
    enabled: !!token,
  });
  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
  });
  const branches = defaults.data
    ? ((defaults.data.effective?.target_branches as string[] | undefined) ?? [])
    : null;
  const overrides = (repos.data ?? []).filter(
    (r) => r.provider === provider && r.target_branches_source === "repo",
  ).length;

  const rotate = useMutation({
    mutationFn: () =>
      api<{ provider: string; secret: string; url: string }>(
        `/api/webhooks/${provider}/secret`, { method: "POST", token }),
    onSuccess: (data) => {
      setSecret(data.secret);
      void qc.invalidateQueries({ queryKey: ["webhook-setup"] });
      toast.success(t("webhooks.generated", { provider: LABEL[provider] }));
    },
    onError: (e) => toast.error((e as Error).message),
  });

  if (setups.isError) {
    return (
      <Callout tone="danger">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span>{t("common.loadError")}</span>
          <Button size="sm" variant="outline" onClick={() => setups.refetch()}>
            {t("common.retry")}
          </Button>
        </div>
      </Callout>
    );
  }
  if (!s) {
    return <p role="status" className="text-sm text-[var(--color-muted-foreground)]">{t("common.loading")}</p>;
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <StatusPill
          status={s.configured ? "success" : "skipped"}
          label={s.configured ? t("webhooks.configured") : t("webhooks.notConfigured")}
          icon
        />
        <Button
          variant={s.configured ? "outline" : "default"}
          loading={rotate.isPending}
          onClick={() => rotate.mutate()}
        >
          <RefreshCwIcon />
          {s.configured ? t("webhooks.rotate") : t("webhooks.generate")}
        </Button>
      </div>

      <ol className="list-decimal space-y-4 pl-5 text-sm marker:text-[var(--color-muted-foreground)]">
        <li className="pl-1">{t("webhooks.stepOpen", { where: WHERE[s.provider] })}</li>
        <li className="space-y-1.5 pl-1">
          <div>{t("webhooks.stepUrl")}</div>
          <CodeBlock value={s.url} label={t("webhooks.copyUrl")} />
        </li>
        <li className="space-y-1.5 pl-1">
          <div>{t("webhooks.stepSecret", { field: FIELD[s.provider] })}</div>
          {secret ? (
            <>
              <CodeBlock value={secret} label={t("webhooks.copySecret")} />
              <Callout tone="warning" className="flex items-start gap-1.5">
                <TriangleAlertIcon aria-hidden className="mt-0.5 size-3.5 shrink-0" />
                {t("webhooks.shownOnce")}
              </Callout>
            </>
          ) : (
            <p className="text-xs text-[var(--color-muted-foreground)]">
              {s.configured ? t("webhooks.secretHidden") : t("webhooks.secretMissing")}
            </p>
          )}
        </li>
        <li className="space-y-1.5 pl-1">
          <div>{t("webhooks.stepEvents", { events: "" }).trim()}</div>
          <div className="flex flex-wrap gap-1.5">
            {s.events.map((e) => (
              <code key={e} className="rounded-md bg-[var(--color-secondary)] px-1.5 py-0.5 text-xs">
                {e}
              </code>
            ))}
          </div>
        </li>
      </ol>

      {branches && (
        <p className="text-sm text-[var(--color-muted-foreground)]">
          {branches.length === 0
            ? t("webhooks.reviewsAllBranches")
            : t("webhooks.reviewsBranches", { branches: branches.join(", ") })}
          {overrides > 0 && (
            <>
              {" "}
              {t("webhooks.reposOverride", { count: overrides })}{" "}
              <Link href="/reviews" className="underline underline-offset-2">
                {t("webhooks.seeAutoReviewList")}
              </Link>
            </>
          )}
        </p>
      )}

      <InlineHelp question={t("webhooks.howVerified")}>
        {t("webhooks.howVerifiedBody", { header: s.header, scheme: s.scheme })}
      </InlineHelp>
    </div>
  );
}

export function WebhookSetup() {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  //: The secret is returned in full exactly once, so it is held here until the
  //: page is left. Nothing can read it back out of the store afterwards.
  const [fresh, setFresh] = useState<Record<string, string>>({});

  const setups = useQuery({
    queryKey: ["webhook-setup"],
    queryFn: () => api<Setup[]>("/api/webhooks", { token }),
    enabled: !!token,
  });

  // Which base branches a delivery is reviewed for: the workspace layer of the
  // same `target_branches` setting, plus the repositories that override it.
  const defaults = useQuery({
    queryKey: ["review-defaults"],
    queryFn: () => reviewDefaultsApi.get(token!),
    enabled: !!token,
  });
  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
  });
  const workspaceBranches = defaults.data
    ? ((defaults.data.effective?.target_branches as string[] | undefined) ?? [])
    : null;

  const rotate = useMutation({
    mutationFn: (provider: string) =>
      api<{ provider: string; secret: string; url: string }>(
        `/api/webhooks/${provider}/secret`, { method: "POST", token }),
    onSuccess: (data) => {
      setFresh((cur) => ({ ...cur, [data.provider]: data.secret }));
      void qc.invalidateQueries({ queryKey: ["webhook-setup"] });
      toast.success(t("webhooks.generated", { provider: LABEL[data.provider] }));
    },
    onError: (e) => toast.error((e as Error).message),
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <KeyIcon className="h-4 w-4" /> {t("webhooks.title")}
        </CardTitle>
        <CardDescription>{t("webhooks.subtitle")}</CardDescription>
        {/* The question that otherwise costs an afternoon: people turn on
            "auto-review", nothing happens, and nothing anywhere says why. */}
        <InlineHelp className="mt-1" question={t("webhooks.whyNotPolling")}>
          {t("webhooks.whyNotPollingBody")}
        </InlineHelp>
      </CardHeader>
      <CardContent className="space-y-5">
        {(setups.data ?? []).map((s) => {
          const secret = fresh[s.provider];
          return (
            <div key={s.provider} className="rounded-lg border border-[var(--color-border)] p-4">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 font-medium">
                  {LABEL[s.provider]}
                  {s.configured ? (
                    <Badge variant="success" className="text-2xs">
                      {t("webhooks.configured")}
                    </Badge>
                  ) : (
                    <Badge variant="outline" className="text-2xs">
                      {t("webhooks.notConfigured")}
                    </Badge>
                  )}
                </div>
                <Button
                  size="sm" variant={s.configured ? "outline" : "default"}
                  disabled={rotate.isPending}
                  onClick={() => rotate.mutate(s.provider)}
                >
                  <RefreshCwIcon className={`mr-1 h-3.5 w-3.5 ${rotate.isPending ? "animate-spin" : ""}`} />
                  {s.configured ? t("webhooks.rotate") : t("webhooks.generate")}
                </Button>
              </div>

              <ol className="space-y-3 text-sm">
                <li>
                  <div className="mb-1 text-[var(--color-muted-foreground)]">
                    1. {t("webhooks.stepOpen", { where: WHERE[s.provider] })}
                  </div>
                </li>
                <li>
                  <div className="mb-1 text-[var(--color-muted-foreground)]">
                    2. {t("webhooks.stepUrl")}
                  </div>
                  <Copyable value={s.url} label={t("webhooks.copyUrl")} />
                </li>
                <li>
                  <div className="mb-1 text-[var(--color-muted-foreground)]">
                    3. {t("webhooks.stepSecret", { field: FIELD[s.provider] })}
                  </div>
                  {secret ? (
                    <>
                      <Copyable value={secret} label={t("webhooks.copySecret")} />
                      {/* Shown once, and saying so is the difference between
                          copying it now and generating a second one later. */}
                      <p className="mt-1 flex items-start gap-1.5 text-xs text-[var(--color-warning)]">
                        <TriangleAlertIcon aria-hidden className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                        {t("webhooks.shownOnce")}
                      </p>
                    </>
                  ) : (
                    <p className="text-xs text-[var(--color-muted-foreground)]">
                      {s.configured ? t("webhooks.secretHidden") : t("webhooks.secretMissing")}
                    </p>
                  )}
                </li>
                <li>
                  <div className="text-[var(--color-muted-foreground)]">
                    4. {t("webhooks.stepEvents", { events: s.events.join(", ") })}
                  </div>
                </li>
              </ol>

              {workspaceBranches && (
                <p className="mt-3 text-sm text-[var(--color-muted-foreground)]">
                  {workspaceBranches.length === 0
                    ? t("webhooks.reviewsAllBranches")
                    : t("webhooks.reviewsBranches", { branches: workspaceBranches.join(", ") })}
                  {(() => {
                    const n = (repos.data ?? []).filter(
                      (r) => r.provider === s.provider && r.target_branches_source === "repo",
                    ).length;
                    return n > 0 ? (
                      <>
                        {" "}
                        {t("webhooks.reposOverride", { count: n })}{" "}
                        <Link href="/reviews" className="underline underline-offset-2">
                          {t("webhooks.seeAutoReviewList")}
                        </Link>
                      </>
                    ) : null;
                  })()}
                </p>
              )}

              <InlineHelp className="mt-3" question={t("webhooks.howVerified")}>
                {t("webhooks.howVerifiedBody", { header: s.header, scheme: s.scheme })}
              </InlineHelp>
            </div>
          );
        })}
        {setups.isPending && (
          <p className="text-sm text-[var(--color-muted-foreground)]">{t("common.loading")}</p>
        )}
      </CardContent>
    </Card>
  );
}
