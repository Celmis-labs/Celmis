"use client";

/**
 * The invite landing page itself (page.tsx is its server wrapper).
 *
 * Works for both signed-in and signed-out visitors: the preview is public so
 * the page can say what the link grants — workspace, role, who sent it —
 * before asking anyone to log in. A signed-out visitor picks how to sign in
 * (password, sign-up, Google, company SSO) and every one of them comes back
 * here (`callbackUrl` / `next`) to accept.
 *
 * Google and SSO sign-ins with the invited, provider-verified address have
 * usually joined already by the time they land back here (the API redeems
 * those at sign-in); the link then answers "already joined" and opens the
 * workspace. A password account is never joined by its address alone — it
 * accepts here.
 */

import { useEffect, useState, useTransition } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { getProviders, signIn, signOut, useSession } from "next-auth/react";
import { toast } from "sonner";
import { CheckIcon, LogInIcon } from "lucide-react";

import { invitesApi } from "@/lib/api";
import { forgetAgentSession } from "@/lib/agent-session";
import { keepFlash } from "@/lib/flash-toast";
import { useToken } from "@/lib/use-token";
import { useT } from "@/lib/i18n";
import { roleLabel } from "@/lib/roles";
import { SEAT_LIMIT_MESSAGE_KEY, isSeatLimitCode, type SeatLimitCode } from "@/lib/seats";
import { SsoButton } from "@/ee/sso/sso-button";
import { AuthCard, AuthDivider, AuthHeading, AuthLayout, GoogleMark } from "@/components/auth-layout";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Skeleton } from "@/components/ui/skeleton";
import { publicErrorKey } from "../../reset-password/reset-logic";
import { CredentialsForm, type Credentials } from "../../login/_components/credentials-form";

const REASON_KEYS: Record<string, string> = {
  not_found: "invite.reason.not_found",
  revoked: "invite.reason.revoked",
  expired: "invite.reason.expired",
  used: "invite.reason.used",
};

