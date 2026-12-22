"use client";

import type { UseQueryResult } from "@tanstack/react-query";
import type { LucideIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { SkeletonRows } from "@/components/ui/skeleton";
import { useT } from "@/lib/i18n";

/**
 * Standard loading / error / empty / data switch for a useQuery result.
 *
 * - loading → list-shaped skeleton rows (3 by default)
 * - error   → danger Callout with the message and a Retry button; with
 *             `humanErrors`, an ErrorState instead (a sentence, Retry, details)
 * - data is an empty array AND `empty` given → EmptyState
 * - otherwise → children(data)
 */
export function QueryState<T>({
  query,
  empty,
  skeleton = 3,
  humanErrors = false,
  children,
}: {
  query: UseQueryResult<T>;
  empty?: { icon?: LucideIcon; title: string; description?: string; action?: React.ReactNode };
  skeleton?: number;
  /** Show a failure as `ErrorState` (a human sentence, Retry, "Show details")
   *  instead of the raw message in a Callout. Off by default. */
  humanErrors?: boolean;
  children: (data: T) => React.ReactNode;
}) {
  const t = useT();

  if (query.isError && humanErrors) {
    return (
      <ErrorState
        error={query.error}
        onRetry={() => query.refetch()}
        retrying={query.isFetching}
      />
    );
  }

  if (query.isError) {
    return (
      // Said when it replaces the content: the load failed after the page
      // was already on screen.
      <Callout tone="danger" role="alert">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span>
            {t("common.loadError")}
            {query.error instanceof Error && query.error.message ? `: ${query.error.message}` : ""}
          </span>
          <Button size="sm" variant="outline" onClick={() => query.refetch()}>
            {t("common.retry")}
          </Button>
        </div>
      </Callout>
    );
  }

  // isPending also covers token-gated queries (`enabled: !!token`) that have
  // not started yet — skeletons are the right thing to show there too.
  if (query.isPending || query.data === undefined) {
    return <SkeletonRows rows={skeleton} />;
  }

  const data = query.data;
  if (empty && Array.isArray(data) && data.length === 0) {
    return (
      <EmptyState
        icon={empty.icon}
        title={empty.title}
        description={empty.description}
        action={empty.action}
      />
    );
  }

  return <>{children(data)}</>;
}
