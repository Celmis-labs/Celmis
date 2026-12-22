"use client";

/**
 * /claude/{id} — Factory › Sessions › one session.
 *
 * Replays the persisted event log and tails live events over SSE. The
 * session runs server-side: closing this page changes nothing, reopening
 * replays everything (cursor = last event id).
 *
 * The page is an object page with a rail: the header carries the state, the
 * one primary action (Finish and push; Open pull request once there is one)
 * and Stop; the body is the activity and the composer; the rail holds the
 * facts and the result.
 */

import { use, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ExternalLinkIcon } from "lucide-react";

import { api, claudeApi, AGENT_MODELS, type RepoOut } from "@/lib/api";
import { useSSE } from "@/lib/use-sse";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { useIsDesktop } from "@/lib/use-media-query";
import { ActivityLog, type ActivityEntry, type ActivityLabels } from "@/components/activity-log";
import { PageHeader, PageShell, type PageHeaderMenuItem } from "@/components/page-shell";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { DetailRail, DetailRailSection } from "@/components/ui/detail-rail";
import { ErrorState } from "@/components/ui/error-state";
import { KeyValueList, type KeyValueItem } from "@/components/ui/key-value";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusPill } from "@/components/ui/status";
import { cn } from "@/lib/utils";
import { SessionComposer } from "../_components/session-composer";
import { applyFrame, endsOnQuestion, frameTime } from "../_components/session-feed";
import { SessionStatePill } from "../_components/session-state-pill";
import { absoluteTime, isLive, repoName } from "../_components/session-state";

