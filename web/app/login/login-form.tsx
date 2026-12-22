"use client";
import { getProviders, signIn } from "next-auth/react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, useTransition } from "react";
import { toast } from "sonner";
import { KeyRoundIcon } from "lucide-react";
import { AuthCard, AuthDivider, AuthHeading, AuthLayout, GoogleMark } from "@/components/auth-layout";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { CredentialsForm, type Credentials } from "./_components/credentials-form";
import { isInAppHref } from "@/lib/in-app-href";
import { useT } from "@/lib/i18n";
import { SEAT_LIMIT_MESSAGE_KEY, isSeatLimitCode, type SeatLimitCode } from "@/lib/seats";
import { TOO_MANY_ATTEMPTS } from "@/lib/sign-in-refusal";
import { SsoButton } from "@/ee/sso/sso-button";
import { forgetAgentSession } from "@/lib/agent-session";

const SSO_ERROR_TOAST_ID = "sso-error";

export function LoginForm({
  passwordLogin,
  ssoName,
}: {
  passwordLogin: boolean;
  /** Company SSO display name, or null when SSO is not offered — decided on
   *  the server (page.tsx) from the web config AND the API's capabilities. */
  ssoName: string | null;
}) {
  return (
    <Suspense fallback={null}>
      <LoginInner passwordLogin={passwordLogin} ssoName={ssoName} />
    </Suspense>
  );
}

