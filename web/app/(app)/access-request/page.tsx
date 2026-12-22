"use client";

/**
 * /access-request — "I have no team workspace yet": send a request to the
 * superadmin, see where it stands, cancel it.
 *
 * Any signed-in account, whatever way it signed in. The request names no
 * workspace and the page shows none until it is approved — then exactly the
 * ones granted. See src/api/routers/access_requests.py.
 *
 * The route is inside the product's route group, but a person in this state
 * can use almost none of the product, so the page draws the public frame over
 * the shell (AuthLayout `cover`): no navigation, one card, one action per
 * state. A member who opens the URL is sent to the dashboard.
 */

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { signOut } from "next-auth/react";
import { toast } from "sonner";

import { accessRequestsApi, WORKSPACES_CHANGED_EVENT } from "@/lib/api";
import { forgetAgentSession } from "@/lib/agent-session";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { formatDateTime } from "@/lib/format";
import { roleLabel } from "@/lib/roles";
import { MY_ACCESS_KEY, useMyAccess } from "@/components/access-request";
import { AuthCard, AuthHeading, AuthLayout } from "@/components/auth-layout";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { Field } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusPill } from "@/components/ui/status";
import { Textarea } from "@/components/ui/textarea";
import { publicErrorKey } from "../../reset-password/reset-logic";

const COMMENT_MAX = 1000;

