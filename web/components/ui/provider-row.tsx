"use client";

import * as React from "react";
import { MoreHorizontalIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { StatusPill, type RunStatus } from "@/components/ui/status";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export type ProviderState = "connected" | "disconnected" | "expired" | "failed";

/** The existing pill states, worded: Connected is the passed state, Not
 *  connected the skipped one, Token expired the stale one (a credential that
 *  no longer describes what is there), Failed the failed one. */
const STATE_PILL: Record<ProviderState, RunStatus> = {
  connected: "success",
  disconnected: "skipped",
  expired: "stale",
  failed: "failed",
};

const MARK_COLOUR: Record<string, string> = {
  github: "bg-[var(--color-provider-github)]",
  gitlab: "bg-[var(--color-provider-gitlab)]",
  bitbucket: "bg-[var(--color-provider-bitbucket)]",
  jira: "bg-[var(--color-provider-jira)]",
};

/** The tile with the provider's initials. A code host or tracker with a
 *  brand colour in the theme wears it; any other (a model provider) is a
 *  neutral tile, because a colour here would read as a state. */
export function ProviderMark({
  provider, initials, className,
}: {
  provider: string;
  /** Two letters; the first two of `provider` when absent. */
  initials?: string;
  className?: string;
}) {
  const brand = MARK_COLOUR[provider.toLowerCase()];
  return (
    <span
      aria-hidden
      className={cn(
        "grid size-10 shrink-0 place-items-center rounded-lg text-sm font-bold uppercase",
        brand
          ? `${brand} text-[var(--color-provider-foreground)]`
          : "bg-[var(--color-muted)] text-[var(--color-muted-foreground)] ring-1 ring-inset ring-[var(--color-border-strong)]",
        className,
      )}
    >
      {(initials ?? provider).slice(0, 2)}
    </span>
  );
}

export type ProviderAction = {
  label: string;
  onClick: () => void;
  variant?: "default" | "outline" | "ghost" | "destructive";
  loading?: boolean;
  disabled?: boolean;
};

/**
 * One connected service in a list: its mark, its name with a state pill, one
 * line of detail (the account, when it was connected, the last test), and
 * one thing to do: a button ("Connect", "Reconnect") or a menu of several.
 * For code hosts, trackers and model providers.
 */
export function ProviderRow({
  mark, name, state, stateLabel, detail, action, menu, className,
}: {
  mark: React.ReactNode;
  name: string;
  state: ProviderState;
  /** Overrides the standard word for the state. */
  stateLabel?: string;
  detail?: React.ReactNode;
  action?: ProviderAction;
  menu?: { label: string; onSelect: () => void; danger?: boolean }[];
  className?: string;
}) {
  const t = useT();
  return (
    <div
      className={cn(
        "flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] p-3",
        className,
      )}
    >
      {mark}
      <div className="min-w-0 flex-1 basis-48">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-sm font-medium">{name}</span>
          <StatusPill
            status={STATE_PILL[state]}
            icon
            label={stateLabel ?? t(`ui.forms.provider.state.${state}`)}
          />
        </div>
        {detail && <p className="mt-0.5 break-words text-xs text-[var(--color-muted-foreground)]">{detail}</p>}
      </div>
      {action && (
        <Button
          type="button"
          variant={action.variant ?? "outline"}
          size="sm"
          loading={action.loading}
          disabled={action.disabled}
          onClick={action.onClick}
        >
          {action.label}
        </Button>
      )}
      {!action && menu && menu.length > 0 && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={t("ui.forms.provider.actionsFor", { name })}
            >
              <MoreHorizontalIcon />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            {menu.map((m, i) => (
              <DropdownMenuItem
                key={`${i}-${m.label}`}
                onSelect={m.onSelect}
                className={m.danger ? "text-[var(--color-destructive)]" : undefined}
              >
                {m.label}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  );
}
