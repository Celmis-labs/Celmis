"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * "New task": a title, what is wanted, and the repositories it may touch.
 *
 * Drawn by the task list only for a person with factory access while a licence
 * grants the factory and, on a trial, while tasks remain. The server decides
 * again (402 `trial_limit`, 403): this only keeps the button from promising
 * what the API will refuse, and says the server's own sentence when it does.
 *
 * The repositories are the workspace's own (`GET /api/repos`). A trial's
 * repository limit is counted across the whole installation, so the pick
 * follows `repos_used` and `trial_repos` from the status document (see
 * `repoPickable`), exactly as the server counts them: every repository the
 * installation's tasks name, plus this task's new ones, at most
 * `limits.repos`. A repository the trial already counts adds nothing, a new
 * one needs a free place, and while the installation is already over the
 * limit nothing can be picked at all. On any licence a task names at most
 * REPOS_MAX repositories.
 *
 * The dialog is opened by a plain button, not a Radix trigger, so Radix has
 * nothing to give focus back to: `returnFocusTo` is the button that opened
 * it, and focus goes back there when it closes.
 */

import { useState, type RefObject } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  DESCRIPTION_MAX, TITLE_MAX, factoryWriteApi, repoPickable, trialReposOver, withinTrialRepos,
} from "@/ee/factory/factory-api";
import {
  AutonomyFields, autonomyField, effectiveLevel, workspaceLevelOf, type AutonomyChoice,
} from "@/ee/factory/task-autonomy";
import { api, type RepoOut } from "@/lib/api";
import { FACTORY_STATUS_KEY, type FactoryStatusDoc } from "@/lib/factory";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

export function NewTaskDialog({
  open,
  onOpenChange,
  status,
  returnFocusTo,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  status: FactoryStatusDoc;
  returnFocusTo?: RefObject<HTMLElement | null>;
}) {
  const t = useT();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className="max-w-xl"
        onCloseAutoFocus={(e) => {
          const opener = returnFocusTo?.current;
          if (opener?.isConnected) {
            e.preventDefault();
            opener.focus();
          }
        }}
      >
        <DialogHeader>
          <DialogTitle>{t("factory.new.title")}</DialogTitle>
          <DialogDescription>{t("factory.new.intro")}</DialogDescription>
        </DialogHeader>
        {open && <NewTaskForm status={status} onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  );
}

