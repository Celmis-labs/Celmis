"use client";
// Page-local until the shared ErrorState (F1) lands; replace then.

import { AlertTriangleIcon } from "lucide-react";

import { useT } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";

/** What went wrong, in a sentence, and the one thing to do about it. */
export function ErrorState({
  title, error, onRetry, action,
}: {
  title: string;
  error?: unknown;
  onRetry?: () => void;
  action?: React.ReactNode;
}) {
  const t = useT();
  const message = error instanceof Error ? error.message : typeof error === "string" ? error : "";
  return (
    <div role="alert">
      <EmptyState
        icon={AlertTriangleIcon}
        title={title}
        description={message || undefined}
        action={(
          <>
            {onRetry && (
              <Button size="sm" variant="outline" onClick={onRetry}>{t("common.retry")}</Button>
            )}
            {action}
          </>
        )}
      />
    </div>
  );
}
