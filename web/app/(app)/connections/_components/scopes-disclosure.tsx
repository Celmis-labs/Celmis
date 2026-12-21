"use client";

import { TokenScopes, type MissingScopes } from "@/components/token-scopes";
import { useT } from "@/lib/i18n";

import { Disclosure } from "./field";

/**
 * The permissions the token needs, collapsed until asked for. There is one
 * list of them in the code base (components/token-scopes.tsx); this only puts
 * it behind a heading, and opens it when a check found something missing.
 */
export function ScopesDisclosure({
  provider,
  kind,
  missing,
  scopesChecked,
  open,
}: {
  provider: string;
  kind?: string | null;
  missing?: MissingScopes;
  scopesChecked?: boolean;
  open?: boolean;
}) {
  const t = useT();
  return (
    <Disclosure summary={t("connections.whatTokenNeeds")} open={open}>
      <TokenScopes provider={provider} kind={kind} missing={missing} scopesChecked={scopesChecked} />
    </Disclosure>
  );
}
