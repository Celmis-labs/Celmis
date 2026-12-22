"use client";

// Page-local: composes FormDialog for "Invite people"; no shared invite flow exists.

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CopyIcon } from "lucide-react";
import { toast } from "sonner";

import { invitesApi, usersApi, workspacesApi } from "@/lib/api";
import { copyText } from "@/lib/copy";
import { useT } from "@/lib/i18n";
import { roleOptions } from "@/lib/roles";
import { useToken } from "@/lib/use-token";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field } from "@/components/ui/field";
import { FormDialog } from "@/components/ui/form-dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { rejectedEmail } from "./members-model";

type Mode = "email" | "link" | "existing";

/** The one-time view of an invitation link: it exists only in the response that made it. */
export function InviteLinkDialog({
  open, onOpenChange, link,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  link: string;
}) {
  const t = useT();
  return (
    <FormDialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("admin.workspaces.linkReadyTitle")}
      description={t("admin.workspaces.linkReadyHint")}
      submitLabel={t("ui.forms.dialog.close")}
      onSubmit={() => onOpenChange(false)}
      oneTimeSecret
    >
      <InviteLinkBody link={link} />
    </FormDialog>
  );
}

function InviteLinkBody({ link }: { link: string }) {
  const t = useT();
  return (
    <div className="flex items-start gap-2">
      <p className="min-w-0 flex-1 break-all rounded-md border border-[var(--color-border)] bg-[var(--color-muted)] px-3 py-2 font-mono text-xs">
        {link}
      </p>
      <Button
        type="button" variant="outline" size="icon"
        aria-label={t("invite.copyLink")} title={t("invite.copyLink")}
        onClick={() => {
          void copyText(link).then((ok) => {
            // Never claim success blind: on a non-secure origin both paths
            // can refuse, and the link above stays selectable.
            if (ok) toast.success(t("invite.linkCopied"));
            else toast.error(t("common.copyFailed"));
          });
        }}
      >
        <CopyIcon aria-hidden />
      </Button>
    </div>
  );
}

/**
 * "Invite people": by email with a role, by a link, or by choosing somebody
 * who already has an account. Every call is the one the page made before:
 * `invitesApi.create` (an emailed invitation lives 14 days and is used once; a
 * link lives 5 minutes or never and is used up to 25 times) and
 * `workspacesApi.upsertMember`. A link exists only at the moment it is made, so
 * the dialog shows it once and asks to be told it was copied.
 */
