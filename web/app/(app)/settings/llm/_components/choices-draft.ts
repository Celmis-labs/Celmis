/**
 * What "unsaved" means on the Model choices tab, with no React in it.
 *
 * Every card keeps its draft in the page (the tab stays mounted while another
 * tab is open), and the page asks these functions three things: how many
 * things differ from what is saved, whether the draft can be saved at all,
 * and which of today's API calls a card needs. The calls themselves are made
 * by the page; this file only decides.
 */

/** Everything a profile card lets you edit. Fields a surface does not have
 *  stay at their saved value and never count. */
export type ProfileFields = {
  provider: string;
  model: string;
  dims: string;
  baseUrl: string;
  localKey: string;
  fallbackModel: string;
  baseReasoning: string;
  engine: string;
  language: string;
  docsLanguage: string;
  docsEngine: string;
};

export type ProfileScope = {
  surface: string;
  embeddings: boolean;
  /** Self-hosted server picked: base URL and key apply. */
  isLocal: boolean;
  /** False when the provider/model form is not on screen (Claude Code engine,
   *  environment-pinned embeddings, the embeddings info entry): nothing it
   *  holds can be saved. */
  profileVisible: boolean;
  /** Whether the person may edit at all. */
  editable: boolean;
};

export type ProfileDiff = {
  /** Provider or model (picking a provider clears the model: one change). */
  selection: boolean;
  dims: boolean;
  baseUrl: boolean;
  localKey: boolean;
  fallback: boolean;
  reasoning: boolean;
  engine: boolean;
  language: boolean;
  docsLanguage: boolean;
  docsEngine: boolean;
  /** The profile call (`saveConfig({profiles})` / `saveEmbeddings`) is needed. */
  needsProfileCall: boolean;
  count: number;
};

const none = (): ProfileDiff => ({
  selection: false, dims: false, baseUrl: false, localKey: false, fallback: false,
  reasoning: false, engine: false, language: false, docsLanguage: false, docsEngine: false,
  needsProfileCall: false, count: 0,
});

export function profileDiff(saved: ProfileFields, draft: ProfileFields, scope: ProfileScope): ProfileDiff {
  const d = none();
  if (!scope.editable) return d;
  const review = scope.surface === "review";
  const chat = scope.surface === "chat";
  if (scope.profileVisible) {
    d.selection = draft.provider !== saved.provider || draft.model !== saved.model;
    d.dims = scope.embeddings && draft.dims.trim() !== saved.dims.trim();
    d.baseUrl = scope.isLocal && draft.baseUrl.trim() !== saved.baseUrl.trim();
    d.localKey = scope.isLocal && draft.localKey.trim() !== "";
    d.fallback = review && draft.fallbackModel.trim() !== saved.fallbackModel.trim();
    d.reasoning = review && !scope.isLocal && draft.baseReasoning.trim() !== saved.baseReasoning.trim();
  }
  // Review language and engine live on the review card, documentation
  // language and engine on the chat card, whatever the profile form shows.
  d.engine = review && draft.engine !== saved.engine;
  d.language = review && draft.language !== saved.language;
  d.docsLanguage = chat && draft.docsLanguage !== saved.docsLanguage;
  d.docsEngine = chat && draft.docsEngine !== saved.docsEngine;
  d.needsProfileCall = d.selection || d.dims || d.baseUrl || d.localKey || d.fallback || d.reasoning;
  d.count = [
    d.selection, d.dims, d.baseUrl, d.localKey, d.fallback, d.reasoning,
    d.engine, d.language, d.docsLanguage, d.docsEngine,
  ].filter(Boolean).length;
  return d;
}

export type ProfileProblem = "model" | "baseUrl" | "fallback" | null;

/** Why a profile call cannot be made yet, the same refusals the per-card Save
 *  button used to apply, now only to a card that has a profile change. */
export function profileProblem(draft: ProfileFields, scope: ProfileScope, diff: ProfileDiff): ProfileProblem {
  if (!diff.needsProfileCall) return null;
  if (!draft.model) return "model";
  if (scope.isLocal && !draft.baseUrl.trim()) return "baseUrl";
  if (scope.surface === "review" && draft.fallbackModel.trim() !== ""
    && draft.fallbackModel.trim() === draft.model.trim()) return "fallback";
  return null;
}

/** A list of flat string records (the review agents), changed anywhere? Counts
 *  agents that differ, not fields, because one row is one thing to the reader. */
export function changedRows<K extends string>(
  keys: readonly K[],
  saved: Record<K, Record<string, string>>,
  draft: Record<K, Record<string, string>>,
): K[] {
  return keys.filter((k) => {
    const a = saved[k] ?? {};
    const b = draft[k] ?? {};
    const fields = new Set([...Object.keys(a), ...Object.keys(b)]);
    for (const f of fields) if ((a[f] ?? "").trim() !== (b[f] ?? "").trim()) return true;
    return false;
  });
}

/** The vector-store card. `type` is "" until the person picks one. */
export function vectorStoreChanges(
  savedType: string | undefined,
  /** The address as of the last successful save in this visit ("" at load). */
  savedUrl: string,
  draft: { type: string; url: string; key: string },
): number {
  let n = 0;
  if (draft.type !== "" && draft.type !== (savedType ?? "local")) n += 1;
  if (draft.url.trim() !== savedUrl.trim()) n += 1;
  if (draft.key.trim() !== "") n += 1;
  return n;
}

/** What a card tells the page about itself. */
export type CardReport = {
  title: string;
  count: number;
  /** False while the draft cannot be saved; `note` says why. */
  valid: boolean;
  note?: string;
};

export type SaveRound = { saved: string[]; failed: { title: string; message: string }[] };

/** Cards that have something to save, in page order. */
export function dirtyCards(order: string[], reports: Record<string, CardReport>): string[] {
  return order.filter((id) => (reports[id]?.count ?? 0) > 0);
}

export function totalChanges(reports: Record<string, CardReport>): number {
  return Object.values(reports).reduce((n, r) => n + r.count, 0);
}

/** The first reason the tab cannot be saved, or null. */
export function blockingNote(order: string[], reports: Record<string, CardReport>): string | null {
  for (const id of dirtyCards(order, reports)) {
    const r = reports[id];
    if (!r.valid) return r.note ?? r.title;
  }
  return null;
}

/**
 * Saves every changed card, one call each, in order. A card that fails is
 * reported and the rest still go: nothing the person typed elsewhere is lost.
 */
export async function saveCards(
  order: string[],
  reports: Record<string, CardReport>,
  save: (id: string) => Promise<void>,
): Promise<SaveRound> {
  const round: SaveRound = { saved: [], failed: [] };
  for (const id of dirtyCards(order, reports)) {
    const title = reports[id].title;
    try {
      await save(id);
      round.saved.push(title);
    } catch (e) {
      round.failed.push({ title, message: e instanceof Error ? e.message : String(e) });
    }
  }
  return round;
}
