"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { SendIcon } from "lucide-react";

import {
  api, notificationsApi, type NotificationChannel, type RepoOut,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import {
  Disclosure, Field, FULL_SCREEN_ON_PHONE,
} from "@/app/(app)/connections/_components/field";

import { actionFailure, saveFailure } from "./save-failure";

type Kind = NotificationChannel["kind"];

const SEVERITY_OPTIONS = ["info", "warn", "error", "critical"];

// The steps the chat product asks for, as the Alerts page words them. The
// last step there ("In Celmis: …New channel…") is this dialog, so it is left out.
const INSTRUCTIONS: Partial<Record<Kind, string[]>> = {
  slack: [1, 2, 3, 4].map((n) => `alertGuide.out.slack.s${n}`),
  discord: [1, 2, 3].map((n) => `alertGuide.out.discord.s${n}`),
  google_chat: [1, 2, 3].map((n) => `alertGuide.out.googlechat.s${n}`),
};
const URL_PLACEHOLDER: Record<Kind, string> = {
  slack: "https://hooks.slack.com/services/…",
  discord: "https://discord.com/api/webhooks/…",
  google_chat: "https://chat.googleapis.com/v1/spaces/…",
  webhook: "https://",
};

export type ChannelDialogMode =
  | { kind: "new" }
  | { kind: "route"; channel: NotificationChannel };

/**
 * New channel, in two steps: the channel itself (name, kind, URL), then the
 * first route (which event, how severe, which repository). Or, from a row's
 * menu, only the route step for a channel that exists.
 *
 * The API has no way to test a URL before it is saved, so "Save channel"
 * creates it, and the test is offered in the second step.
 */
export function ChannelDialog({
  mode,
  events,
  onOpenChange,
  onCloseAutoFocus,
  onChanged,
}: {
  mode: ChannelDialogMode | null;
  /** Value and label of each event a route can name (kept in page.tsx). */
  events: { v: string; label: string }[];
  onOpenChange: (open: boolean) => void;
  /** Gives focus back to what opened the dialog. */
  onCloseAutoFocus: (event: Event) => void;
  onChanged: () => void;
}) {
  return (
    <Dialog open={mode !== null} onOpenChange={onOpenChange}>
      <DialogContent
        className={cn("sm:max-w-lg", FULL_SCREEN_ON_PHONE)}
        onCloseAutoFocus={onCloseAutoFocus}
      >
        {mode && (
          <DialogBody
            // A different channel or a fresh "new" starts from a clean form.
            key={mode.kind === "route" ? mode.channel.id : "new"}
            mode={mode}
            events={events}
            onClose={() => onOpenChange(false)}
            onChanged={onChanged}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function DialogBody({
  mode,
  events,
  onClose,
  onChanged,
}: {
  mode: ChannelDialogMode;
  events: { v: string; label: string }[];
  onClose: () => void;
  onChanged: () => void;
}) {
  const t = useT();
  const [channel, setChannel] = useState<NotificationChannel | null>(
    mode.kind === "route" ? mode.channel : null,
  );
  const step = channel ? 2 : 1;
  const justCreated = mode.kind === "new" && channel !== null;

  return (
    <>
      <DialogHeader className="pr-8">
        <DialogTitle>
          {mode.kind === "route"
            ? t("admin.notifications.addRouteTitle", { name: mode.channel.name })
            : t("admin.notifications.newChannel")}
        </DialogTitle>
        <DialogDescription>
          {mode.kind === "new" && (
            <span className="mb-1 block text-xs font-medium">
              {t("admin.notifications.stepOf", { n: step })}
              {" · "}
              {step === 1 ? t("admin.notifications.stepChannel") : t("admin.notifications.stepRoute")}
            </span>
          )}
          {step === 1 ? t("admin.notifications.channelStepHint") : t("admin.notifications.routeIntro")}
        </DialogDescription>
      </DialogHeader>
      {step === 1 ? (
        <ChannelStep
          onCancel={onClose}
          onSaved={(c) => {
            setChannel(c);
            onChanged();
          }}
        />
      ) : (
        <RouteStep
          channel={channel!}
          events={events}
          justCreated={justCreated}
          onClose={onClose}
          onChanged={onChanged}
        />
      )}
    </>
  );
}

function ChannelStep({
  onCancel,
  onSaved,
}: {
  onCancel: () => void;
  onSaved: (c: NotificationChannel) => void;
}) {
  const t = useT();
  const token = useToken();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<Kind>("slack");
  const [url, setUrl] = useState("");
  const [error, setError] = useState<string | null>(null);
  // A refusal that is not about the URL (the role): above the buttons.
  const [refused, setRefused] = useState<string | null>(null);

  const create = useMutation({
    mutationFn: () => notificationsApi.createChannel(token!, {
      name: name.trim(), kind, webhook_url: url.trim(), enabled: true, config: {},
    }),
    onSuccess: (c) => {
      toast.success(t("admin.notifications.channelCreated"));
      onSaved(c);
    },
    onError: (e: Error) => {
      const failure = saveFailure(e, t);
      setError(failure.field);
      setRefused(failure.form);
    },
  });

  const steps = INSTRUCTIONS[kind];
  const valid = name.trim().length > 0 && url.trim().length >= 8;
  return (
    <>
      <form
        id="channel-form"
        className="grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!valid) return;
          setError(null);
          setRefused(null);
          create.mutate();
        }}
      >
        <Field id="channel-name" label={t("admin.notifications.nameLabel")}>
          <Input
            id="channel-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t("admin.notifications.namePlaceholder")}
            autoComplete="off"
            required
          />
        </Field>
        <Field id="channel-kind" label={t("admin.notifications.kindLabel")}>
          <Select
            id="channel-kind"
            className="w-full"
            value={kind}
            onChange={(v) => setKind(v as Kind)}
            options={[
              { value: "slack", label: t("admin.notifications.kindSlack") },
              { value: "discord", label: t("admin.notifications.kindDiscord") },
              { value: "google_chat", label: t("admin.notifications.kindGoogleChat") },
              { value: "webhook", label: t("admin.notifications.kindWebhook") },
            ]}
          />
        </Field>
        <Field
          id="channel-url"
          label={t("admin.notifications.webhookUrlLabel")}
          hint={t("admin.notifications.urlSecretHint")}
          error={error}
        >
          <Input
            id="channel-url"
            type="url"
            inputMode="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder={URL_PLACEHOLDER[kind]}
            autoComplete="off"
            spellCheck={false}
            aria-describedby="channel-url-hint channel-url-error"
            aria-invalid={error ? true : undefined}
            required
          />
        </Field>
      </form>

      {steps ? (
        <Disclosure summary={t("admin.notifications.howToGetUrl")}>
          <ol className="list-decimal space-y-1 pl-5 text-sm text-[var(--color-muted-foreground)]">
            {steps.map((k) => (
              <li key={k}>{t(k)}</li>
            ))}
          </ol>
        </Disclosure>
      ) : (
        <p className="text-xs text-[var(--color-muted-foreground)]">
          {t("admin.notifications.webhookKindHint")}
        </p>
      )}

      {refused && (
        <div role="alert">
          <Callout tone="danger">{refused}</Callout>
        </div>
      )}

      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onCancel}>
          {t("common.cancel")}
        </Button>
        <Button type="submit" form="channel-form" loading={create.isPending} disabled={!valid}>
          {t("admin.notifications.saveChannel")}
        </Button>
      </DialogFooter>
    </>
  );
}

function RouteStep({
  channel,
  events,
  justCreated,
  onClose,
  onChanged,
}: {
  channel: NotificationChannel;
  events: { v: string; label: string }[];
  justCreated: boolean;
  onClose: () => void;
  onChanged: () => void;
}) {
  const t = useT();
  const token = useToken();
  const [event, setEvent] = useState("*");
  const [minSev, setMinSev] = useState("info");
  const [repo, setRepo] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  // Shown in the dialog, where it can be read: a toast is gone before the
  // response to a failed test has been.
  const [test, setTest] = useState<{ ok: boolean; detail: string } | null>(null);

  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
  });

  const sendTest = useMutation({
    mutationFn: () => notificationsApi.testChannel(token!, channel.id),
    onSuccess: (r) => setTest(r),
    onError: (e: Error) => setTest({ ok: false, detail: actionFailure(e, t) }),
  });

  const addRoute = useMutation({
    mutationFn: () => notificationsApi.createBinding(token!, {
      channel_id: channel.id,
      repo_slug: repo || null,
      event,
      min_severity: minSev,
      enabled: true,
    }),
    onSuccess: () => {
      toast.success(t("admin.notifications.routeCreated"));
      onChanged();
      onClose();
    },
    onError: (e: Error) => {
      const failure = saveFailure(e, t);
      setError(failure.field);
      setRefused(failure.form);
    },
  });

  return (
    <>
      {justCreated && (
        <Callout tone="success">
          {t("admin.notifications.channelSaved", { name: channel.name })}
        </Callout>
      )}
      {/* A column with gaps, not space-y: the live region below is out of the
          flow and must add no space while it is empty. */}
      <div className="flex flex-col items-start gap-2">
        <Button
          type="button"
          variant="outline"
          // The channel step's Save button is gone once this step replaces
          // it; without this, focus would sit on the dialog itself.
          autoFocus={justCreated}
          loading={sendTest.isPending}
          onClick={() => { setTest(null); sendTest.mutate(); }}
        >
          <SendIcon />
          {sendTest.isPending ? t("admin.notifications.testing") : t("admin.notifications.sendTest")}
        </Button>
        {/* On the page from the start, so the result is spoken when it
            arrives; a failure is also an alert on the callout itself. */}
        <p role="status" className="sr-only">
          {test?.ok ? t("admin.notifications.testSent") : ""}
        </p>
        {test && (
          <div role={test.ok ? undefined : "alert"} className="self-stretch">
            <Callout tone={test.ok ? "success" : "danger"}>
              {test.ok
                ? t("admin.notifications.testSent")
                : t("admin.notifications.testFailed", { message: test.detail })}
            </Callout>
          </div>
        )}
      </div>

      <form
        id="route-form"
        className="grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          setError(null);
          setRefused(null);
          addRoute.mutate();
        }}
      >
        <Field id="route-event" label={t("admin.notifications.eventLabel")}>
          <Select
            id="route-event"
            className="w-full"
            value={event}
            onChange={setEvent}
            options={events.map((o) => ({
              value: o.v,
              label: o.v === "*" ? t("admin.notifications.anyEvent") : t(`admin.notifications.event.${o.v}`),
            }))}
          />
        </Field>
        <Field id="route-severity" label={t("admin.notifications.minSeverityLabel")}>
          <Select
            id="route-severity"
            className="w-full"
            value={minSev}
            onChange={setMinSev}
            options={SEVERITY_OPTIONS.map((s) => ({ value: s, label: t(`admin.notifications.severity.${s}`) }))}
          />
        </Field>
        <Field id="route-repo" label={t("admin.notifications.repoLabel")} error={error}>
          <Select
            id="route-repo"
            className="w-full"
            value={repo}
            onChange={setRepo}
            options={[
              { value: "", label: t("admin.notifications.allRepositories") },
              ...(repos.data ?? []).map((r) => ({ value: r.slug, label: r.full_name })),
            ]}
          />
        </Field>
      </form>

      {refused && (
        <div role="alert">
          <Callout tone="danger">{refused}</Callout>
        </div>
      )}

      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onClose}>
          {justCreated ? t("admin.notifications.skipRoute") : t("common.cancel")}
        </Button>
        <Button type="submit" form="route-form" loading={addRoute.isPending}>
          {t("admin.notifications.addRoute")}
        </Button>
      </DialogFooter>
    </>
  );
}
