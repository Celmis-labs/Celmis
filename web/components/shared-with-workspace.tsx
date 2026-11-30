"use client";

/**
 * The repositories other workspaces share with the active one, as the person
 * looking reads them now (`GET /api/sharing/received`). Every member of the
 * workspace reads a share through their own read-only MCP connection; nobody has
 * to name it on a token. Nothing is shown while there is nothing shared, or when
 * the server is older than the route: an empty card says nothing useful.
 */

import { useQuery } from "@tanstack/react-query";
import { Share2Icon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { sharingApi } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { useToken } from "@/lib/use-token";

export function SharedWithWorkspace() {
  const t = useT();
  const token = useToken();
  const received = useQuery({
    queryKey: ["sharing", "received"],
    queryFn: () => sharingApi.received(token!),
    enabled: !!token,
    retry: false,
  });
  const rows = received.data ?? [];
  if (rows.length === 0) return null;

  return (
    <Card data-testid="shared-with-workspace">
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <Share2Icon aria-hidden className="h-4 w-4" />
          {t("repositories.sharedWithUs.title")}
        </CardTitle>
        <CardDescription>{t("repositories.sharedWithUs.desc")}</CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="divide-y divide-[var(--color-border)]">
          {rows.map((row) => (
            <li key={row.share_id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
              <span className="font-medium">{row.full_name || row.slug}</span>
              <span className="text-xs text-[var(--color-muted-foreground)]">
                {t("repositories.sharedWithUs.from", { name: row.owner_name || "—" })}
              </span>
              <span className="ml-auto flex flex-wrap items-center gap-1.5">
                <Badge variant={row.allow_ask ? "success" : "outline"}>
                  {row.allow_ask ? t("repositories.sharedWithUs.askOn") : t("repositories.sharedWithUs.askOff")}
                </Badge>
                {row.deny_count > 0 && (
                  <Badge variant="outline">
                    {t("repositories.sharedWithUs.hidden", { count: row.deny_count })}
                  </Badge>
                )}
                <Badge variant="outline">
                  {t("repositories.sharedWithUs.until", { date: formatDate(row.expires_at) })}
                </Badge>
              </span>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}
