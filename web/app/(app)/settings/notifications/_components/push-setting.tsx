// Page-local: no shared component for this yet.
"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Loader2Icon } from "lucide-react";
import { useSession } from "next-auth/react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { SwitchRow } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { pushApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import {
  currentSubscription, disablePush, enablePush, isStandalone, localState, type PushState,
} from "@/lib/push";
import { useToken } from "@/lib/use-token";
import { pushNotice, pushSwitchEnabled } from "./push-notice";

/**
 * "Notify me when a session or a review I started finishes": the browser push
 * switch that used to be the first card of Account. The calls are the same
 * (`pushApi`, `lib/push.ts`, `public/sw.js`); the refusals are the same four
 * plus "the server has no keys", each said in one sentence.
 */
export function PushSetting() {
  const t = useT();
  const token = useToken();
  const { data: session } = useSession();
  const [state, setState] = useState<PushState | null>(null);
  const [permission, setPermission] = useState<"default" | "granted" | "denied" | null>(null);

  const cfg = useQuery({
    queryKey: ["push-config"],
    queryFn: () => pushApi.config(token!),
    enabled: Boolean(token),
  });

  useEffect(() => {
    let alive = true;
    void (async () => {
      const local = localState();
      const perm = typeof Notification !== "undefined" ? Notification.permission : null;
      if (alive) setPermission(perm);
      if (local !== "ready") { if (alive) setState(local); return; }
      const sub = await currentSubscription();
      if (alive) setState(sub ? "subscribed" : "ready");
    })();
    return () => { alive = false; };
  }, [cfg.data?.devices]);

  const enable = useMutation({
    mutationFn: async () => {
      await enablePush(cfg.data!.public_key, (body) => pushApi.subscribe(token!, body));
    },
    onSuccess: () => {
      setState("subscribed");
      setPermission("granted");
      void cfg.refetch();
      toast.success(t("push.enabled"));
    },
    onError: (e) => {
      const code = (e as Error).message as PushState;
      if (code === "denied") { setState("denied"); setPermission("denied"); }
      toast.error(t(`push.error.${code}`) || (e as Error).message);
    },
  });

  const disable = useMutation({
    mutationFn: () => disablePush((body) => pushApi.unsubscribe(token!, body)),
    onSuccess: () => { setState("ready"); void cfg.refetch(); toast.success(t("push.disabled")); },
    onError: (e) => toast.error((e as Error).message),
  });

  const test = useMutation({
    mutationFn: () => pushApi.test(token!),
    onSuccess: () => toast.success(t("push.testSent")),
    onError: (e) => toast.error((e as Error).message),
  });

  const serverKnown = !!cfg.data;
  const serverOff = !!cfg.data && !cfg.data.enabled;
  const notice = pushNotice({ serverOff, state, permission });
  const enabled = pushSwitchEnabled({ serverKnown, serverOff, state });
  const subscribed = state === "subscribed";
  const pending = enable.isPending || disable.isPending;

  if (cfg.isLoading) {
    return <Skeleton aria-hidden className="h-14 w-full" />;
  }

  return (
    <div className="space-y-4">
      <SwitchRow
        label={t("settings.notifications.switchLabel")}
        checked={subscribed}
        disabled={!enabled}
        pending={pending}
        onCheckedChange={(on) => (on ? enable.mutate() : disable.mutate())}
      />

      {cfg.isError && (
        <Callout tone="danger">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{t("common.loadError")}</span>
            <Button size="sm" variant="outline" onClick={() => void cfg.refetch()}>
              {t("common.retry")}
            </Button>
          </div>
        </Callout>
      )}

      {notice && (
        <Callout tone={notice.tone === "warning" ? "warning" : "info"}>
          {t(notice.key)}
          {notice.adminLink && session?.isAdmin && (
            <>
              {" "}
              <Link className="underline underline-offset-2" href="/admin/health">
                {t("settings.notifications.systemStatus")}
              </Link>
            </>
          )}
        </Callout>
      )}

      {subscribed && (
        <div className="flex flex-wrap items-center gap-3">
          {/* Between a worker, a permission, a VAPID pair and a push service a
              silent failure has four plausible causes: one button that either
              buzzes or errors settles it. */}
          <Button variant="outline" size="sm" onClick={() => test.mutate()} disabled={test.isPending}>
            {test.isPending && <Loader2Icon aria-hidden className="animate-spin" />}
            {t("push.test")}
          </Button>
          {cfg.data && cfg.data.devices > 0 && (
            <span className="text-xs text-[var(--color-muted-foreground)]">
              {t("push.devices", { count: cfg.data.devices })}
            </span>
          )}
        </div>
      )}

      {!isStandalone() && state !== "ios-tab" && enabled && !subscribed && (
        <p className="text-xs text-[var(--color-muted-foreground)]">{t("push.installHint")}</p>
      )}
    </div>
  );
}
