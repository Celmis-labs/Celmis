"use client";
// Page-local: no shared component for this yet.

/**
 * The email-and-password part of the sign-in card, in both modes (sign in and
 * create an account). It draws fields and validates what the browser can; it
 * does not talk to the server. The sign-in page and the invitation card each
 * own their own `signIn` call and pass the answer back as `error`.
 */

import Link from "next/link";
import { useRef, useState } from "react";

import { PasswordInput } from "@/components/auth-layout";
import { PasswordStrength, passwordProblemKeys, PASSWORD_MIN_LENGTH } from "@/components/password-strength";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useT } from "@/lib/i18n";

export type Credentials = { email: string; password: string; name: string };

export function CredentialsForm({
  mode,
  pending,
  error,
  onSubmit,
  submitVariant = "default",
  showForgot = true,
  autoFocus = true,
}: {
  mode: "login" | "signup";
  pending: boolean;
  /** One sentence for the password field: what the server answered. */
  error: string | null;
  onSubmit: (values: Credentials) => void;
  /** `outline` when another button on the card is the one filled action. */
  submitVariant?: "default" | "outline";
  showForgot?: boolean;
  autoFocus?: boolean;
}) {
  const t = useT();
  const signup = mode === "signup";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [tooWeak, setTooWeak] = useState(false);
  const passwordRef = useRef<HTMLInputElement>(null);

  const submit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const values: Credentials = {
      email: String(form.get("email") || "").trim(),
      password: String(form.get("password") || ""),
      name: String(form.get("name") || ""),
    };
    if (!values.email || !values.password) return;
    if (signup && passwordProblemKeys(values.password, values.email).length > 0) {
      setTooWeak(true);
      passwordRef.current?.focus();
      return;
    }
    setTooWeak(false);
    onSubmit(values);
  };

  const passwordError = tooWeak ? t("auth.passwordTooWeak") : error;
  const ids = signup ? { email: "email-su", password: "password-su" } : { email: "email", password: "password" };

  return (
    <form method="post" onSubmit={submit} className="flex flex-col gap-4">
      {signup && (
        <Field label={t("login.name")} optional>
          <Input name="name" type="text" autoComplete="name" />
        </Field>
      )}
      <Field label={t("login.email")} id={ids.email}>
        <Input
          name="email" type="email" autoComplete="email" required autoFocus={autoFocus}
          {...(signup ? { value: email, onChange: (e) => setEmail(e.target.value) } : {})}
        />
      </Field>
      <div className="flex flex-col gap-2">
        <Field
          label={t("login.password")}
          id={ids.password}
          error={passwordError}
          hint={signup ? t("login.passwordRules", { min: PASSWORD_MIN_LENGTH }) : undefined}
        >
          <PasswordInput
            ref={passwordRef}
            name="password"
            autoComplete={signup ? "new-password" : "current-password"}
            required
            minLength={signup ? PASSWORD_MIN_LENGTH : undefined}
            {...(signup
              ? { value: password, onChange: (e: React.ChangeEvent<HTMLInputElement>) => { setPassword(e.target.value); setTooWeak(false); } }
              : {})}
          />
        </Field>
        {signup && <PasswordStrength value={password} email={email} />}
        {!signup && showForgot && (
          <Link
            href="/forgot-password"
            className="-my-2 inline-flex min-h-11 items-center self-end rounded text-xs text-[var(--color-muted-foreground)] underline hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] sm:my-0 sm:min-h-0"
          >
            {t("login.forgotPassword")}
          </Link>
        )}
      </div>
      <Button type="submit" variant={submitVariant} loading={pending} className="w-full">
        {signup
          ? pending ? t("login.creatingAccount") : t("login.createAccount")
          : pending ? t("login.signingIn") : t("login.signIn")}
      </Button>
      {signup && (
        <p className="text-center text-xs text-[var(--color-muted-foreground)]">{t("login.whatNext")}</p>
      )}
    </form>
  );
}
