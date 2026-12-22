"use client";

/**
 * Join a pack from an invite link.
 *
 * The link's token travels in the path, which is how the maintainer shares it,
 * and in a POST body to the API; it is never put in a query string. The
 * server answers one way for a link that is wrong, expired, revoked, used up
 * or meant for somebody else, so this page shows one message for all of them
 * and cannot be used to find out which it was.
 *
 * Joining is the one thing here that can change which workspace is active: the
 * pack may live in a workspace other than the one open now. That is handled
 * the way the workspace switcher does it — set the cookie, drop the agent's
 * session, and load the page fresh.
 */

import { use, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery } from "@tanstack/react-query";
import { BookMarkedIcon, CheckCircle2Icon, LinkIcon } from "lucide-react";
import { toast } from "sonner";

import { codebaseApi } from "@/lib/api";
import { forgetAgentSession } from "@/lib/agent-session";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { PageShell } from "@/components/page-shell";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { SkeletonRows } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

export default function CodebaseJoinPage({ params }: { params: Promise<{ token: string }> }) {
  const { token: inviteToken } = use(params);
  const t = useT();
  const token = useToken();
  const [joined, setJoined] = useState(false);

  const preview = useQuery({
    queryKey: ["codebase", "invite", inviteToken],
    queryFn: () => codebaseApi.previewInvite(token!, inviteToken),
    enabled: !!token,
    // A wrong link stays wrong; asking again only delays the message.
    retry: false,
  });

  const join = useMutation({
    mutationFn: () => codebaseApi.redeemInvite(token!, inviteToken),
    onSuccess: (r) => {
      setJoined(true);
      document.cookie = `x-workspace=${r.workspace_slug}; path=/; max-age=31536000; SameSite=Lax`;
      forgetAgentSession();
      toast.success(t("codebase.join.joined"));
      // A full load on purpose: nothing from the previous workspace may carry over.
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination
      window.location.assign(`/codebase/packs/${encodeURIComponent(r.pack_id)}`);
    },
    // Redeeming can fail the same way previewing does (the link was used up
    // in between); one sentence either way, never the server's wording.
    onError: () => toast.error(t("codebase.join.invalid")),
  });

  const p = preview.data;
  const invalid = preview.isError;
  const loading = (preview.isPending || !token) && !invalid;
  // The title says what the page is in the state it is in: an invalid link is
  // not "You were invited".
  const title = invalid ? t("codebase.join.invalid") : p ? t("codebase.join.title") : t("codebase.join.crumb");

  return (
    <PageShell>
      <section
        data-tour="page-codebase-join"
        aria-labelledby="join-title"
        className="mx-auto w-full max-w-md space-y-5 rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] p-6 shadow-[var(--shadow-sm)]"
      >
        <div className="flex items-start gap-3">
          <span className="grid size-10 shrink-0 place-items-center rounded-lg border border-[var(--color-border)] bg-[var(--color-muted)] text-[var(--color-muted-foreground)]">
            {invalid ? <LinkIcon aria-hidden className="size-5" /> : <BookMarkedIcon aria-hidden className="size-5" />}
          </span>
          <div className="min-w-0 space-y-1">
            <h1 id="join-title" className="text-lg font-semibold leading-7 tracking-tight">{title}</h1>
            {invalid && (
              <p className="text-sm text-[var(--color-muted-foreground)]">{t("codebase.join.invalidDesc")}</p>
            )}
          </div>
        </div>

        {/* SkeletonRows says nothing to a screen reader; this line does. It
            stays mounted so the change to and from "Loading…" is announced. */}
        <p role="status" className="sr-only">{loading ? t("common.loading") : ""}</p>
        {loading && <SkeletonRows rows={3} />}

        {invalid && (
          <Link href="/codebase" className={cn(buttonVariants({ variant: "default" }))}>
            {t("codebase.join.toCatalogue")}
          </Link>
        )}

        {p && (
          <>
            <div className="space-y-1">
              <p className="break-words text-base font-medium">{p.pack_title}</p>
              {p.pack_description && (
                <p className="text-sm text-[var(--color-muted-foreground)]">{p.pack_description}</p>
              )}
              <p className="text-sm">{t("codebase.join.workspace", { workspace: p.workspace_name })}</p>
            </div>
            {p.already_member ? (
              <Callout tone="success" className="flex items-start gap-2">
                <CheckCircle2Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
                <span>{t("codebase.join.already")}</span>
              </Callout>
            ) : (
              <div className="space-y-1 text-sm">
                <p>{t("codebase.join.subtitle")}</p>
                <p className="text-xs text-[var(--color-muted-foreground)]">{t("codebase.join.grants")}</p>
              </div>
            )}
            <div className="flex flex-wrap items-center gap-2">
              <Button loading={join.isPending} disabled={joined || !token} onClick={() => join.mutate()}>
                {p.already_member ? t("codebase.join.open") : t("codebase.join.button")}
              </Button>
              <Link href="/codebase" className={buttonVariants({ variant: "outline" })}>
                {t("codebase.join.notNow")}
              </Link>
            </div>
          </>
        )}
      </section>
    </PageShell>
  );
}
