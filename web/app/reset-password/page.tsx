"use client";

import { Suspense, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowLeftIcon } from "lucide-react";
import { toast } from "sonner";

import { authApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { PasswordStrength, passwordProblemKeys, PASSWORD_MIN_LENGTH } from "@/components/password-strength";
import { AuthCard, AuthHeading, AuthLayout, PasswordInput } from "@/components/auth-layout";
import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { firstInvalidResetField, isDeadResetToken, isRefusedPassword, publicErrorKey } from "./reset-logic";

function ResetForm() {
  const t = useT();
  const router = useRouter();
  const params = useSearchParams();
  const linkToken = params.get("token");
  const [token, setToken] = useState(linkToken ?? "");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [tried, setTried] = useState(false);
  const [dead, setDead] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);

  const problems = passwordProblemKeys(password);
  const mismatch = confirm.length > 0 && confirm !== password;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setTried(true);
    setFailure(null);
    // Nothing is disabled: a button that will not press says nothing about
    // why. Each missing thing is named next to its field instead, and focus
    // goes to the first of them.
    const invalid = firstInvalidResetField({
      needsToken: !linkToken, token, password, passwordWeak: problems.length > 0, confirm,
    });
    if (invalid || !token.trim()) {
      const field = e.currentTarget instanceof HTMLFormElement
        ? e.currentTarget.elements.namedItem(invalid ?? "token")
        : null;
      if (field instanceof HTMLElement) field.focus();
      return;
    }
    setBusy(true);
    try {
      await authApi.resetPassword(token.trim(), password);
      toast.success(t("auth.resetDone"));
      router.push("/login");
    } catch (err) {
      if (isDeadResetToken(err)) setDead(true);
      else if (isRefusedPassword(err)) setFailure(t("auth.passwordTooWeak"));
      else setFailure(t(publicErrorKey(err)));
    } finally {
      setBusy(false);
    }
  };

  if (dead) {
    return (
      <AuthCard>
        <div className="flex flex-col gap-5">
          {/* The form is gone: focus starts on this title, which reads it out. */}
          <AuthHeading title={t("auth.resetExpiredTitle")} description={t("auth.resetExpired")} focusTitle />
          <Link href="/forgot-password" className={buttonVariants({ variant: "default" }) + " w-full"}>
            {t("auth.requestNewLink")}
          </Link>
          <Link href="/login" className={buttonVariants({ variant: "ghost" }) + " w-full"}>
            <ArrowLeftIcon aria-hidden />
            {t("auth.backToLogin")}
          </Link>
        </div>
      </AuthCard>
    );
  }

  return (
    <AuthCard>
      <form method="post" onSubmit={submit} noValidate className="flex flex-col gap-5">
        <AuthHeading title={t("auth.resetTitle")} description={t("auth.resetDesc")} />
        {failure && <Callout tone="danger" variant="soft">{failure}</Callout>}
        {!linkToken && (
          <Field
            label={t("auth.resetCode")}
            hint={t("auth.resetCodeHint")}
            error={tried && !token.trim() ? t("auth.resetCodeRequired") : null}
          >
            <Input name="token" autoComplete="off" autoFocus value={token} onChange={(e) => setToken(e.target.value)} />
          </Field>
        )}
        <div className="flex flex-col gap-2">
          <Field
            label={t("auth.newPassword")}
            hint={t("login.passwordRules", { min: PASSWORD_MIN_LENGTH })}
            error={tried && problems.length > 0 ? t("auth.passwordTooWeak") : null}
          >
            <PasswordInput
              name="password" autoComplete="new-password" autoFocus={!!linkToken}
              value={password} onChange={(e) => setPassword(e.target.value)}
            />
          </Field>
          <PasswordStrength value={password} />
        </div>
        <Field label={t("auth.confirmPassword")} error={mismatch || (tried && confirm !== password) ? t("auth.passwordsDiffer") : null}>
          <PasswordInput
            name="confirm" autoComplete="new-password"
            value={confirm} onChange={(e) => setConfirm(e.target.value)}
          />
        </Field>
        <Button type="submit" className="w-full" loading={busy}>
          {busy ? t("common.saving") : t("auth.setNewPassword")}
        </Button>
        <Link href="/login" className={buttonVariants({ variant: "ghost" }) + " w-full"}>
          <ArrowLeftIcon aria-hidden />
          {t("auth.backToLogin")}
        </Link>
      </form>
    </AuthCard>
  );
}

export default function ResetPasswordPage() {
  return (
    <AuthLayout>
      <Suspense fallback={null}>
        <ResetForm />
      </Suspense>
    </AuthLayout>
  );
}
