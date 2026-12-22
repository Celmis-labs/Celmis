"use client";

// Celmis Enterprise Edition. Licensed under LICENSE_EE, not the AGPL —
// see LICENSING.md and ee/README.md in the repository root.

/**
 * `runner login` through the browser (src/ee/factory/device_flow.py): the
 * signed-in person confirms the code their terminal shows, in the active
 * workspace. The terminal then gets the runner's token by itself; nothing
 * secret is shown here.
 */

import { useState } from "react";
import Link from "next/link";
import { useMutation } from "@tanstack/react-query";

import { Button, buttonVariants } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { factoryWriteApi } from "@/ee/factory/factory-api";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

export function DeviceConfirm({ initialCode }: { initialCode: string }) {
  const t = useT();
  const token = useToken();
  const [code, setCode] = useState(initialCode);
  const confirm = useMutation({
    mutationFn: () => factoryWriteApi.confirmDevice(token!, code.trim()),
  });

  if (confirm.isSuccess) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>{t("factory.runner.device.doneTitle")}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          <p>
            {t("factory.runner.device.doneBody", {
              name: confirm.data.name || "—",
              repos: confirm.data.repo_slugs.join(", "),
            })}
          </p>
          <Link href="/factory/runners" className={buttonVariants({ variant: "outline", size: "sm" })}>
            {t("factory.runner.list.title")}
          </Link>
        </CardContent>
      </Card>
    );
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("factory.runner.device.title")}</CardTitle>
      </CardHeader>
      <CardContent>
        <form
          className="space-y-3 text-sm"
          onSubmit={(e) => {
            e.preventDefault();
            if (code.trim()) confirm.mutate();
          }}
        >
          <p>{t("factory.runner.device.body")}</p>
          <Callout tone="warning">{t("factory.runner.device.warning")}</Callout>
          <div className="space-y-1">
            <Label htmlFor="device-code">{t("factory.runner.device.code")}</Label>
            <Input
              id="device-code"
              value={code}
              onChange={(e) => setCode(e.target.value)}
              autoComplete="off"
              spellCheck={false}
              className="max-w-xs font-mono uppercase"
            />
          </div>
          {confirm.isError && (
            <Callout tone="danger">{confirm.error.message || t("factory.runner.device.failed")}</Callout>
          )}
          <Button type="submit" size="sm" disabled={!code.trim() || confirm.isPending}>
            {t("factory.runner.device.confirm")}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
