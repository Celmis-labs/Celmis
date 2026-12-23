"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * The engine of the workspace's server runs (`/api/factory/engine`): one of
 * the two the server image ships, on the workspace's API key, or OpenCode on
 * a local model. Engine names come from the server.
 * The model itself is the workspace's agent model on the LLM settings page.
 *
 * Drawn only for the people who give access (`can_grant`); the server decides
 * again (403 for anybody else). The next run takes the choice.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { Callout } from "@/components/ui/callout";
import { Select } from "@/components/ui/select";
import { factoryWriteApi, type FactoryEngine } from "@/ee/factory/factory-api";
import type { FactoryStatusDoc } from "@/lib/factory";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

const KEY = ["factory-engine"];
const value = (c: FactoryEngine) => `${c.engine}:${c.model_source}`;

export function EngineChoice({ status }: { status: FactoryStatusDoc }) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const shown = !!status.can_grant && !!status.licensed;
  const doc = useQuery({
    queryKey: KEY,
    queryFn: () => factoryWriteApi.engine(token!),
    enabled: !!token && shown,
  });
  const save = useMutation({
    mutationFn: (c: FactoryEngine) => factoryWriteApi.setEngine(token!, c),
    onSuccess: () => {
      toast.success(t("factory.engine.saved"));
      qc.invalidateQueries({ queryKey: KEY });
    },
    onError: (e: Error) => toast.error(e.message || t("factory.engine.failed")),
  });

  if (!shown || !doc.data) return null;
  const current = doc.data;
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span id="factory-engine-label" className="text-muted-foreground">
          {t("factory.engine.label")}
        </span>
        <Select
          aria-labelledby="factory-engine-label"
          value={value(current)}
          disabled={save.isPending}
          onChange={(v) => {
            const c = current.choices.find((x) => value(x) === v);
            if (c) save.mutate(c);
          }}
          options={current.choices.map((c) => ({
            value: value(c),
            label: t(c.model_source === "local_model" ? "factory.engine.onLocal" : "factory.engine.onKey",
              { engine: c.title }),
          }))}
        />
      </div>
      <p className="text-xs text-muted-foreground">{t("factory.engine.hint")}</p>
      {current.model_source === "local_model" && (
        <Callout tone="info">{t("factory.localModel.body")}</Callout>
      )}
    </div>
  );
}