export default function AgentSessionPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { t, locale } = useI18n();
  const token = useToken();
  const qc = useQueryClient();
  const sse = useSSE();
  const desktop = useIsDesktop();
  const { confirm, dialog } = useConfirm();
  const [feed, setFeed] = useState<ActivityEntry[]>([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [finishing, setFinishing] = useState(false);

  // The turn is echoed locally as well as arriving back over the stream: the
  // round trip is a queue put plus a model call, and an input that clears with
  // nothing to show for it reads as a lost message.
  const sendDraft = async () => {
    const text = draft.trim();
    if (!text || sending) return;
    setSending(true);
    try {
      await claudeApi.sendMessage(token!, id, text);
      setDraft("");
      // The stream stopped retrying when the session paused — deliberately,
      // because nothing was coming. This turn is what makes something come.
      wakeRef.current?.();
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setSending(false);
    }
  };
  const attachFile = async (f: File) => {
    setSending(true);
    try {
      const r = await claudeApi.attach(token!, id, f);
      toast.success(t("claude.attached", { path: r.path }));
    } catch (err) {
      toast.error((err as Error).message);
    } finally {
      setSending(false);
    }
  };
  const [retrying, setRetrying] = useState(false);
  const [attempt, setAttempt] = useState(0);
  // The stored log has been replayed (the server says so with `stream_end`).
  const [replayed, setReplayed] = useState(false);
  // Stream state. The tail survives sleep/lock/tab-switch by reconnecting
  // from lastIdRef (?after=), so nothing between the drop and the wake is lost.
  const lastIdRef = useRef(0);
  const doneRef = useRef(false);
  const inFlightRef = useRef(false);
  const deadRef = useRef(false);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const attemptRef = useRef(0);
  const lastFrameRef = useRef(0);
  // When the previous frame of this connection arrived (undefined before the
  // first): the stored log arrives in a burst, and a frame that follows a
  // pause is live (it gets a time in the activity).
  const prevFrameAtRef = useRef<number | undefined>(undefined);
  // Installed by the stream effect; called after a message is sent, because a
  // paused session's stream is closed and only the person typing reopens it.
  const wakeRef = useRef<(() => void) | null>(null);

  const session = useQuery({
    queryKey: ["agent-session", id],
    queryFn: () => claudeApi.session(token!, id),
    enabled: !!token,
    refetchInterval: (q) =>
      q.state.data?.status === "running" || q.state.data?.status === "queued" ? 4000 : false,
  });
  // Repositories are named owner/name; the session only knows the slug. The
  // same read the list page makes, so it is usually already cached.
  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
  });

  useEffect(() => {
    if (!token) return;
    deadRef.current = false;

    const clearTimer = () => {
      if (timerRef.current) clearTimeout(timerRef.current);
      timerRef.current = null;
    };

    const retryLater = () => {
      if (deadRef.current || doneRef.current || timerRef.current) return;
      const delay = Math.min(2000 * 2 ** attemptRef.current++, 15000);
      setRetrying(true);
      setAttempt(attemptRef.current);
      timerRef.current = setTimeout(() => {
        timerRef.current = null;
        void connect();
      }, delay);
    };

    const connect = async () => {
      if (deadRef.current || doneRef.current || inFlightRef.current) return;
      inFlightRef.current = true;
      lastFrameRef.current = Date.now();
      prevFrameAtRef.current = undefined;
      try {
        await sse.send({
          url: claudeApi.streamUrl(id, lastIdRef.current),
          token,
          method: "GET",
          onEvent: (ev, raw, evId) => {
            const n = Number(evId);
            if (Number.isFinite(n) && n > lastIdRef.current) lastIdRef.current = n;
            // The backoff resets on PROGRESS, not on arrival. `stream_end`
            // arrives on every reconnect that finds nothing — so counting it
            // reset the attempt counter each time and the delay never grew
            // past its 2s floor. Measured on a paused session: 36 connections
            // in 75 seconds, one every two seconds, for as long as the tab
            // stayed open.
            if (ev !== "stream_end") attemptRef.current = 0;
            lastFrameRef.current = Date.now();
            setRetrying((r) => (r ? false : r));
            const data = (raw ?? {}) as Record<string, unknown>;
            // A frame that arrives after a pause is live and gets a time; the
            // stored log replays in a burst and does not.
            const now = Date.now();
            const frame = { ev, data, id: evId, at: frameTime(prevFrameAtRef.current, now) };
            prevFrameAtRef.current = now;
            setFeed((f) => applyFrame(f, frame));
            if (ev === "stream_end") setReplayed(true);
            // Terminal — the session is over, so stop reconnecting.
            //
            // `stream_end` is NOT one of those on its own: the server sends it
            // whenever this connection has no live queue, which includes an
            // API restart while the session is still running. Treating it as
            // terminal left the page permanently dead after every deploy. It
            // now carries the session's own status, and only that decides.
            // STOP RETRYING WHEN NOTHING IS COMING. THREE STATES, and the
            // middle one is what a simplification here always loses:
            //
            //   final     — the session cannot continue at all. Stop.
            //   resumable — it continues when somebody types, never on its
            //               own. Stop, and let the composer restart it.
            //   neither   — a RUNNING session whose API restarted under it
            //               (live:false, final:false, resumable:false).
            //               KEEP RETRYING. This is the deploy case, and a
            //               version of this condition that stops on any
            //               `stream_end` leaves every open session page dead
            //               after every deploy — which already happened once,
            //               and is why the server sends the status at all.
            //
            // The loop treated only the first as a reason to stop. Measured
            // on a paused session before the fix: 36 connections in 75
            // seconds, one every two, under an amber "Reconnecting…" badge
            // over a conversation that was perfectly healthy and waiting. One
            // connection in 75 seconds after.
            const stopped =
              ev === "done" || ev === "error" ||
              (ev === "stream_end" &&
                (data.final === true || data.resumable === true));
            const finished =
              ev === "done" || ev === "error" ||
              (ev === "stream_end" && data.final === true);
            if (stopped) {
              doneRef.current = true;
              setRetrying(false);
            }
            if (finished) {
              doneRef.current = true;
              void qc.invalidateQueries({ queryKey: ["agent-session", id] });
              void qc.invalidateQueries({ queryKey: ["agent-sessions"] });
            }
          },
        });
      } finally {
        inFlightRef.current = false;
      }
      // send() resolves on a dropped connection just as it does on a clean
      // end, so only a terminal event above stops the retry loop.
      retryLater();
    };

    void connect();

    // A phone kills background sockets: reconnect the moment the page or the
    // network comes back, without waiting out the backoff.
    const wake = () => {
      if (deadRef.current || doneRef.current) return;
      // A socket dropped while backgrounded often never errors — the read just
      // hangs. The server pings every 15s, so silence past 30s means zombie:
      // abort it and let the send()'s retryLater bring the stream back.
      if (inFlightRef.current) {
        if (Date.now() - lastFrameRef.current > 30000) sse.cancel();
        return;
      }
      clearTimer();
      attemptRef.current = 0;
      void connect();
    };
    wakeRef.current = () => {
      doneRef.current = false;
      wake();
    };
    const onVisibility = () => {
      if (document.visibilityState === "visible") wake();
    };
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("online", wake);

    return () => {
      deadRef.current = true;
      wakeRef.current = null;
      clearTimer();
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("online", wake);
      sse.cancel();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, id]);

  const s = session.data;
  const live = isLive(s?.status);
  // Paused is not finished. There is no process behind it, so the stream is
  // closed and Stop is meaningless — but the composer stays, because sending a
  // message is exactly what wakes it up. Showing this as a dead session was
  // the whole reason a conversation felt one-shot.
  const resumable = s?.status === "paused";
  const asked = endsOnQuestion(feed);

  const names = useMemo(
    () => new Map((repos.data ?? []).map((r) => [r.slug, r.full_name] as const)),
    [repos.data],
  );

  const stop = async () => {
    // Work that was not pushed is lost, so the button in the dialog is the
    // danger one. The header's Stop itself is not red.
    const ok = await confirm({
      title: t("claude.stopConfirm.title"),
      description: t("claude.stopConfirm.body"),
      confirmLabel: t("claude.stop"),
      danger: true,
    });
    if (!ok) return;
    try {
      await claudeApi.stop(token!, id);
      toast.info(t("claude.stopping"));
    } catch (e) {
      toast.error((e as Error).message);
    }
  };
  // Finish is the ordinary end of a conversation: no more turns, then push and
  // open the PR. Stop stays the abrupt one.
  const finish = async () => {
    setFinishing(true);
    try {
      await claudeApi.finish(token!, id);
      toast.info(t("claude.finishing"));
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setFinishing(false);
    }
  };

  const labels: ActivityLabels = useMemo(() => ({
    region: t("claude.activity.region"),
    you: t("claude.activity.you"),
    agent: t("claude.activity.agent"),
    input: t("claude.activity.input"),
    result: t("claude.activity.result"),
    failed: t("runState.failed"),
    jumpToLatest: t("claude.activity.jump"),
    jumpToLatestNew: (count) => t("claude.activity.jumpNew", { count }),
    showEarlier: (count) => t("claude.activity.earlier", { count }),
    toolRun: (count, list) => t("claude.activity.toolRun", { count, names: list }),
    empty: t("claude.noEvents"),
    waiting: t("claude.waiting"),
  }), [t]);

  const reposOf = (s?.repo_slugs?.length ? s.repo_slugs : s ? [s.repo_slug] : []).map((slug) => repoName(slug, names));
  const modelLabel = !s ? "" : !s.model ? t("claude.modelDefault")
    : (AGENT_MODELS as readonly string[]).includes(s.model) ? t(`claude.model.${s.model}`) : s.model;
  const facts: KeyValueItem[] = s ? [
    { key: t("claude.rail.repo"), value: reposOf.join(", "), mono: true },
    { key: t("claude.rail.mode"), value: t(s.mode === "workflow" ? "claude.mode.workflow" : "claude.mode.standard") },
    { key: t("claude.rail.model"), value: modelLabel },
    ...(s.created_by ? [{ key: t("claude.rail.by"), value: s.created_by }] : []),
    { key: t("claude.rail.started"), value: absoluteTime(s.created_at, locale) },
  ] : [];
  const link = (href: string, text: string) => (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className="inline-flex items-center gap-1 rounded-sm font-medium text-[var(--color-primary)] hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)]"
    >
      {text}
      <ExternalLinkIcon aria-hidden className="size-3.5" />
      <span className="sr-only">{t("claude.opensInNewTab")}</span>
    </a>
  );
  const result = s?.result;
  const outcome: KeyValueItem[] = result?.branch ? [
    { key: t("claude.rail.branch"), value: result.branch, mono: true, copy: true },
    ...(result.pr_url ? [{ key: t("claude.rail.pr"), value: link(result.pr_url, t("claude.openPullRequest")) }] : []),
    ...(!result.pr_url && result.compare_url
      ? [{ key: t("claude.rail.compare"), value: link(result.compare_url, t("claude.compareOnHost")) }] : []),
    ...(result.commit ? [{ key: t("claude.rail.commit"), value: result.commit.slice(0, 10), mono: true, copy: result.commit }] : []),
  ] : [];

  // The one primary action: finish while there is a conversation to finish,
  // the pull request once there is one.
  const prHref = result?.pr_url || result?.compare_url;
  const primary = live ? (
    <Button type="button" loading={finishing} onClick={() => void finish()}>
      {t("claude.finishPush")}
    </Button>
  ) : prHref ? (
    <a href={prHref} target="_blank" rel="noreferrer" className={buttonVariants()}>
      {t(result?.pr_url ? "claude.openPullRequest" : "claude.compareOnHost")}
      <ExternalLinkIcon aria-hidden />
    </a>
  ) : undefined;
  const stopButton = (
    <Button type="button" variant="outline" onClick={() => void stop()}>
      {t("claude.stop")}
    </Button>
  );
  // Stop sits in the header on a desktop and in the overflow menu on a phone,
  // where the header has room for one button.
  const overflow: PageHeaderMenuItem[] | undefined =
    live && !desktop ? [{ key: "stop", label: t("claude.stop"), onSelect: () => void stop() }] : undefined;

  const statusLine = retrying
    ? t("claude.reconnectingAttempt", { count: attempt })
    : live && feed.length === 0
      ? t("claude.connecting")
      : s && !live && !resumable
        ? t("claude.ended")
        : undefined;

  // Only when there is nothing to show: a failed background poll keeps the
  // page and the data it already has.
  if (session.isError && !session.data) {
    return (
      <PageShell width="wide">
        <PageHeader
          variant="current"
          backHref="/claude"
          backLabel={t("claude.backToSessions")}
          title={t("claude.session.fallback")}
        />
        <ErrorState
          error={session.error}
          onRetry={() => session.refetch()}
          retrying={session.isFetching}
          notFound={{ object: t("claude.session.noun"), backHref: "/claude", backLabel: t("claude.backToSessions") }}
        />
      </PageShell>
    );
  }

  return (
    <PageShell width="wide">
      <PageHeader
        variant="current"
        backHref="/claude"
        backLabel={t("claude.backToSessions")}
        title={s ? s.title || s.prompt : t("claude.session.fallback")}
        loading={!s}
        status={s && (
          <span className="flex flex-wrap items-center gap-2">
            <SessionStatePill status={s.status} askedAQuestion={asked} />
            {retrying && (
              <StatusPill
                status="deferred"
                label={t("claude.reconnectingAttempt", { count: attempt })}
                icon
              />
            )}
          </span>
        )}
        secondary={live && desktop ? [stopButton] : undefined}
        primary={primary}
        overflow={overflow}
      />

      <div className="flex flex-col gap-6 lg:flex-row lg:items-start">
        <DetailRail title={t("claude.rail.title")} className="lg:order-last">
          {s ? (
            <>
              <KeyValueList items={facts} />
              {outcome.length > 0 && (
                <DetailRailSection title={t("claude.rail.result")}>
                  <KeyValueList items={outcome} />
                </DetailRailSection>
              )}
            </>
          ) : (
            <div className="space-y-2" aria-hidden>
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-5/6" />
              <Skeleton className="h-4 w-2/3" />
            </div>
          )}
        </DetailRail>

        <div className="min-w-0 flex-1 space-y-4">
          <ActivityLog
            entries={feed}
            labels={labels}
            locale={locale}
            loading={!s || live || !replayed}
            statusLine={statusLine}
            scrollClassName="min-h-48 max-h-[50dvh] lg:max-h-[calc(100dvh-19rem)]"
          />

          {s?.error && <Callout tone="danger" variant="soft">{s.error}</Callout>}

          {(live || resumable) && (
            // The whole point of the composer: a session is a conversation, so
            // there has to be somewhere to say the next thing. Sticky at the
            // bottom, because the log grows and the input must not walk away.
            <div className={cn(
              "sticky bottom-0 z-10 -mx-4 bg-[var(--color-background)]/95 px-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-2 backdrop-blur",
              "sm:-mx-8 sm:px-8 lg:mx-0 lg:px-0",
            )}>
              <SessionComposer
                value={draft}
                onChange={setDraft}
                onSend={sendDraft}
                busy={sending}
                placeholder={t("claude.composerPlaceholder")}
                sendLabel={t("claude.send")}
                attachHint={t("claude.attachHint")}
                enterHint={t("claude.enterHint")}
                hint={resumable ? t("claude.resumeHint") : undefined}
                onAttach={attachFile}
              />
            </div>
          )}
        </div>
      </div>
      {dialog}
    </PageShell>
  );
}
