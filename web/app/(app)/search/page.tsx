"use client";

/**
 * /search: symbols, documentation and packs, one box (Code › Search).
 *
 * Symbols come from the code graphs of every indexed repository, documentation
 * from a semantic search over what the generator wrote, packs from the packs
 * this person may see. The page is the workspace in `_components`; it only
 * names the default scope. `?q=` from chat citations and the command palette
 * fills the box and runs the search.
 */

import { Suspense } from "react";

import { SearchWorkspace } from "./_components/search-workspace";

export default function SearchPage() {
  return (
    <Suspense fallback={null}>
      <SearchWorkspace defaultScope="code" tabsSet="qa" />
    </Suspense>
  );
}
