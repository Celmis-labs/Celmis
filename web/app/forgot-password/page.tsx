"use client";

import { useState } from "react";
import Link from "next/link";
import { ArrowLeftIcon } from "lucide-react";

import { authApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { AuthCard, AuthHeading, AuthLayout } from "@/components/auth-layout";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { isInvalidField, publicErrorKey } from "../reset-password/reset-logic";

export default function ForgotPasswordPage() {
  const t = useT();
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [emailError, setEmailError] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFailure(null);
    if (!email.trim()) {
      setEmailError(t("auth.emailRequired"));
      return;
    }
    setEmailError(null);
    setBusy(true);
    try {
      await authApi.forgotPassword(email.trim());
      setSent(true);
    } catch (err) {
      // An address the browser accepts and the server does not (no dot in
      // the domain, a reserved one such as .invalid): said under the field,
      // not as a failure to try again.
      if (isInvalidField(err, "email")) setEmailError(t("auth.emailInvalid"));
      else setFailure(t(publicErrorKey(err)));
    } finally {
      setBusy(false);
    }
  };

  const back = (
    <Link href="/login" className={buttonVariants({ variant: sent ? "outline" : "ghost" }) + " w-full"}>
      <ArrowLeftIcon aria-hidden />
      {t("auth.backToLogin")}
    </Link>
  );

  return (
    <AuthLayout>
      <AuthCard>
        {!sent ? (
          <form method="post" onSubmit={submit} className="flex flex-col gap-5">
            <AuthHeading title={t("auth.forgotTitle")} description={t("auth.forgotDesc")} />
            {failure && <Callout tone="danger" variant="soft">{failure}</Callout>}
            <Field label={t("auth.email")} error={emailError}>
              <Input
                type="email" name="email" autoComplete="email" autoFocus value={email}
                onChange={(e) => { setEmail(e.target.value); setEmailError(null); }}
              />
            </Field>
            <Button type="submit" className="w-full" loading={busy}>
              {busy ? t("common.saving") : t("auth.sendResetLink")}
            </Button>
            {back}
          </form>
        ) : (
          <div className="flex flex-col gap-5" role="status">
            {/* The form and its focused button are gone: start focus here. */}
            <AuthHeading title={t("auth.forgotSentTitle")} description={t("auth.forgotSent")} focusTitle />
            <Callout tone="info" variant="soft">{t("auth.noMailerNotice")}</Callout>
            {back}
          </div>
        )}
      </AuthCard>
    </AuthLayout>
  );
}
