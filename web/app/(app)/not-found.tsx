"use client";

import { NotFoundState } from "@/components/ui/not-found-state";

/**
 * What a page inside the app shows when it calls `notFound()`: the shell
 * stays, the region says the page does not exist or is not visible. No page
 * calls `notFound()` yet, so nothing renders this today; it is the landing
 * place for the pages that will.
 */
export default function AppNotFound() {
  return <NotFoundState />;
}