function LoginInner({ passwordLogin, ssoName }: { passwordLogin: boolean; ssoName: string | null }) {
  const router = useRouter();
  const params = useSearchParams();
  const t = useT();
  // Post-auth destination. `next` is what the invite page sends
  // (/invite/{token}), `from` is the older param — accept both so an invited
  // newcomer lands back on the invite to redeem it after signup. Only allow
  // same-origin relative paths (no `//host` or absolute URLs) to avoid an
  // open redirect.
  const rawNext = params.get("next") || params.get("from") || "/dashboard";
  const callback = isInAppHref(rawNext) ? rawNext : "/dashboard";
  const [pending, startTransition] = useTransition();
  // `mode=signup` opens the sign-up tab — the invite page's "Create account"
  // button sends it, so a newcomer does not land on a sign-in form first.
  const [mode, setMode] = useState<"login" | "signup">(
    passwordLogin && params.get("mode") === "signup" ? "signup" : "login",
  );
  // What the server answered to the last attempt, said under the password.
  const [formError, setFormError] = useState<string | null>(null);
  // Ask NextAuth which providers are actually configured. Showing a Google
  // button when GOOGLE_CLIENT_ID is unset sends users to a 400 from Google.
  const [googleEnabled, setGoogleEnabled] = useState(false);
  // With password login off, the credentials form is only the break-glass
  // recovery login and stays folded away.
  const [showAdminLogin, setShowAdminLogin] = useState(false);
  useEffect(() => {
    getProviders()
      .then((providers) => {
        setGoogleEnabled(Boolean(providers && "google" in providers));
      })
      .catch(() => {
        setGoogleEnabled(false);
      });
  }, []);

  // NextAuth sends OAuth/OIDC failures back here as ?error=..., and so does
  // auth.ts when the API refuses the id_token. `t` changes identity when a
  // lazily loaded dictionary arrives or the language is switched here, so
  // the effect re-runs: the fixed id makes that update the one toast (now in
  // the right language) instead of stacking another.
  const authError = params.get("error");
  useEffect(() => {
    if (!authError) return;
    // A full installation is not a failed sign-in: auth.ts passes the refusal
    // code (src/users/seats.py) and the person is told what to do about it.
    if (isSeatLimitCode(authError)) {
      toast.error(t(SEAT_LIMIT_MESSAGE_KEY[authError]), { id: SSO_ERROR_TOAST_ID });
    } else {
      toast.error(t("auth.sso.failed"), { id: SSO_ERROR_TOAST_ID });
    }
  }, [authError, t]);
  // The same refusal as a notice that stays (a toast is gone in seconds, and
  // this one is not fixed by trying again): from the redirect above, or from
  // the sign-up form below.
  const [refusedCode, setRefusedCode] = useState<SeatLimitCode | null>(null);
  const seatLimit = refusedCode ?? (isSeatLimitCode(authError) ? authError : null);

  // Reaching the sign-in page means there is no session — including one that
  // expired, where the proxy redirects here without a sign-out. Drop the
  // agent state the sign-out buttons would have dropped (lib/agent-session.ts).
  useEffect(() => {
    forgetAgentSession();
  }, []);

  const onCredentials = ({ email, password, name }: Credentials) => {
    if (!email || !password) return;
    setFormError(null);
    startTransition(async () => {
      const res = await signIn("credentials", {
        email,
        password,
        name,
        mode,
        redirect: false,
      });
      if (res?.error) {
        if (isSeatLimitCode(res.code)) {
          setRefusedCode(res.code);
          toast.error(t(SEAT_LIMIT_MESSAGE_KEY[res.code]));
          return;
        }
        // Paused after too many attempts: the right password will not help yet.
        if (res.code === TOO_MANY_ATTEMPTS) {
          setFormError(t("login.tooManyAttempts"));
          return;
        }
        setFormError(
          mode === "signup" ? t("login.signupFailed") : t("login.invalidCredentials"),
        );
        return;
      }
      toast.success(mode === "signup" ? t("login.accountCreated") : t("login.welcomeToast"));
      router.push(callback);
      router.refresh();
    });
  };

  const onGoogle = () => {
    void signIn("google", { callbackUrl: callback });
  };

  const switchMode = (next: "login" | "signup") => {
    setFormError(null);
    setMode(next);
  };

  // Enterprise (web/ee/sso). `ssoName` is null unless the server decided
  // SSO is both configured here and licensed on the API. It is the one filled
  // button of the card when password sign-in is the other way in, so the
  // password button steps back to an outline.
  const ssoButton = ssoName ? (
    <SsoButton name={ssoName} callbackUrl={callback} primary={!passwordLogin || mode === "login"} />
  ) : null;

  const googleButton = googleEnabled ? (
    <Button type="button" variant="outline" onClick={onGoogle}>
      <GoogleMark />
      {t("login.continueWithGoogle")}
    </Button>
  ) : null;

  const hasExternal = Boolean(ssoButton || googleButton);
  const submitVariant = ssoButton && mode === "login" ? "outline" : "default";

  const description = !passwordLogin
    ? hasExternal ? t("auth.sso.welcome") : t("auth.sso.noProvider")
    : mode === "signup"
      // The card says what happens next under the button; a subtitle that
      // restated "Create your account" would only repeat the title.
      ? undefined
      : googleEnabled
        ? t("login.welcomeGoogle")
        : t("login.welcome");

  // The proxy sends a signed-out visitor here with `from` set to the page
  // they asked for; say why they are looking at a sign-in form.
  const returning = !authError && callback !== "/dashboard" && Boolean(params.get("from"));

  return (
    <AuthLayout>
      <AuthCard>
        <div className="flex flex-col gap-5">
          <AuthHeading
            title={passwordLogin && mode === "signup" ? t("login.createTitle") : t("login.signIn")}
            description={description}
          />
          {/* The toast above already announces this failure: the notice that
              stays is not a second alert. */}
          {authError && !seatLimit && (
            <Callout tone="danger" variant="soft" role="note">{t("auth.sso.failed")}</Callout>
          )}
          {returning && <Callout tone="info" variant="soft">{t("login.signedOut")}</Callout>}
          {/* Both paths here (the redirect and the sign-up answer) also raise a
              toast, which is what assistive technology hears: the notice that
              stays is a note, so the refusal is announced once, not twice. */}
          {seatLimit && (
            <div role="note">
              <Callout tone="warning">{t(SEAT_LIMIT_MESSAGE_KEY[seatLimit])}</Callout>
            </div>
          )}
          {passwordLogin ? (
            <>
              {hasExternal && (
                <>
                  <div className="flex flex-col gap-2">
                    {ssoButton}
                    {googleButton}
                  </div>
                  <AuthDivider label={t("login.or")} />
                </>
              )}
              <CredentialsForm
                key={mode}
                mode={mode}
                pending={pending}
                error={formError}
                onSubmit={onCredentials}
                submitVariant={submitVariant}
              />
              <p className="text-center text-sm text-[var(--color-muted-foreground)]">
                {mode === "login" ? t("login.noAccount") : t("login.haveAccount")}{" "}
                <Button
                  type="button"
                  variant="link"
                  size="sm"
                  onClick={() => switchMode(mode === "login" ? "signup" : "login")}
                  className="inline font-medium text-[var(--color-foreground)] underline hover:text-[var(--color-primary)]"
                >
                  {mode === "login" ? t("login.createOne") : t("login.signIn")}
                </Button>
              </p>
            </>
          ) : (
            <>
              {hasExternal && (
                <div className="flex flex-col gap-2">
                  {ssoButton}
                  {googleButton}
                </div>
              )}
              {/* Break-glass: the recovery account (CELMIS_MASTER_KEY) is
                  the way in when the IdP is down. Folded away so nobody
                  mistakes it for a second, password-based way to sign in. */}
              {hasExternal && !showAdminLogin ? (
                <Button
                  type="button"
                  variant="link"
                  size="sm"
                  onClick={() => setShowAdminLogin(true)}
                  className="self-center text-xs text-[var(--color-muted-foreground)] underline hover:text-[var(--color-foreground)]"
                >
                  <KeyRoundIcon className="h-3.5 w-3.5" aria-hidden />
                  {t("auth.sso.adminSignIn")}
                </Button>
              ) : (
                <>
                  {hasExternal && <AuthDivider label={t("auth.sso.adminSignIn")} />}
                  <p className="text-xs text-[var(--color-muted-foreground)]">
                    {t("auth.sso.adminSignInHint")}
                  </p>
                  <CredentialsForm
                    mode="login"
                    pending={pending}
                    error={formError}
                    onSubmit={onCredentials}
                    showForgot={false}
                    autoFocus={!hasExternal}
                  />
                </>
              )}
            </>
          )}
        </div>
      </AuthCard>
      <p className="mt-5 text-center text-xs leading-relaxed text-[var(--color-muted-foreground)]">
        {t("login.tokensNote")}
      </p>
    </AuthLayout>
  );
}