export function InviteDialog({
  open, onOpenChange, wsId, wsSlug, grantable, personal = false,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  wsId: string;
  wsSlug: string;
  grantable: string[];
  /** The inviter's own personal workspace: the seat question is refused there. */
  personal?: boolean;
}) {
  const t = useT();
  const token = useToken();
  const qc = useQueryClient();
  const firstRole = grantable.includes("member") ? "member" : (grantable[0] ?? "member");
  const [mode, setMode] = useState<Mode>("email");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState(firstRole);
  const [pickUser, setPickUser] = useState("");
  // Links only. Five minutes is the default because the common case is
  // reading a link out loud on a call.
  const [expiry, setExpiry] = useState<"5m" | "never">("5m");
  const [link, setLink] = useState<string | null>(null);
  // The address the API refused, said under the field (not pydantic's text).
  const [emailError, setEmailError] = useState<string | null>(null);

  const reset = () => {
    setMode("email"); setEmail(""); setRole(firstRole); setPickUser("");
    setExpiry("5m"); setLink(null); setEmailError(null);
  };
  const change = (next: boolean) => {
    if (!next) reset();
    onOpenChange(next);
  };

  // Room for a person who has no account yet? The link is issued either way;
  // what it can do depends on this (src/users/seats.py). Asked only in a team
  // workspace: in a personal one the server answers 403 (src/api/routers/seats.py).
  const seat = useQuery({
    queryKey: ["invite-seats", wsId],
    queryFn: () => invitesApi.freeSeat(token!, wsSlug),
    enabled: !!token && open && !personal,
    retry: false,
  });
  const noFreeSeat = seat.data?.has_free_seat === false;

  const members = useQuery({
    queryKey: ["workspaces", wsId, "members"],
    queryFn: () => workspacesApi.members(token!, wsId),
    enabled: !!token && open && mode === "existing",
  });
  const directory = useQuery({
    queryKey: ["users", "directory"],
    queryFn: () => usersApi.directory(token!),
    enabled: !!token && open && mode === "existing",
  });
  const memberIds = new Set((members.data ?? []).map((m) => m.user_id));
  const candidates = (directory.data ?? []).filter((u) => !memberIds.has(u.id));

  const invite = useMutation({
    mutationFn: (kind: "email" | "link") =>
      invitesApi.create(token!, {
        email: kind === "email" ? email.trim() : null,
        role,
        // The expiry choice governs links only. An emailed invite that dies in
        // five minutes expires before it is read, and one that never dies is a
        // standing credential in a mailbox.
        ...(kind === "link"
          ? expiry === "never" ? { never_expires: true } : { ttl_minutes: 5 }
          : { ttl_days: 14 }),
        max_uses: kind === "link" ? 25 : 1,
      }, wsSlug),
    onSuccess: (r, kind) => {
      qc.invalidateQueries({ queryKey: ["invites", wsId] });
      if (r.added_directly) {
        toast.success(t("invite.addedDirectly", { email: r.email ?? "" }));
        qc.invalidateQueries({ queryKey: ["workspaces", wsId, "members"] });
        change(false);
        return;
      }
      if (r.invite_url) {
        const url = `${window.location.origin}${r.invite_url}`;
        // Best effort: the link is on screen and selectable either way.
        void copyText(url).then((ok) => {
          toast.success(t(ok ? "invite.linkCopied" : "invite.linkReady"));
        });
        // SMTP configured: the API mailed the same link.
        if (r.emailed) toast.success(t("invite.emailSent", { email: r.email ?? "" }));
        // No mail server: the link is the only delivery, so an emailed
        // invitation that was not mailed shows it once, like a link does.
        if (kind === "link" || !r.emailed) {
          setLink(url);
          return;
        }
      }
      change(false);
    },
    onError: (e, kind) => {
      if (kind === "email" && rejectedEmail(e)) setEmailError(t("invite.emailRejected"));
      else toast.error((e as Error).message);
    },
  });

  const addExisting = useMutation({
    mutationFn: () => workspacesApi.upsertMember(token!, wsId, pickUser, role),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["workspaces", wsId, "members"] });
      toast.success(t("admin.workspaces.memberAdded"));
      change(false);
    },
    onError: (e) => toast.error(t("admin.workspaces.error", { message: (e as Error).message })),
  });

  const pending = invite.isPending || addExisting.isPending;

  // The link replaces the form inside the same dialog. A second dialog would
  // mount while the form's submit button has focus, take that button for its
  // opener and, once the button is gone, drop focus to the page on close.
  if (link) {
    return (
      <FormDialog
        open={open}
        onOpenChange={change}
        title={t("admin.workspaces.linkReadyTitle")}
        description={t("admin.workspaces.linkReadyHint")}
        submitLabel={t("ui.forms.dialog.close")}
        onSubmit={() => change(false)}
        oneTimeSecret
      >
        <InviteLinkBody link={link} />
      </FormDialog>
    );
  }

  const submitLabel = mode === "email" ? t("admin.workspaces.sendInvite")
    : mode === "link" ? t("invite.byLink") : t("admin.workspaces.addButtonLong");
  const disabled = mode === "email" ? !email.trim() : mode === "existing" ? !pickUser : false;

  return (
    <FormDialog
      open={open}
      onOpenChange={change}
      title={t("admin.workspaces.inviteTitle")}
      description={t("admin.workspaces.inviteDescription")}
      size="sm"
      submitLabel={submitLabel}
      submitting={pending}
      submitDisabled={disabled}
      onSubmit={() => {
        if (mode === "existing") addExisting.mutate();
        else invite.mutate(mode);
      }}
    >
      <SegmentedControl
        label={t("admin.workspaces.inviteHow")}
        value={mode}
        onValueChange={setMode}
        segments={[
          { value: "email", label: t("admin.workspaces.inviteByEmail") },
          { value: "link", label: t("invite.byLink") },
          { value: "existing", label: t("admin.workspaces.inviteExisting") },
        ]}
      />
      {mode === "email" && (
        <Field label={t("admin.workspaces.emailLabel")} error={emailError ?? undefined}>
          <Input
            type="email" autoComplete="off" autoFocus value={email}
            placeholder={t("invite.emailPlaceholder")}
            onChange={(e) => { setEmail(e.target.value); setEmailError(null); }}
          />
        </Field>
      )}
      {mode === "existing" && (
        <Field label={t("admin.workspaces.personLabel")}>
          {(p) => (
            <Select
              id={p.id}
              className="w-full"
              value={pickUser}
              onChange={setPickUser}
              options={candidates.map((u) => ({
                value: u.id,
                label: u.name ? `${u.name} — ${u.email}` : u.email,
              }))}
              placeholder={t("admin.workspaces.selectUser")}
            />
          )}
        </Field>
      )}
      <Field label={t("admin.workspaces.roleLabel")}>
        {(p) => (
          <Select id={p.id} className="w-full" value={role} onChange={setRole} options={roleOptions(t, grantable)} />
        )}
      </Field>
      {mode === "link" && (
        <Field label={t("invite.expiryLabel")}>
          {(p) => (
            <Select
              id={p.id}
              className="w-full"
              value={expiry}
              onChange={(v) => setExpiry(v as "5m" | "never")}
              options={[
                { value: "5m", label: t("invite.expiry5m") },
                { value: "never", label: t("invite.expiryNever") },
              ]}
            />
          )}
        </Field>
      )}
      {noFreeSeat && mode !== "existing" && <Callout tone="warning">{t("invite.noFreeSeat")}</Callout>}
    </FormDialog>
  );
}