function NewTaskForm({ status, onDone }: { status: FactoryStatusDoc; onDone: () => void }) {
  const t = useT();
  const token = useToken();
  const router = useRouter();
  const qc = useQueryClient();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const [complex, setComplex] = useState(false);
  // Offered to the workspace's owner only: anyone else's level would be a 403.
  const [autonomy, setAutonomy] = useState<AutonomyChoice>("workspace");

  const repos = useQuery({
    queryKey: ["repos"],
    queryFn: () => api<RepoOut[]>("/api/repos", { token }),
    enabled: !!token,
  });
  const repoCap = typeof status.limits?.repos === "number" ? status.limits.repos : null;
  const taskCap = typeof status.limits?.tasks === "number" ? status.limits.tasks : null;
  const reposOver = trialReposOver(status);

  const create = useMutation({
    mutationFn: () =>
      factoryWriteApi.createTask(token!, {
        title: title.trim(),
        description: description.trim(),
        repo_slugs: picked,
        size_class: complex ? "complex" : "small",
        ...autonomyField(!!status.can_grant, autonomy),
      }),
    onSuccess: (task) => {
      toast.success(t("factory.new.created"));
      qc.invalidateQueries({ queryKey: ["factory-tasks"] });
      qc.invalidateQueries({ queryKey: FACTORY_STATUS_KEY });
      onDone();
      router.push(`/factory/${task.id}`);
    },
    // The server's sentence ("the trial has used its 2 tasks") says more than ours could.
    onError: (e: Error) => toast.error(e.message || t("factory.new.failed")),
  });

  const toggle = (slug: string) =>
    setPicked((p) => (p.includes(slug) ? p.filter((s) => s !== slug) : [...p, slug]));
  const ready = title.trim().length > 0 && picked.length > 0
    && withinTrialRepos(status, picked) && !create.isPending;

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (ready) create.mutate();
      }}
    >
      <div className="space-y-1.5">
        <Label htmlFor="factory-new-title">{t("factory.new.titleLabel")}</Label>
        <Input
          id="factory-new-title"
          value={title}
          maxLength={TITLE_MAX}
          onChange={(e) => setTitle(e.target.value)}
          placeholder={t("factory.new.titlePlaceholder")}
          autoFocus
        />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="factory-new-description">{t("factory.new.descriptionLabel")}</Label>
        <Textarea
          id="factory-new-description"
          value={description}
          maxLength={DESCRIPTION_MAX}
          rows={6}
          onChange={(e) => setDescription(e.target.value)}
          placeholder={t("factory.new.descriptionPlaceholder")}
        />
      </div>
      <div className="flex items-start gap-2.5">
        <Checkbox
          id="factory-new-complex"
          checked={complex}
          onChange={(e) => setComplex(e.target.checked)}
          className="mt-0.5"
        />
        <div className="space-y-0.5">
          <Label htmlFor="factory-new-complex">{t("factory.new.complexLabel")}</Label>
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("factory.new.complexHint")}</p>
        </div>
      </div>
      {status.can_grant && (
        <fieldset className="space-y-1.5">
          <legend className="text-sm font-medium">{t("factory.taskAutonomy.label")}</legend>
          <AutonomyFields value={autonomy} onChange={setAutonomy} workspaceLevel={workspaceLevelOf(status)} />
          {effectiveLevel(autonomy, workspaceLevelOf(status)) === "L2" && (
            <Callout tone="warning" variant="soft">{t("factory.policy.l2Warning")}</Callout>
          )}
        </fieldset>
      )}
      <fieldset className="space-y-1.5">
        <legend className="text-sm font-medium">{t("factory.new.reposLabel")}</legend>
        {repos.isError ? (
          <Callout tone="danger">{t("factory.new.reposFailed")}</Callout>
        ) : repos.isPending ? (
          <p className="text-xs text-[var(--color-muted-foreground)]">{t("factory.loading")}</p>
        ) : (repos.data ?? []).length === 0 ? (
          <Callout tone="warning">{t("factory.new.noRepos")}</Callout>
        ) : (
          <ul className="max-h-48 space-y-0.5 overflow-y-auto rounded-lg border border-[var(--color-border)] p-1">
            {(repos.data ?? []).map((r) => {
              const on = picked.includes(r.slug);
              const pickable = repoPickable(status, picked, r.slug);
              return (
                <li key={r.slug}>
                  <label
                    className={
                      pickable
                        ? "flex min-h-9 cursor-pointer items-center gap-2 rounded-md px-2 text-sm hover:bg-[var(--color-accent)]"
                        : "flex min-h-9 cursor-not-allowed items-center gap-2 rounded-md px-2 text-sm text-[var(--color-muted-foreground)]"
                    }
                  >
                    <Checkbox
                      checked={on}
                      disabled={!pickable}
                      onChange={() => toggle(r.slug)}
                    />
                    <span className="truncate">{r.full_name || r.slug}</span>
                  </label>
                </li>
              );
            })}
          </ul>
        )}
        {repoCap !== null && (reposOver ? (
          <Callout tone="warning">
            {t("factory.new.repoOver", { used: status.repos_used ?? 0, limit: repoCap })}
          </Callout>
        ) : (
          <p className="text-xs text-[var(--color-muted-foreground)]">
            {t("factory.new.repoCap", { used: status.repos_used ?? 0, limit: repoCap })}
          </p>
        ))}
      </fieldset>
      {taskCap !== null && (
        <p className="text-xs text-[var(--color-muted-foreground)]">
          {t("factory.new.taskCap", { used: status.tasks_used, limit: taskCap })}
        </p>
      )}
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>
          {t("factory.new.cancel")}
        </Button>
        <Button type="submit" disabled={!ready} loading={create.isPending}>
          {t("factory.new.submit")}
        </Button>
      </DialogFooter>
    </form>
  );
}