export default function AccessRequestPage() {
  const t = useT();
  const router = useRouter();
  const token = useToken();
  const qc = useQueryClient();
  const me = useMyAccess();
  const { confirm, dialog } = useConfirm();
  const [comment, setComment] = useState("");

  const refresh = () => qc.invalidateQueries({ queryKey: MY_ACCESS_KEY });
  const onError = (e: unknown) => toast.error((e as Error).message);

  const send = useMutation({
    mutationFn: () => accessRequestsApi.create(token!, comment.trim()),
    onSuccess: () => {
      setComment("");
      toast.success(t("accessRequest.sent"));
      void refresh();
    },
    onError,
  });
  const cancel = useMutation({
    mutationFn: () => accessRequestsApi.cancel(token!),
    onSuccess: () => {
      toast.success(t("accessRequest.cancelled"));
      void refresh();
    },
    onError,
  });

  const data = me.data;
  const req = data?.request ?? null;
  const pending = req?.status === "pending";
  // A new request is offered when nothing is pending: never asked, cancelled,
  // or rejected — a rejection is not final.
  const canAsk = Boolean(data?.eligible) && !pending;
  // Someone who already belongs to a team workspace has nothing to ask for.
  const isMember = Boolean(data && !data.eligible && data.has_team_access && req?.status !== "approved");
  useEffect(() => {
    if (isMember) router.replace("/dashboard");
  }, [isMember, router]);

  // Which card shows. Send, Cancel and an approval arriving by poll swap the
  // card, and the control that had focus goes with it: once the card has
  // changed after its first appearance, its heading takes focus.
  const kind = me.isError
    ? "error"
    : !data || isMember
      ? "loading"
      : req?.status === "approved"
        ? "approved"
        : pending
          ? "pending"
          : canAsk
            ? "ask"
            : "superadmin";
  const [firstKind, setFirstKind] = useState<string | null>(null);
  const [moved, setMoved] = useState(false);
  if (kind !== "loading") {
    if (firstKind === null) setFirstKind(kind);
    else if (kind !== firstKind && !moved) setMoved(true);
  }

  const openWorkspace = () => {
    window.dispatchEvent(new Event(WORKSPACES_CHANGED_EVENT));
    router.push("/dashboard");
  };

  let card: React.ReactNode;
  if (me.isError) {
    card = (
      <div className="flex flex-col gap-5">
        <AuthHeading title={t("accessRequest.askTitle")} />
        <Callout tone="danger" variant="soft">{t(publicErrorKey(me.error))}</Callout>
        <Button variant="outline" className="w-full" onClick={() => void me.refetch()}>
          {t("ui.frame.error.retry")}
        </Button>
      </div>
    );
  } else if (!data || isMember) {
    card = (
      <div role="status" aria-busy="true" className="flex flex-col gap-4">
        <span className="sr-only">{t("common.loading")}</span>
        <Skeleton className="h-6 w-2/3" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-9 w-full" />
      </div>
    );
  } else if (req?.status === "approved") {
    card = (
      <div key="approved" className="flex flex-col gap-5">
        <AuthHeading
          title={t("accessRequest.approvedTitle")}
          description={t("accessRequest.approvedIntro")}
          focusTitle={moved}
        />
        <ul className="space-y-2 text-sm">
          {req.grants.map((g) => (
            <li key={g.workspace_id} className="flex flex-wrap items-center gap-2">
              <span className="font-medium">{g.workspace_name}</span>
              <Badge variant="outline">{roleLabel(t, g.role)}</Badge>
            </li>
          ))}
        </ul>
        <Button className="w-full" onClick={openWorkspace}>{t("accessRequest.openWorkspace")}</Button>
      </div>
    );
  } else if (pending && req) {
    card = (
      <div key="pending" className="flex flex-col gap-5">
        <AuthHeading
          title={t("accessRequest.yourRequest")}
          description={t("accessRequest.pendingHint")}
          focusTitle={moved}
        />
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <StatusPill status="waiting" icon label={t("accessRequest.waiting")} />
          <span className="text-xs text-[var(--color-muted-foreground)]">
            {t("accessRequest.sentAt", { when: formatDateTime(req.created_at) })}
          </span>
        </div>
        {req.comment && (
          <p className="whitespace-pre-wrap break-words rounded-md border border-[var(--color-border)] px-3 py-2 text-sm">
            {req.comment}
          </p>
        )}
        <Button
          variant="ghost" className="w-full" loading={cancel.isPending}
          onClick={async () => {
            const ok = await confirm({
              title: t("accessRequest.cancelConfirm"),
              confirmLabel: t("accessRequest.cancel"),
              danger: true,
            });
            if (ok) cancel.mutate();
          }}
        >
          {t("accessRequest.cancel")}
        </Button>
      </div>
    );
  } else if (canAsk) {
    card = (
      <form
        className="flex flex-col gap-5"
        onSubmit={(e) => {
          e.preventDefault();
          if (comment.length <= COMMENT_MAX) send.mutate();
        }}
      >
        <AuthHeading
          title={req?.status === "rejected" ? t("accessRequest.askAgain") : t("accessRequest.askTitle")}
          description={t("accessRequest.description")}
        />
        {req?.status === "rejected" && (
          <div className="flex flex-col gap-2">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <StatusPill status="failed" icon label={t("accessRequest.declined")} />
              {req.decided_at && (
                <span className="text-xs text-[var(--color-muted-foreground)]">
                  {t("accessRequest.decidedAt", { when: formatDateTime(req.decided_at) })}
                </span>
              )}
            </div>
            {req.decision_note && (
              <Callout tone="danger" variant="soft">
                <span className="font-medium">{t("accessRequest.reason")}</span>{" "}
                <span className="whitespace-pre-wrap break-words">{req.decision_note}</span>
              </Callout>
            )}
          </div>
        )}
        <Field
          label={t("accessRequest.commentLabel")}
          hint={`${comment.length}/${COMMENT_MAX}`}
        >
          <Textarea
            value={comment}
            maxLength={COMMENT_MAX}
            autoFocus
            onChange={(e) => setComment(e.target.value)}
            placeholder={t("accessRequest.commentPlaceholder")}
          />
        </Field>
        <Button type="submit" className="w-full" loading={send.isPending}>
          {send.isPending ? t("common.saving") : t("accessRequest.send")}
        </Button>
      </form>
    );
  } else {
    // An account that is not eligible and has no team access: the superadmin,
    // who adds people directly.
    card = (
      <div className="flex flex-col gap-5">
        <AuthHeading title={t("accessRequest.askTitle")} />
        <Callout tone="info" variant="soft">{t("accessRequest.notForSuperadmin")}</Callout>
        <Link href="/dashboard" className={buttonVariants({ variant: "default" }) + " w-full"}>
          {t("accessRequest.backToDashboard")}
        </Link>
      </div>
    );
  }

  return (
    <AuthLayout cover>
      <AuthCard>{card}</AuthCard>
      <div className="mt-5 flex flex-col items-center gap-1 text-center">
        <p className="text-xs leading-relaxed text-[var(--color-muted-foreground)]">{t("accessRequest.inviteHint")}</p>
        <Button
          variant="ghost" size="xs"
          onClick={() => { forgetAgentSession(); void signOut({ callbackUrl: "/login" }); }}
        >
          {t("invite.switchAccount")}
        </Button>
      </div>
      {dialog}
    </AuthLayout>
  );
}
