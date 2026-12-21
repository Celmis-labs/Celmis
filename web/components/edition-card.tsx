"use client";

/**
 * Which edition this API is running, and the licence behind it — on
 * /admin/health.
 *
 * Everyone who reaches the page sees the edition line. A GLOBAL admin also
 * sees the licence in force (customer, features, expiry, where it came from),
 * every key of the installation's SET of keys (paid modules and a trial, each
 * with its own state), and the installation id a trial is issued for; and can
 * paste a key to ADD it, or remove one entered here — `GET/PUT/DELETE
 * /api/license[/{id}]` (src/ee/license_router.py). The API applies it at
 * once, so after a change this card drops the cached capabilities and
 * workspace-role queries: the Analytics tab and the SSO button follow without
 * a reload or a restart.
 *
 * When `CELMIS_LICENSE_KEY` / `CELMIS_LICENSE_FILE` is set on the API, the
 * licence is managed there: the card says so and offers no form (the API
 * would answer 409). A build without src/ee reports `features.license` off,
 * and the form is hidden then too. The token itself is never shown back.
 */
import { useState } from "react";
import { BadgeCheckIcon } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSession } from "next-auth/react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { Textarea } from "@/components/ui/textarea";
import { ApiError, licenseApi, type LicenseKey, type LicenseState } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { featureOff, useCapabilities } from "@/lib/use-capabilities";
import { useToken } from "@/lib/use-token";

/** Licence feature name → i18n key; unknown names are shown as they are. */
const FEATURE_KEY: Record<string, string> = {
  sso: "edition.feature.sso",
  analytics: "edition.feature.analytics",
  factory: "edition.feature.factory",
  factory_outcomes: "edition.feature.factory_outcomes",
};

/** Trial limit name → i18n key; unknown names are shown as they are. */
const LIMIT_KEY: Record<string, string> = {
  tasks: "ee.license.limit.tasks",
  repos: "ee.license.limit.repos",
};

/** `source` on GET /api/license → i18n key. */
const SOURCE_KEY: Record<string, string> = {
  env_key: "ee.license.source.env_key",
  env_file: "ee.license.source.env_file",
  ui: "ee.license.source.ui",
};

const LICENSE_KEY = ["license"] as const;

export function EditionCard() {
  const t = useT();
  const caps = useCapabilities();
  const { data: session } = useSession();
  const isAdmin = Boolean(session?.isAdmin);

  const data = caps.data;
  const enterprise = data?.edition === "enterprise";

  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="flex items-center gap-2 text-base">
          <BadgeCheckIcon className="h-4 w-4" aria-hidden />
          {t("edition.title")}
          {data && (
            <Badge variant="outline">
              {enterprise
                ? t("edition.enterprise")
                : data.edition === "community"
                  ? t("edition.community")
                  : data.edition}
            </Badge>
          )}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {!data && !caps.isPending && (
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("edition.unknown")}</p>
        )}
        {isAdmin && data && <AdminLicence canManage={!featureOff(data, "license")} />}
      </CardContent>
    </Card>
  );
}

