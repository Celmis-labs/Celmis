"use client";

// Page-local: composes FormDialog for "New team".

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { teamsApi } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";
import { Field } from "@/components/ui/field";
import { FormDialog } from "@/components/ui/form-dialog";
import { Input } from "@/components/ui/input";

/** A team is a name and, if wanted, a sentence about it. */
export function NewTeamDialog({
  open, onOpenChange, onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated?: (teamId: string) => void;
}) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");

  const change = (next: boolean) => {
    if (!next) { setName(""); setDesc(""); }
    onOpenChange(next);
  };
  const create = useMutation({
    mutationFn: () => teamsApi.create(token!, name.trim(), desc.trim()),
    onSuccess: (team) => {
      qc.invalidateQueries({ queryKey: ["teams"] });
      toast.success(t("admin.teams.teamCreated"));
      change(false);
      onCreated?.(team.id);
    },
    onError: (e) => toast.error(t("admin.teams.createFailed", { message: (e as Error).message })),
  });

  return (
    <FormDialog
      open={open}
      onOpenChange={change}
      title={t("admin.teams.newTeam")}
      description={t("admin.teams.newTeamDescription")}
      submitLabel={t("admin.teams.createTeam")}
      submitting={create.isPending}
      submitDisabled={!name.trim()}
      onSubmit={() => create.mutate()}
    >
      <Field label={t("admin.teams.nameLabel")}>
        <Input value={name} autoFocus onChange={(e) => setName(e.target.value)}
               placeholder={t("admin.teams.namePlaceholder")} />
      </Field>
      <Field label={t("admin.teams.descriptionLabel")} optional>
        <Input value={desc} onChange={(e) => setDesc(e.target.value)}
               placeholder={t("admin.teams.descriptionPlaceholder")} />
      </Field>
    </FormDialog>
  );
}
