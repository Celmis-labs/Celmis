"use client";

// Page-local: no shared component for this yet (the review of one access
// request: who asked, what for, then approve with workspaces and roles, or
// decline with a reason).

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { CheckIcon, PlusIcon, Trash2Icon } from "lucide-react";

import {
  accessRequestsApi, WORKSPACES_CHANGED_EVENT,
  type AdminAccessRequest, type AdminWorkspace,
} from "@/lib/api";
import { useToken } from "@/lib/use-token";
import { useI18n } from "@/lib/i18n";
import { roleLabel, roleOptions } from "@/lib/roles";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { KeyValueList } from "@/components/ui/key-value";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { formatWhen } from "../../_instance/format";

export function methodLabel(t: (k: string) => string, m: string): string {
  return ["password", "google", "oidc"].includes(m) ? t(`admin.accessRequests.method.${m}`) : m;
}

export function ReviewDialog({
  req, workspaces, onClose,
}: {
  req: AdminAccessRequest;
  /** The team workspaces a person can be added to (never a personal one). */
  workspaces: AdminWorkspace[];
  onClose: () => void;
}) {
  const { t, locale } = useI18n();
  const token = useToken();
  const qc = useQueryClient();
  const [grants, setGrants] = useState<{ workspace_id: string; role: string }[]>([
    { workspace_id: "", role: "member" },
  ]);
  const [declining, setDeclining] = useState(false);
  const [reason, setReason] = useState("");

  const done = () => {
    void qc.invalidateQueries({ queryKey: ["admin-access-requests"], exact: false });
    void qc.invalidateQueries({ queryKey: ["admin-users"], exact: false });
    onClose();
  };
  const onError = (e: unknown) =>
    toast.error(t("admin.accessRequests.error", { message: (e as Error).message }));

  const approve = useMutation({
    mutationFn: () => accessRequestsApi.approve(token!, req.id, grants),
    onSuccess: () => {
      toast.success(t("admin.accessRequests.approved"));
      // Whoever sits in this browser's switcher may have just been given a
      // workspace: let it read the list again.
      window.dispatchEvent(new Event(WORKSPACES_CHANGED_EVENT));
      done();
    },
    onError,
  });
  const reject = useMutation({
    mutationFn: () => accessRequestsApi.reject(token!, req.id, reason.trim()),
    onSuccess: () => { toast.success(t("admin.accessRequests.rejected")); done(); },
    onError,
  });

  const chosen = grants.map((g) => g.workspace_id);
  const complete = grants.length > 0 && chosen.every(Boolean)
    && new Set(chosen).size === chosen.length;
  const busy = approve.isPending || reject.isPending;
  const roles = roleOptions(t);
  const pending = req.status === "pending";

  const facts = [
    { key: t("admin.accessRequests.colPerson"), value: req.name ? `${req.name} · ${req.email}` : req.email },
    ...(req.sign_in_methods.length
      ? [{ key: t("admin.users.colSignIn"), value: req.sign_in_methods.map((m) => methodLabel(t, m)).join(", ") }]
      : []),
    { key: t("admin.accessRequests.colAsked"), value: formatWhen(req.created_at, locale) },
    ...(req.decided_at
      ? [{
          key: t("accessRequest.status." + req.status),
          value: t("admin.accessRequests.decidedBy", { who: req.decided_by ?? "—", when: formatWhen(req.decided_at, locale) }),
        }]
      : []),
  ];

  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose(); }}>
      <DialogContent size="md" className="flex max-h-[90dvh] flex-col overflow-y-auto">
        <DialogHeader className="text-left">
          <DialogTitle>{req.name || req.email}</DialogTitle>
          <DialogDescription>{t("admin.accessRequests.reviewHint")}</DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <KeyValueList items={facts} />
          <div className="space-y-1">
            <p className="text-sm font-medium">{t("admin.accessRequests.colReason")}</p>
            {req.comment ? (
              <p className="whitespace-pre-wrap break-words rounded-lg bg-[var(--color-muted)] px-3 py-2 text-sm">
                {req.comment}
              </p>
            ) : (
              <p className="text-sm text-[var(--color-muted-foreground)]">{t("admin.accessRequests.noComment")}</p>
            )}
          </div>

          {req.status === "approved" && (
            <ul className="space-y-1">
              {req.grants.map((g) => (
                <li key={g.workspace_id} className="flex flex-wrap items-center gap-2 text-sm">
                  <span className="font-medium">{g.workspace_name}</span>
                  <span className="rounded-sm bg-[var(--color-muted)] px-1.5 py-0.5 text-xs">{roleLabel(t, g.role)}</span>
                </li>
              ))}
            </ul>
          )}
          {req.status === "rejected" && req.decision_note && (
            <Callout variant="soft" tone="info">
              <span className="font-medium">{t("accessRequest.reason")}</span>{" "}
              <span className="whitespace-pre-wrap break-words">{req.decision_note}</span>
            </Callout>
          )}

          {pending && !req.user_active && (
            <Callout variant="soft" tone="warning">{t("admin.accessRequests.inactiveNote")}</Callout>
          )}

          {pending && !declining && (
            <section className="space-y-2" aria-labelledby={`grant-${req.id}`}>
              <h3 id={`grant-${req.id}`} className="text-sm font-semibold">{t("admin.accessRequests.grantHeading")}</h3>
              {grants.map((g, i) => (
                <div key={i} className="grid grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-2">
                  <Select
                    className="w-full min-w-0"
                    value={g.workspace_id}
                    onChange={(v) => setGrants((gs) => gs.map((x, j) => (j === i ? { ...x, workspace_id: v } : x)))}
                    options={workspaces
                      .filter((w) => w.id === g.workspace_id || !chosen.includes(w.id))
                      .map((w) => ({ value: w.id, label: `${w.name} (${w.slug})` }))}
                    placeholder={t("admin.users.pickWorkspace")}
                  />
                  <Select
                    className="w-auto"
                    value={g.role}
                    onChange={(v) => setGrants((gs) => gs.map((x, j) => (j === i ? { ...x, role: v } : x)))}
                    options={roles}
                  />
                  <Button
                    variant="ghost" size="icon"
                    aria-label={t("admin.accessRequests.removeGrant")}
                    disabled={grants.length === 1}
                    onClick={() => setGrants((gs) => gs.filter((_, j) => j !== i))}
                  >
                    <Trash2Icon aria-hidden />
                  </Button>
                </div>
              ))}
              <Button
                variant="outline"
                disabled={grants.length >= workspaces.length}
                onClick={() => setGrants((gs) => [...gs, { workspace_id: "", role: "member" }])}
              >
                <PlusIcon aria-hidden /> {t("admin.accessRequests.addGrant")}
              </Button>
            </section>
          )}

          {pending && declining && (
            <Field label={t("admin.accessRequests.rejectHeading")} hint={t("admin.accessRequests.reasonHint")}>
              <Textarea
                value={reason}
                maxLength={1000}
                autoFocus
                onChange={(e) => setReason(e.target.value)}
                placeholder={t("admin.accessRequests.reasonPlaceholder")}
              />
            </Field>
          )}
        </div>

        <DialogFooter className="gap-2">
          {!pending ? (
            <Button variant="outline" onClick={onClose}>{t("admin.oauthClients.close")}</Button>
          ) : declining ? (
            <>
              <Button variant="ghost" disabled={busy} onClick={() => setDeclining(false)}>{t("ui.forms.dialog.back")}</Button>
              <Button variant="outline" loading={reject.isPending} disabled={!reason.trim() || busy}
                      onClick={() => reject.mutate()}>
                {t("admin.accessRequests.reject")}
              </Button>
            </>
          ) : (
            <>
              <Button variant="ghost" disabled={busy} onClick={onClose}>{t("common.cancel")}</Button>
              <Button variant="outline" disabled={busy} onClick={() => setDeclining(true)}>
                {t("admin.accessRequests.reject")}…
              </Button>
              <Button loading={approve.isPending} disabled={!complete || busy || !req.user_active}
                      onClick={() => approve.mutate()}>
                <CheckIcon aria-hidden /> {t("admin.accessRequests.approve")}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
