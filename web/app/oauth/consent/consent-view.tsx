"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { useSession } from "next-auth/react";
import { useState } from "react";

import { AuthCard, AuthHeading, AuthLayout } from "@/components/auth-layout";
import { OAuthConsentCard } from "@/components/oauth-consent-card";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useT } from "@/lib/i18n";
import {
  chosenScopes, fetchConsentInfo, isSafeRedirect, parseConsentRequest, submitConsent,
} from "@/lib/oauth-consent";
import { useToken } from "@/lib/use-token";

/** One state of the screen that is not the consent card itself. */
function Notice({ title, description, action }: {
  title: string; description: string; action?: React.ReactNode;
}) {
  return (
    <AuthLayout size="lg">
      <AuthCard>
        <div className="flex flex-col gap-5">
          <AuthHeading focusTitle title={title} description={description} />
          {action}
        </div>
      </AuthCard>
    </AuthLayout>
  );
}

export function ConsentView() {
  const t = useT();
  const { data: session } = useSession();
  const token = useToken();
  const params = useSearchParams();
  const request = parseConsentRequest(params);
  // Empty until the person picks one: the API then uses the active workspace.
  const [picked, setPicked] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [leaving, setLeaving] = useState(false);
  // Null until the person changes a tick: the offer's own defaults apply.
  const [ticked, setTicked] = useState<string[] | null>(null);

  const info = useQuery({
    queryKey: ["oauth-consent-info", params.toString(), picked],
    queryFn: () => fetchConsentInfo(token!, request!, picked),
    enabled: !!token && !!request,
    retry: false,
    // Picking another workspace keeps the card (and the focused Select) on
    // screen while its offer loads, instead of swapping in the skeleton.
    placeholderData: keepPreviousData,
  });

  if (!request) {
    return <Notice title={t("oauth.consent.problemTitle")} description={t("oauth.consent.badRequest")} />;
  }
  if (info.isError) {
    return (
      <Notice
        title={t("oauth.consent.problemTitle")}
        description={(info.error as Error).message}
        action={
          <Button variant="outline" className="w-full" onClick={() => void info.refetch()}>
            {t("ui.frame.error.retry")}
          </Button>
        }
      />
    );
  }
  if (leaving) {
    return <Notice title={t("oauth.consent.doneTitle")} description={t("oauth.consent.done")} />;
  }
  if (!info.data) {
    return (
      <AuthLayout size="lg">
        <AuthCard>
          <div role="status" aria-busy="true" className="flex flex-col gap-4">
            <span className="sr-only">{t("oauth.consent.loading")}</span>
            <Skeleton className="h-6 w-3/4" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-20 w-full" />
            <Skeleton className="h-9 w-full" />
          </div>
        </AuthCard>
      </AuthLayout>
    );
  }

  const chosen = chosenScopes(info.data.offer, ticked);
  const toggle = (scope: string) =>
    setTicked(chosen.includes(scope) ? chosen.filter((s) => s !== scope) : [...chosen, scope]);

  const decide = async (decision: "allow" | "deny") => {
    // The offer on screen is still the previous workspace's.
    if (info.isPlaceholderData) return;
    setBusy(true);
    setError(null);
    try {
      const target = await submitConsent(
        token!, request, decision, picked ?? info.data!.workspace.slug,
        decision === "allow" ? chosen : [],
      );
      if (!isSafeRedirect(target, request.redirect_uri)) {
        setError(t("oauth.consent.badRedirect"));
        setBusy(false);
        return;
      }
      setLeaving(true);
      window.location.assign(target);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <AuthLayout size="lg">
    <OAuthConsentCard
      account={session?.user?.email ?? null}
      info={info.data}
      workspace={picked ?? info.data.workspace.slug}
      onWorkspace={(slug) => { setPicked(slug); setTicked(null); }}
      chosen={chosen}
      onToggle={toggle}
      busy={busy}
      error={error}
      onAllow={() => decide("allow")}
      onDeny={() => decide("deny")}
    />
    </AuthLayout>
  );
}
