"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { useT } from "@/lib/i18n";
import { classifyVerifyError, VERIFY_ERROR_KEY } from "@/lib/verify-error";

/** The translated sentence for a failed check; the provider's own text is not in it. */
export function verifyErrorSentence(
  t: (key: string, vars?: Record<string, string | number>) => string,
  name: string,
  raw: string | null | undefined,
): string {
  return t(VERIFY_ERROR_KEY[classifyVerifyError(raw)], { name });
}

/** What the provider said, kept one click away so the sentence stays short. */
export function ErrorDetails({ raw }: { raw: string | null | undefined }) {
  const t = useT();
  const [shown, setShown] = useState(false);
  if (!raw) return null;
  return (
    <span className="block">
      <Button
        type="button"
        variant="link"
        size="xs"
        aria-expanded={shown}
        onClick={() => setShown((v) => !v)}
      >
        {shown ? t("connections.verifyError.hideDetails") : t("connections.verifyError.showDetails")}
      </Button>
      {shown && <code className="block break-words font-mono text-xs">{raw}</code>}
    </span>
  );
}
