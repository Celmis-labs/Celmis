"use client";

/**
 * /admin/workspaces — Members and teams: the people of the current workspace.
 *
 * The page is about the workspace in the switcher. Its tabs are Members (here),
 * Teams (/admin/teams) and Invitations (here, `?tab=invitations`). Every control
 * is drawn only for someone the API would let use it (`grantableRoles` /
 * `canChangeMember` in lib/roles.ts, the copy of `can_change` in
 * src/users/roles.py): a workspace owner or admin manages members and viewers,
 * the owner also admins and editors; owner is the superadmin's to hand out. A
 * shared workspace is created from the switcher, by the superadmin only.
 */

import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { PlusIcon } from "lucide-react";

import { useT } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import { InvitationsTab } from "./_components/invitations-tab";
import { InviteDialog } from "./_components/invite-dialog";
import { MembersFrame } from "./_components/members-frame";
import { MembersTab } from "./_components/members-tab";
import { useActiveWorkspace } from "./_components/use-active-workspace";
import { WorkspaceSection } from "./_components/workspace-section";

export default function WorkspacesPage() {
  // useSearchParams needs a Suspense boundary on a statically rendered page.
  return (
    <Suspense fallback={null}>
      <WorkspacesView />
    </Suspense>
  );
}

function WorkspacesView() {
  const t = useT();
  const active = useActiveWorkspace();
  const tab = useSearchParams()?.get("tab") === "invitations" ? "invitations" : "members";
  const [inviting, setInviting] = useState(false);
  const { ws, canManage, grantable } = active;

  return (
    <MembersFrame
      active={tab}
      primary={canManage ? (
        <Button onClick={() => setInviting(true)}>
          <PlusIcon aria-hidden />{t("admin.workspaces.invitePeople")}
        </Button>
      ) : undefined}
    >
      {tab === "members" ? (
        <>
          <MembersTab active={active} />
          <WorkspaceSection active={active} />
        </>
      ) : (
        <InvitationsTab active={active} />
      )}
      {ws && canManage && (
        <InviteDialog
          open={inviting}
          onOpenChange={setInviting}
          wsId={ws.id}
          wsSlug={ws.slug}
          grantable={grantable}
          personal={active.personal}
        />
      )}
    </MembersFrame>
  );
}
