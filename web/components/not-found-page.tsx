"use client";

/**
 * The page an unknown address shows, in the frame the visitor is in.
 *
 * Next.js answers an address no route matches with the root not-found
 * (app/not-found.tsx), which is outside every route group: without it the
 * visitor got the framework's bare "404 | This page could not be found",
 * with no sidebar, no header and no link anywhere. Signed in, the same
 * NotFound state as inside the app is drawn inside the app frame, with a way
 * back to the Overview. Signed out, a plain card offers to sign in.
 */

import { Card } from "@/components/ui/card";
import { NotFoundState } from "@/components/ui/not-found-state";
import { PageShell } from "@/components/page-shell";
import { useT } from "@/lib/i18n";

/** Inside the app frame: the content region of a page that does not exist. */
export function AppNotFoundPage() {
  return (
    <PageShell>
      <NotFoundState titleAs="h1" />
    </PageShell>
  );
}

/** Outside it, for a visitor who is not signed in. */
export function PublicNotFoundPage() {
  const t = useT();
  return (
    <main className="flex min-h-screen items-center justify-center p-6">
      <Card className="w-full max-w-md">
        <NotFoundState titleAs="h1" backHref="/login" backLabel={t("login.signIn")} />
      </Card>
    </main>
  );
}
