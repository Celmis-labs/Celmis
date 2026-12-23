"use client";

/**
 * /factory/runners — the person's own runners in this workspace, each with
 * Revoke. The list is enterprise (web/ee/factory/my-runners.tsx).
 */

import { FactoryGate, LicenceBanner, Shell } from "@/app/(app)/factory/_components/states";
import { MyRunners } from "@/ee/factory/my-runners";

export default function FactoryRunnersPage() {
  return (
    <FactoryGate>
      {(status) => (
        <Shell>
          <LicenceBanner status={status} />
          {status.licensed && <MyRunners />}
        </Shell>
      )}
    </FactoryGate>
  );
}
