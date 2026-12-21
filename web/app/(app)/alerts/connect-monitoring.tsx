"use client";

/**
 * "Connect monitoring": everything needed to make alerts arrive, kept off the
 * page so the list is the first thing on it.
 *
 *   Ingest URL     a secret that exists only once it is created; shown on
 *                  request, copied, rotated. Workspace administrators only
 *                  (the API enforces it; this only decides what to draw).
 *   Grafana        the menu path in Grafana, which our own code cannot tell.
 *   Plain JSON     the generic payload, with a request to copy.
 *   Chat channels  sending alerts on to Slack, Discord or Google Chat. These
 *                  steps belong to Notification channels and move there once
 *                  that page has them; until then they live here, out of the
 *                  way, with a link to where channels are made.
 */

import * as React from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ArrowRightIcon, RefreshCwIcon } from "lucide-react";

import { alertsApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { CodeBlock } from "@/components/ui/code-block";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { ErrorState } from "@/components/ui/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

import { curlExample, ingestUrl } from "./alerts-logic";

/** The query of the ingest URL. Shared with the page, which reads it (for a
 *  workspace administrator, while the list is empty) to tell "not connected"
 *  from "nothing received yet". */
export const INGEST_KEY = ["alerts-ingest-token"] as const;

/** i18n stem → number of numbered steps under it (alertGuide.*). */
const GRAFANA = { stem: "alertGuide.in.grafana", steps: 4 };
const PLAIN = { stem: "alertGuide.in.curl", steps: 3 };
const CHAT = [
  { stem: "alertGuide.out.slack", steps: 5 },
  { stem: "alertGuide.out.discord", steps: 4 },
  { stem: "alertGuide.out.googlechat", steps: 4 },
];

function Steps({ stem, steps }: { stem: string; steps: number }) {
  const t = useT();
  return (
    <ol className="list-decimal space-y-1.5 pl-5 text-sm text-[var(--color-muted-foreground)]">
      {Array.from({ length: steps }, (_, i) => (
        <li key={i} className="wrap-anywhere">{t(`${stem}.s${i + 1}`)}</li>
      ))}
    </ol>
  );
}

export function ConnectMonitoringDialog({
  open,
  onOpenChange,
  canManage,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Workspace administrator; `undefined` while the membership loads. */
  canManage: boolean | undefined;
}) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const [revealed, setRevealed] = React.useState(false);
  const headingId = React.useId();

  const ingest = useQuery({
    queryKey: INGEST_KEY,
    queryFn: () => alertsApi.ingestToken(token!),
    enabled: !!token && revealed && canManage !== false,
    retry: false,
  });
  const create = useMutation({
    mutationFn: () => alertsApi.createIngestToken(token!),
    onSuccess: (data) => {
      qc.setQueryData(INGEST_KEY, data);
      setRevealed(true);
    },
    onError: (e) => toast.error((e as Error).message),
  });

  // Hide the URL again whenever the dialog closes: a secret is shown on request.
  const changeOpen = (next: boolean) => {
    if (!next) setRevealed(false);
    onOpenChange(next);
  };

  // The page may already know there is no URL (it asked, for its empty state):
  // then there is nothing to reveal, only to create.
  const knownMissing = ingest.isSuccess && ingest.data === null;
  const url = revealed && typeof window !== "undefined"
    ? ingestUrl(window.location.origin, ingest.data?.ingest_path)
    : null;

  let ingestBody: React.ReactNode;
  if (canManage === false) {
    ingestBody = (
      <p className="text-sm text-[var(--color-muted-foreground)]">{t("alerts.connect.adminOnly")}</p>
    );
  } else if (!revealed && !knownMissing) {
    ingestBody = (
      <Button size="sm" variant="outline" onClick={() => setRevealed(true)}>
        {t("alerts.showIngest")}
      </Button>
    );
  } else if (ingest.isPending && !knownMissing) {
    ingestBody = <Skeleton className="h-11 w-full" />;
  } else if (ingest.isError) {
    ingestBody = <ErrorState error={ingest.error} onRetry={() => void ingest.refetch()} retrying={ingest.isFetching} />;
  } else if (url) {
    ingestBody = (
      <div className="space-y-2">
        <CodeBlock code={url} label={t("alerts.connect.urlLabel")} />
        <Button size="sm" variant="outline" loading={create.isPending} onClick={() => create.mutate()}>
          <RefreshCwIcon aria-hidden /> {t("alerts.rotate")}
        </Button>
        <p className="text-xs text-[var(--color-muted-foreground)]">{t("alerts.connect.rotateHint")}</p>
      </div>
    );
  } else {
    ingestBody = (
      <Button size="sm" loading={create.isPending} onClick={() => create.mutate()}>
        {t("alerts.createIngest")}
      </Button>
    );
  }

  return (
    <Dialog open={open} onOpenChange={changeOpen}>
      <DialogContent size="md" className="overflow-y-auto sm:max-h-[85dvh]" closeLabel={t("alerts.connect.close")}>
        <DialogHeader>
          <DialogTitle>{t("alerts.connect.title")}</DialogTitle>
          <DialogDescription>{t("alerts.helpIntro")}</DialogDescription>
        </DialogHeader>

        <section data-tour="alerts-webhook" aria-labelledby={headingId} className="space-y-2">
          <h3 id={headingId} className="text-sm font-semibold">{t("alerts.connect.ingestTitle")}</h3>
          <p className="text-sm text-[var(--color-muted-foreground)]">{t("alerts.connect.ingestSecret")}</p>
          {ingestBody}
        </section>

        <Tabs defaultValue="grafana">
          <TabsList>
            <TabsTrigger value="grafana">{t("alertGuide.in.grafana.title")}</TabsTrigger>
            <TabsTrigger value="json">{t("alerts.connect.tabJson")}</TabsTrigger>
            <TabsTrigger value="chat">{t("alerts.connect.tabChat")}</TabsTrigger>
          </TabsList>

          <TabsContent value="grafana" className="space-y-3">
            <Steps {...GRAFANA} />
          </TabsContent>

          <TabsContent value="json" className="space-y-3">
            <Steps {...PLAIN} />
            <CodeBlock code={curlExample(url)} label={t("alerts.connect.curlLabel")} />
            <p className="text-sm text-[var(--color-muted-foreground)]">
              <span className="font-medium text-[var(--color-foreground)]">{t("alerts.helpRepoTitle")}.</span>{" "}
              {t("alerts.helpRepoBody")}
            </p>
          </TabsContent>

          <TabsContent value="chat" className="space-y-3">
            <Callout variant="soft" tone="info">{t("alerts.connect.chatMoving")}</Callout>
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("alertGuide.twoHalves")}</p>
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("alertGuide.outboundIntro")}</p>
            {CHAT.map((r) => (
              <div key={r.stem} className="space-y-1.5">
                <h4 className="text-sm font-medium">{t(`${r.stem}.title`)}</h4>
                <Steps {...r} />
              </div>
            ))}
            <p className="text-sm text-[var(--color-muted-foreground)]">{t("alertGuide.bindingWarning")}</p>
            <Link href="/admin/notifications" className={buttonVariants({ variant: "outline", size: "sm" })}>
              {t("alertGuide.openChannels")} <ArrowRightIcon aria-hidden />
            </Link>
          </TabsContent>
        </Tabs>
      </DialogContent>
    </Dialog>
  );
}
