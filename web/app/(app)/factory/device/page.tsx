"use client";

/**
 * /factory/device?code=… — where `runner login` sends the browser: the
 * signed-in person confirms the code their terminal shows. The confirmation
 * is enterprise (web/ee/factory/device-confirm.tsx); the API checks factory
 * access again.
 */

import { use } from "react";

import { FactoryGate, LicenceBanner, Shell } from "@/app/(app)/factory/_components/states";
import { DeviceConfirm } from "@/ee/factory/device-confirm";

export default function FactoryDevicePage({
  searchParams,
}: {
  searchParams: Promise<{ code?: string | string[] }>;
}) {
  const { code } = use(searchParams);
  const initial = (Array.isArray(code) ? code[0] : code) ?? "";
  return (
    <FactoryGate>
      {(status) => (
        <Shell>
          <LicenceBanner status={status} />
          {status.licensed && <DeviceConfirm initialCode={initial} />}
        </Shell>
      )}
    </FactoryGate>
  );
}
