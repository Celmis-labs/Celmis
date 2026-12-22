"use client";

/**
 * /codebase/search: the same search as /search, opened on the Packs scope.
 *
 * Packs are searched over exactly what this person may see, the same files an
 * agent connected with their token sees. "Brief for a task", which used to sit
 * beside it, is on the page of each pack.
 */

import { Suspense } from "react";

import { SearchWorkspace } from "../../search/_components/search-workspace";

export default function CodebaseSearchPage() {
  return (
    <Suspense fallback={null}>
      <SearchWorkspace defaultScope="packs" tabsSet="codebase" tour="page-codebase-search" />
    </Suspense>
  );
}
