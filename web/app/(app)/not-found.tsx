"use client";

import { AppNotFoundPage } from "@/components/not-found-page";

/**
 * What a page inside the app shows when it calls `notFound()`: the shell
 * stays, the region says the page does not exist or is not visible. An
 * address that matches no route at all is answered by app/not-found.tsx,
 * which puts the same state inside the same frame.
 */
export default function AppNotFound() {
  return <AppNotFoundPage />;
}
