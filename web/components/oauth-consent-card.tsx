"use client";

/**
 * What a person reads before letting an app into Celmis: who is asking, where
 * they are sent afterwards, what it can do in plain words, in which workspace.
 * Presentational only; the page (app/oauth/consent) owns the data and the calls.
 *
 * The app's name is whatever the client called itself when it registered, so
 * it is shown as text (never as markup) and always next to the host the browser
 * will be sent to, which the client cannot choose freely.
 */

import { CheckIcon } from "lucide-react";

import { AuthCard, AuthHeading } from "@/components/auth-layout";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Checkbox } from "@/components/ui/checkbox";
import { Field } from "@/components/ui/field";
import { KeyValueList, type KeyValueItem } from "@/components/ui/key-value";
import { Select } from "@/components/ui/select";
import { useT } from "@/lib/i18n";
import { isWriteScope, scopeKey, type ConsentInfo } from "@/lib/oauth-consent";

export interface OAuthConsentCardProps {
  info: ConsentInfo;
  /** The slug of the workspace the grant is for. */
  workspace: string;
  onWorkspace: (slug: string) => void;
  /** The offered write scopes that are ticked. */
  chosen?: string[];
  onToggle?: (scope: string) => void;
  /** The address the person is signed in with, shown before they allow. */
  account?: string | null;
  busy: boolean;
  error: string | null;
  onAllow: () => void;
  onDeny: () => void;
}

export function OAuthConsentCard(p: OAuthConsentCardProps) {
  const t = useT();
  const { info } = p;
  const granted = info.scopes.filter((s) => s.granted);
  const withheld = info.scopes.filter((s) => !s.granted);
  const offer = info.offer ?? [];
  const chosen = p.chosen ?? [];
  const canAllow = !info.blocked && !p.busy;

  const facts: KeyValueItem[] = [];
  if (info.workspaces.length <= 1) {
    facts.push({ key: t("oauth.consent.workspace"), value: info.workspace.name });
  }
  if (p.account) facts.push({ key: t("oauth.consent.account"), value: p.account });

  return (
    <AuthCard data-testid="oauth-consent">
      <div className="flex flex-col gap-5">
        {/* Focus starts here, on the title: neither Allow nor Deny is
            pre-pressed, so Enter on arrival decides nothing. */}
        <AuthHeading
          focusTitle
          title={t("oauth.consent.title", { app: info.client.name })}
          description={t("oauth.consent.redirects", { host: info.client.redirect_host })}
        />

        <section aria-labelledby="oauth-can-do" className="space-y-2">
          <h2 id="oauth-can-do" className="text-sm font-medium">{t("oauth.consent.canDo")}</h2>
          <ul className="space-y-2 text-sm" data-testid="oauth-scopes">
            {granted.map((s) => (
              <li key={s.scope} className="flex items-start gap-2">
                <CheckIcon aria-hidden className="mt-0.5 size-4 shrink-0 text-[var(--color-success)]" />
                <span>
                  {t(scopeKey(s.scope))}
                  {isWriteScope(s.scope) && (
                    <strong className="ml-1 font-medium text-[var(--color-warning)]">{t("oauth.consent.changes")}</strong>
                  )}
                </span>
              </li>
            ))}
          </ul>
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("oauth.consent.ownAccess")}</p>
        </section>

        {offer.length > 0 && !info.blocked && (
          <fieldset className="space-y-2" data-testid="oauth-offer">
            <legend className="mb-1 text-sm font-medium">{t("oauth.consent.offer")}</legend>
            {offer.map((o) => (
              <label key={o.scope} className="flex min-h-11 items-start gap-2.5 text-sm sm:min-h-0">
                <Checkbox
                  className="mt-0.5"
                  checked={chosen.includes(o.scope)}
                  disabled={p.busy}
                  onChange={() => p.onToggle?.(o.scope)}
                  data-testid={`oauth-offer-${o.scope}`}
                />
                <span>{t(scopeKey(o.scope))}</span>
              </label>
            ))}
            <p className="text-xs text-[var(--color-muted-foreground)]">{t("oauth.consent.offerHint")}</p>
          </fieldset>
        )}

        {withheld.length > 0 && (
          <Callout tone="warning" variant="soft">
            <div className="font-medium">{t("oauth.consent.withheld")}</div>
            <ul className="mt-1 list-disc pl-5">
              {withheld.map((s) => (
                <li key={s.scope}>{t(scopeKey(s.scope))}{s.reason ? ` (${s.reason})` : ""}</li>
              ))}
            </ul>
          </Callout>
        )}

        {info.workspaces.length > 1 && (
          <Field label={t("oauth.consent.workspace")}>
            {(f) => (
              <div data-testid="oauth-workspace">
                <Select
                  id={f.id}
                  className="w-full"
                  value={p.workspace}
                  disabled={p.busy}
                  onChange={p.onWorkspace}
                  options={info.workspaces.map((w) => ({ value: w.slug, label: w.name }))}
                />
              </div>
            )}
          </Field>
        )}
        {facts.length > 0 && <KeyValueList items={facts} />}

        {!info.client.registered_by_administrator && (
          <Callout tone="info" variant="soft">{t("oauth.consent.unverified")}</Callout>
        )}
        {info.blocked && (
          <Callout tone="danger" variant="soft">
            <p>{info.blocked}</p>
            <p className="mt-1 text-[var(--color-muted-foreground)]">{t("oauth.consent.adminHint")}</p>
          </Callout>
        )}
        {p.error && <Callout tone="danger" variant="soft">{p.error}</Callout>}

        <div className="grid grid-cols-2 gap-2">
          <Button variant="outline" onClick={p.onDeny} disabled={p.busy} data-testid="oauth-deny">
            {t("oauth.consent.deny")}
          </Button>
          <Button onClick={p.onAllow} disabled={!canAllow} loading={p.busy} data-testid="oauth-allow">
            {t("oauth.consent.allow")}
          </Button>
        </div>
        <p className="text-xs text-[var(--color-muted-foreground)]">{t("oauth.consent.revokeIn")}</p>
      </div>
    </AuthCard>
  );
}