export function InviteView({
  inviteToken,
  passwordLogin,
  ssoName,
}: {
  inviteToken: string;
  passwordLogin: boolean;
  /** Company SSO display name, or null when SSO is not offered (decided on
   *  the server, same rule as /login). */
  ssoName: string | null;
}) {
  const t = useT();
  const router = useRouter();
  const jwt = useToken();
  const { data: session, status } = useSession();
  const [busy, setBusy] = useState(false);
  const [acceptError, setAcceptError] = useState<string | null>(null);
  const [googleEnabled, setGoogleEnabled] = useState(false);
  // The sign-in inside the card: one mode at a time, the way /login does it.
  const [credMode, setCredMode] = useState<"login" | "signup">("login");
  const [credError, setCredError] = useState<string | null>(null);
  const [refused, setRefused] = useState<SeatLimitCode | null>(null);
  // Signed in inside the card: the form that had focus is replaced by the
  // "Join workspace" block, so the Join button takes focus when it appears.
  const [signedInHere, setSignedInHere] = useState(false);
  const [signing, startSigning] = useTransition();

  useEffect(() => {
    getProviders()
      .then((providers) => setGoogleEnabled(Boolean(providers && "google" in providers)))
      .catch(() => setGoogleEnabled(false));
  }, []);

  const preview = useQuery({
    queryKey: ["invite", inviteToken],
    queryFn: () => invitesApi.preview(inviteToken),
  });

  const back = `/invite/${inviteToken}`;

  const accept = async () => {
    if (!jwt) return;
    setBusy(true);
    setAcceptError(null);
    try {
      const r = await invitesApi.accept(jwt, inviteToken);
      // Switch the active workspace to the one we just joined. Same contract
      // as the workspace switcher (lib/agent-session.ts): drop the agent's
      // session from the previous workspace and finish with a full page load,
      // so neither the stored session id nor any in-memory cache carries over.
      document.cookie = `x-workspace=${r.workspace_slug}; path=/; max-age=31536000; SameSite=Lax`;
      forgetAgentSession();
      // The full load below would throw a toast away: the dashboard shows it.
      keepFlash(window.sessionStorage, t("invite.joined", {
        workspace: preview.data?.workspace_name || r.workspace_slug,
        role: roleLabel(t, r.role),
      }));
      // A full load is the point (see above), not a client-side route change.
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination
      window.location.assign("/dashboard");
    } catch (err) {
      const message = (err as Error).message;
      setAcceptError(message);
      toast.error(message);
    } finally {
      setBusy(false);
    }
  };

  // Sign in, or create the account, without leaving the card: the session
  // arrives here (the invitation is still in the address) and the button
  // below turns into "Join workspace".
  const onCredentials = ({ email, password, name }: Credentials) => {
    setCredError(null);
    startSigning(async () => {
      forgetAgentSession();
      const res = await signIn("credentials", { email, password, name, mode: credMode, redirect: false });
      if (res?.error) {
        if (isSeatLimitCode(res.code)) {
          setRefused(res.code);
          return;
        }
        setCredError(credMode === "signup" ? t("login.signupFailed") : t("login.invalidCredentials"));
        return;
      }
      toast.success(credMode === "signup" ? t("login.accountCreated") : t("login.welcomeToast"));
      setSignedInHere(true);
      router.refresh();
    });
  };

  const differentAccount = () => {
    forgetAgentSession();
    void signOut({ callbackUrl: `/login?next=${encodeURIComponent(back)}` });
  };

  const p = preview.data;
  const reasonText = p && !p.valid
    ? t(REASON_KEYS[p.reason || "not_found"] ?? "invite.reason.not_found")
    : "";
  const signedIn = status === "authenticated";

  let card: React.ReactNode;
  if (preview.isLoading || (!p && !preview.isError)) {
    // The frame of the card with a skeleton title, so nothing jumps.
    card = (
      <div role="status" aria-busy="true" className="flex flex-col gap-4">
        <span className="sr-only">{t("common.loading")}</span>
        <Skeleton className="h-6 w-2/3" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-9 w-full" />
      </div>
    );
  } else if (preview.isError || !p) {
    card = (
      <div className="flex flex-col gap-5">
        <AuthHeading title={t("invite.title")} description={t("invite.invalid")} />
        <Callout tone="danger" variant="soft">{t(publicErrorKey(preview.error))}</Callout>
        <Button variant="outline" className="w-full" onClick={() => void preview.refetch()}>
          {t("ui.frame.error.retry")}
        </Button>
      </div>
    );
  } else if (!p.valid) {
    // Not found, revoked, expired, used: one sentence (the reason) and the one
    // thing that can still be done.
    card = (
      <div className="flex flex-col gap-5">
        {/* Only the reason is announced, not the whole card with its buttons. */}
        <AuthHeading title={t("invite.invalid")} description={<span role="alert">{reasonText}</span>} />
        {signedIn ? (
          // A used email-bound link, opened again by the person it was for
          // (or by a Google/SSO newcomer who was joined at sign-in): the API
          // answers with the workspace, so offer to open it.
          p.reason === "used" ? (
            <Button className="w-full" onClick={accept} loading={busy}>
              {t("invite.openJoined")}
            </Button>
          ) : (
            <Link href="/access-request" className={buttonVariants({ variant: "outline" }) + " w-full"}>
              {t("invite.askForAccessInstead")}
            </Link>
          )
        ) : status === "loading" ? null : (
          <Link href="/login" className={buttonVariants({ variant: "default" }) + " w-full"}>
            <LogInIcon aria-hidden />
            {t("login.signIn")}
          </Link>
        )}
        {acceptError && <Callout tone="danger" variant="soft">{acceptError}</Callout>}
      </div>
    );
  } else {
    const hasExternal = googleEnabled || Boolean(ssoName);
    card = (
      <div className="flex flex-col gap-5">
        <AuthHeading
          title={t("invite.joinTitle", { workspace: p.workspace_name })}
          description={t("invite.grants", { workspace: p.workspace_name, role: roleLabel(t, p.role) })}
        />
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <Badge variant="outline">{roleLabel(t, p.role)}</Badge>
          {p.invited_by ? (
            <span className="text-xs text-[var(--color-muted-foreground)]">
              {t("invite.invitedBy", { name: p.invited_by })}
            </span>
          ) : null}
          {p.email_bound && (
            <span className="text-xs text-[var(--color-muted-foreground)]">{t("invite.emailBound")}</span>
          )}
        </div>

        {signedIn ? (
          <div className="flex flex-col gap-3">
            <p className="text-sm text-[var(--color-muted-foreground)]">
              {t("invite.signedInAs", { email: session?.user?.email ?? "" })}
            </p>
            {acceptError && <Callout tone="danger" variant="soft">{acceptError}</Callout>}
            <Button className="w-full" onClick={accept} loading={busy} autoFocus={signedInHere}>
              <CheckIcon aria-hidden />
              {busy ? t("common.saving") : t("invite.accept")}
            </Button>
            <Button variant="ghost" className="w-full" onClick={differentAccount}>
              {t("invite.switchAccount")}
            </Button>
          </div>
        ) : status === "loading" ? null : (
          <div className="flex flex-col gap-4">
            <p className="text-sm text-[var(--color-muted-foreground)]">
              {p.email_bound ? t("invite.signInEmailBound") : t("invite.signInFirst")}
            </p>
            {refused && (
              <div role="alert">
                <Callout tone="warning">{t(SEAT_LIMIT_MESSAGE_KEY[refused])}</Callout>
              </div>
            )}
            {hasExternal && (
              <>
                <div className="flex flex-col gap-2">
                  {ssoName && <SsoButton name={ssoName} callbackUrl={back} primary={!passwordLogin} />}
                  {googleEnabled && (
                    <Button type="button" variant="outline" onClick={() => void signIn("google", { callbackUrl: back })}>
                      <GoogleMark />
                      {t("login.continueWithGoogle")}
                    </Button>
                  )}
                </div>
                {p.email_bound && (
                  <p className="text-xs text-[var(--color-muted-foreground)]">
                    {t("invite.verifiedJoinsAutomatically")}
                  </p>
                )}
                {passwordLogin && <AuthDivider label={t("login.or")} />}
              </>
            )}
            {passwordLogin ? (
              <>
                <CredentialsForm
                  key={credMode}
                  mode={credMode}
                  pending={signing}
                  error={credError}
                  onSubmit={onCredentials}
                  autoFocus={!hasExternal}
                />
                <p className="text-center text-sm text-[var(--color-muted-foreground)]">
                  {credMode === "login" ? t("login.noAccount") : t("login.haveAccount")}{" "}
                  <Button
                    type="button"
                    variant="link"
                    size="sm"
                    onClick={() => { setCredError(null); setCredMode(credMode === "login" ? "signup" : "login"); }}
                    className="inline font-medium text-[var(--color-foreground)] underline hover:text-[var(--color-primary)]"
                  >
                    {credMode === "login" ? t("login.createOne") : t("login.signIn")}
                  </Button>
                </p>
              </>
            ) : (
              <Link
                href={`/login?next=${encodeURIComponent(back)}`}
                className={buttonVariants({ variant: hasExternal ? "outline" : "default" }) + " w-full"}
              >
                <LogInIcon aria-hidden />
                {t("invite.signIn")}
              </Link>
            )}
          </div>
        )}
      </div>
    );
  }

  return (
    <AuthLayout>
      <AuthCard>{card}</AuthCard>
    </AuthLayout>
  );
}
