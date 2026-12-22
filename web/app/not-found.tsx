/**
 * Any address no route matches (/nope, /repositories/x/y/z), and a
 * `notFound()` outside the (app) group.
 *
 * Signed in: the app frame (the same layout every app page has, so the
 * sidebar, the breadcrumb bar and the person's choice of navigation are all
 * there) around the NotFound state, with a way back to the Overview. Signed
 * out: a plain card with a link to sign in. `notFound()` inside the (app)
 * group still lands on app/(app)/not-found.tsx, which draws the same state
 * inside the frame that is already around it.
 *
 * Next puts app/(app)/template.tsx between the layout and every page of the
 * group, but not around this file, which sits outside the group. It is added
 * here by hand, so this page gets the same fade-in and the same flex column
 * as a notFound() inside the group.
 */
import { auth } from "@/auth";
import { AppNotFoundPage, PublicNotFoundPage } from "@/components/not-found-page";

import AppLayout from "./(app)/layout";
import AppTemplate from "./(app)/template";

export default async function NotFound() {
  // A session that cannot be read is treated as none: the public card still
  // gives a way on, a thrown error here would give the bare 500 instead.
  const session = await auth().catch(() => null);
  if (!session?.celmisToken) return <PublicNotFoundPage />;
  return (
    <AppLayout>
      <AppTemplate>
        <AppNotFoundPage />
      </AppTemplate>
    </AppLayout>
  );
}
