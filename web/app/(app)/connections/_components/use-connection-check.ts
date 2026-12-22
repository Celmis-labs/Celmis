"use client";

import { useQuery } from "@tanstack/react-query";

import { api, type ConnectionStatus, type ConnectionVerifyResult } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { providerDisplayName } from "@/lib/verify-error";
import type { RunStatus } from "@/components/ui/status";

import { verifyErrorSentence } from "./verify-error";

/** What a row says about the saved token without anyone opening anything. */
export type RowState = {
  status: RunStatus;
  label: string;
  failed: boolean;
  /** One translated sentence for the failure. */
  error: string | null;
  /** What the provider said, for "Show details". */
  raw: string | null;
};

/** The host answered, and refused the token (as opposed to being unreachable). A 403 is not
 * counted: hosts also send it for rate limits and missing repository access. */
const REFUSED = /\b401\b|unauthori[sz]ed|expired|revoked|bad credentials|invalid.*token|token.*invalid/i;

/**
 * Checks a saved token once when the row appears (and at most every five
 * minutes after), so an expired token shows on its row. Nothing is asked of a
 * provider that is not connected. A request that fails to arrive says nothing
 * about the token, so it leaves the row as "Connected".
 */
export function useConnectionCheck(provider: string, current: ConnectionStatus | undefined) {
  const token = useToken();
  const connected = Boolean(current?.connected);
  return useQuery({
    queryKey: ["connection-check", provider, current?.updated_at ?? null],
    queryFn: () =>
      api<ConnectionVerifyResult>(`/api/connections/${provider}/verify`, { method: "POST", token }),
    enabled: !!token && connected,
    staleTime: 5 * 60 * 1000,
    retry: false,
    refetchOnWindowFocus: false,
  });
}

export function rowState(
  t: ReturnType<typeof useT>,
  current: ConnectionStatus | undefined,
  check: ConnectionVerifyResult | undefined,
  name = "",
): RowState {
  if (!current?.connected) {
    return { status: "skipped", label: t("connections.notConnected"), failed: false, error: null, raw: null };
  }
  if (check && !check.ok) {
    const raw = check.error ?? null;
    const error = verifyErrorSentence(t, name, raw);
    return REFUSED.test(raw ?? "")
      ? { status: "failed", label: t("connections.tokenExpired"), failed: true, error, raw }
      : { status: "failed", label: t("connections.cannotVerify"), failed: true, error, raw };
  }
  const meta = current.metadata ?? {};
  const missing = check?.missing_scopes?.length
    ?? (Array.isArray(meta.missing_scopes) ? meta.missing_scopes.length : 0);
  if (missing > 0) {
    return { status: "partial", label: t("connections.missingPermissions"), failed: false, error: null, raw: null };
  }
  return { status: "success", label: t("connections.connected"), failed: false, error: null, raw: null };
}

export function useRowState(provider: string, current: ConnectionStatus | undefined) {
  const t = useT();
  const check = useConnectionCheck(provider, current);
  return { check, state: rowState(t, current, check.data, providerDisplayName(provider)) };
}
