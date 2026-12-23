"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * "Start on my machine" (`POST /api/factory/tasks/{id}/placement`,
 * `{placement: "local" | "server"}`): the task's next clarify, plan and
 * implementation runs work on the caller's own machine, through their own
 * runner (`celmis runner login`) and their own subscription; only that
 * person's runners take them. The checks run by the system stay on the
 * server. A run no runner has taken yet is made again in the new place; one
 * under way finishes where it is. The server refuses a second task of the
 * same person while a run of theirs is live, and says why.
 *
 * Shown to a person with factory access while runs of the task are still to
 * be made (pipeline.PLACEABLE), with a live runner of their own for every
 * repository of the task.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LaptopIcon, ServerIcon } from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { endedWith, factoryWriteApi, type MyRunner } from "@/ee/factory/factory-api";
import { latestArtifact, type FactoryStatusDoc, type FactoryTaskDetail } from "@/lib/factory";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

/** Where the server takes the choice (pipeline.PLACEABLE). */
export const PLACEABLE = ["new", "clarifying", "planning", "awaiting_plan_approval", "implementing"];

/** Where the task can be moved now: a status the server takes the choice in,
 *  and no run of it under way (a run under way finishes where it is, so a
 *  move then would only reach a later attempt). */
export function placeableNow(task: Pick<FactoryTaskDetail, "status" | "runs">): boolean {
  if (!PLACEABLE.includes(task.status)) return false;
  return !task.runs.some((r) => r.status === "active" || r.status === "awaiting_input");
}

/** The task's runs work on a person's own machine (its latest "placement" artifact). */
export function runsLocally(task: Pick<FactoryTaskDetail, "artifacts">): boolean {
  const row = latestArtifact(task.artifacts, "placement");
  if (!row) return false;
  try {
    return (JSON.parse(row.content) as { placement?: string }).placement === "local";
  } catch {
    return false;
  }
}

/** One of these runners is registered for every repository of the task. */
export function coversTask(runners: readonly MyRunner[], repos: readonly string[]): boolean {
  return repos.length > 0 && runners.some(
    (r) => r.placement === "local" && repos.every((slug) => r.repo_slugs.includes(slug)));
}

/** The one choice the page offers: to move the task to where it is not. A task
 *  on a person's machine offers the server; one on the server offers "my
 *  machine" only to someone whose runner covers its repositories. */
export function placementChoice(local: boolean, mine: boolean): "local" | "server" | null {
  if (local) return "server";
  return mine ? "local" : null;
}

export function StartOnMyMachine({ task, status }: { task: FactoryTaskDetail; status: FactoryStatusDoc }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const placeable = status.has_access && placeableNow(task);
  const runners = useQuery({
    queryKey: ["factory-my-runners"],
    queryFn: () => factoryWriteApi.myRunners(token!),
    enabled: !!token && placeable,
  });
  const choose = useMutation({
    mutationFn: (placement: "local" | "server") =>
      factoryWriteApi.setPlacement(token!, task.id, placement),
    onSuccess: (after, placement) => {
      const ended = endedWith(after);
      if (ended !== null) toast.error(ended || t("factory.loop.failed"));
      else toast.success(t(placement === "local" ? "factory.runner.local.started" : "factory.runner.local.backToServer"));
      void qc.invalidateQueries({ queryKey: ["factory-task", task.id] });
    },
    onError: (err) => toast.error(err.message || t("factory.loop.failed")),
  });

  if (!placeable) return null;
  const local = runsLocally(task);
  const mine = coversTask(runners.data?.runners ?? [], task.repo_slugs);
  const choice = placementChoice(local, mine);
  if (choice === null) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      {local && (
        <Badge variant="info" title={t("factory.runner.local.note")}>
          <LaptopIcon aria-hidden className="size-3.5" />
          {t("factory.placement.local")}
        </Badge>
      )}
      {choice === "local" ? (
        <Button size="sm" variant="outline" disabled={choose.isPending} onClick={() => choose.mutate("local")}>
          <LaptopIcon aria-hidden className="size-4" />
          {t("factory.runner.local.start")}
        </Button>
      ) : (
        <Button size="sm" variant="ghost" disabled={choose.isPending} onClick={() => choose.mutate("server")}>
          <ServerIcon aria-hidden className="size-4" />
          {t("factory.runner.local.toServer")}
        </Button>
      )}
    </div>
  );
}
