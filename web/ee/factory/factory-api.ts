// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * `POST /api/factory/tasks` (src/ee/factory/): a task typed in by hand, with no
 * tracker behind it. The route exists only while a licence grants `factory`,
 * so its client sits on the licensed side of the boundary; the reads are in
 * `lib/factory.ts`.
 *
 * Refused with 402 `{code: "trial_limit"}` when a trial has used its tasks or
 * would reach beyond its repositories — the message is the server's sentence.
 */

import { api } from "@/lib/api";
import type { FactoryTask } from "@/lib/factory";

/** The server's limits on what may be typed (1..300, 0..20000). */
export const TITLE_MAX = 300;
export const DESCRIPTION_MAX = 20000;

export type NewFactoryTask = {
  title: string;
  description: string;
  repo_slugs: string[];
};

export const factoryWriteApi = {
  createTask: (token: string, body: NewFactoryTask) =>
    api<FactoryTask>("/api/factory/tasks", { method: "POST", token, json: body }),
};