function AdminLicence({ canManage }: { canManage: boolean }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const { confirm, dialog } = useConfirm();
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);

  const state = useQuery({
    queryKey: LICENSE_KEY,
    queryFn: () => licenseApi.get(token!),
    enabled: !!token && canManage,
    retry: false,
  });

  const applied = (next: LicenseState) => {
    qc.setQueryData(LICENSE_KEY, next);
    // Capabilities decide the Analytics tab and the SSO button; the
    // workspace-role query decides who may open Analytics. Both prefixes.
    void qc.invalidateQueries({ queryKey: ["capabilities"] });
    void qc.invalidateQueries({ queryKey: ["workspaces-me"] });
  };
  // The API's 409/422 `detail` is a sentence meant for the admin; anything
  // else (a list of validation errors, a proxy's HTML page) is not.
  const failed = (e: unknown) => {
    const body = e instanceof ApiError ? e.body : null;
    const detail =
      body && typeof body === "object" ? (body as { detail?: unknown }).detail : undefined;
    setError(typeof detail === "string" && detail ? detail : t("ee.license.errorGeneric"));
  };

  const activate = useMutation({
    mutationFn: () => licenseApi.add(token!, draft.trim()),
    onMutate: () => setError(null),
    onSuccess: (next) => {
      applied(next);
      setDraft("");
      toast.success(t("ee.license.activated"));
    },
    onError: failed,
  });

  const remove = useMutation({
    mutationFn: (id: string) => licenseApi.remove(token!, id),
    onMutate: () => setError(null),
    onSuccess: (next) => {
      applied(next);
      toast.success(t("ee.license.removed"));
    },
    onError: failed,
  });

  const s = state.data;
  const lic = s?.license ?? null;
  const keys = s?.keys ?? [];
  const featureNames = (features: string[]) =>
    features.length
      ? features.map((f) => (FEATURE_KEY[f] ? t(FEATURE_KEY[f]) : f)).join(", ")
      : "—";
  // "Paste the key below" only while there is a form below to paste into.
  const formShown = canManage && !!s && !s.managed_by_env;

  return (
    <div className="space-y-3">
      {lic ? (
        <dl className="grid gap-x-6 gap-y-1 sm:grid-cols-[max-content_1fr]">
          <dt className="text-[var(--color-muted-foreground)]">{t("edition.customer")}</dt>
          <dd>{lic.customer}</dd>
          <dt className="text-[var(--color-muted-foreground)]">{t("edition.expires")}</dt>
          <dd className={lic.expired ? "font-semibold text-[var(--color-destructive)]" : undefined}>
            {formatDate(lic.expires_at)}
            {lic.expired && ` — ${t("edition.expired")}`}
          </dd>
          <dt className="text-[var(--color-muted-foreground)]">{t("edition.features")}</dt>
          <dd>{featureNames(lic.features)}</dd>
          <dt className="text-[var(--color-muted-foreground)]">{t("ee.license.issued")}</dt>
          <dd>{formatDate(lic.issued_at)}</dd>
          {s?.source && (
            <>
              <dt className="text-[var(--color-muted-foreground)]">{t("ee.license.sourceLabel")}</dt>
              <dd>{SOURCE_KEY[s.source] ? t(SOURCE_KEY[s.source]) : s.source}</dd>
            </>
          )}
        </dl>
      ) : (
        <p className="text-xs text-[var(--color-muted-foreground)]">
          {t(formShown ? "edition.communityHint" : "edition.communityHintEnv")}
        </p>
      )}

      {s?.problem && (
        <Callout tone="warning">{t("ee.license.problem", { reason: s.problem })}</Callout>
      )}

      {keys.length > 0 && (
        <div className="space-y-2">
          <p className="text-xs font-medium">{t("ee.license.keysTitle")}</p>
          <ul className="space-y-2">
            {keys.map((k) => (
              <KeyRow
                key={k.id}
                k={k}
                featureNames={featureNames}
                canRemove={canManage && !s?.managed_by_env && k.removable}
                removing={remove.isPending && remove.variables === k.id}
                onRemove={async () => {
                  if (
                    await confirm({
                      title: t("ee.license.removeKeyConfirmTitle"),
                      description: t("ee.license.removeKeyConfirmBody"),
                      confirmLabel: t("ee.license.removeKey"),
                      danger: true,
                    })
                  ) {
                    remove.mutate(k.id);
                  }
                }}
              />
            ))}
          </ul>
        </div>
      )}

      {s?.installation_id && (
        <p className="text-xs text-[var(--color-muted-foreground)]">
          {t("ee.license.installationId")}{" "}
          <code className="select-all font-mono">{s.installation_id}</code>
        </p>
      )}

      {!canManage ? null : s?.managed_by_env ? (
        <Callout tone="info">
          {t("ee.license.managedByEnv", { variable: s.env_variable ?? "CELMIS_LICENSE_KEY" })}
        </Callout>
      ) : formShown ? (
        <div className="space-y-2">
          <label htmlFor="licence-key" className="block text-xs font-medium">
            {keys.length ? t("ee.license.addLabel") : t("ee.license.pasteLabel")}
          </label>
          <Textarea
            id="licence-key"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder={t("ee.license.placeholder")}
            spellCheck={false}
            autoComplete="off"
            className="font-mono text-xs"
            rows={3}
          />
          {error && <Callout tone="danger">{error}</Callout>}
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              disabled={!draft.trim() || activate.isPending}
              onClick={() => activate.mutate()}
            >
              {activate.isPending ? t("ee.license.activating") : t("ee.license.activate")}
            </Button>
          </div>
        </div>
      ) : state.isError ? (
        <p className="text-xs text-[var(--color-muted-foreground)]">{t("ee.license.loadFailed")}</p>
      ) : null}
      {dialog}
    </div>
  );
}

function KeyRow({
  k,
  featureNames,
  canRemove,
  removing,
  onRemove,
}: {
  k: LicenseKey;
  featureNames: (features: string[]) => string;
  canRemove: boolean;
  removing: boolean;
  onRemove: () => void;
}) {
  const t = useT();
  const limits = Object.entries(k.limits ?? {});
  return (
    <li className="rounded-md border border-[var(--color-border)] p-2 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="outline">
          {k.type === "trial" ? t("ee.license.type.trial") : t("ee.license.type.paid")}
        </Badge>
        <span className="font-medium">{k.customer ?? "—"}</span>
        <code className="font-mono text-[var(--color-muted-foreground)]">{k.id}</code>
        {canRemove && (
          <Button
            size="sm"
            variant="outline"
            className="ml-auto"
            disabled={removing}
            onClick={onRemove}
          >
            {t("ee.license.removeKey")}
          </Button>
        )}
      </div>
      <dl className="mt-1 grid gap-x-4 gap-y-0.5 sm:grid-cols-[max-content_1fr]">
        {k.features.length > 0 && (
          <>
            <dt className="text-[var(--color-muted-foreground)]">{t("edition.features")}</dt>
            <dd>{featureNames(k.features)}</dd>
          </>
        )}
        {k.expires_at && (
          <>
            <dt className="text-[var(--color-muted-foreground)]">{t("edition.expires")}</dt>
            <dd className={k.expired ? "font-semibold text-[var(--color-destructive)]" : undefined}>
              {formatDate(k.expires_at)}
            </dd>
          </>
        )}
        {!k.problem && k.type === "paid" && (
          <>
            <dt className="text-[var(--color-muted-foreground)]">{t("ee.license.seats")}</dt>
            <dd>{k.seats ?? t("ee.license.unlimited")}</dd>
          </>
        )}
        {limits.length > 0 && (
          <>
            <dt className="text-[var(--color-muted-foreground)]">{t("ee.license.limits")}</dt>
            <dd>
              {limits
                .map(([name, n]) => `${LIMIT_KEY[name] ? t(LIMIT_KEY[name]) : name}: ${n}`)
                .join(", ")}
            </dd>
          </>
        )}
      </dl>
      {k.problem && (
        <p className="mt-1 text-[var(--color-warning)]">
          {t("ee.license.keyProblem", { reason: k.problem })}
        </p>
      )}
    </li>
  );
}
