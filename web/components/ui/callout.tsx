"use client";

import { CircleCheckIcon, InfoIcon, OctagonAlertIcon, TriangleAlertIcon, type LucideIcon } from "lucide-react";

import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export type CalloutTone = "info" | "warning" | "danger" | "success";

/** Tone → the semantic tokens (text on its own tint, ≥4.5:1 in both themes).
 *  These were raw blue/amber/red/emerald classes: the one "standard" banner
 *  that bypassed the colour system. */
const TONES: Record<CalloutTone, string> = {
  info: "border-[var(--color-info)]/30 bg-[var(--color-info-soft)] text-[var(--color-info)]",
  warning: "border-[var(--color-warning)]/35 bg-[var(--color-warning-soft)] text-[var(--color-warning)]",
  danger: "border-[var(--color-destructive)]/35 bg-[var(--color-destructive-soft)] text-[var(--color-destructive)]",
  success: "border-[var(--color-success)]/30 bg-[var(--color-success-soft)] text-[var(--color-success)]",
};

/** The soft look: the tone is the ground and the icon, the words are ordinary
 *  text. */
const SOFT: Record<CalloutTone, { ground: string; icon: string; Icon: LucideIcon }> = {
  info: {
    ground: "border-[var(--color-info)]/30 bg-[var(--color-info-soft)]",
    icon: "text-[var(--color-info)]",
    Icon: InfoIcon,
  },
  warning: {
    ground: "border-[var(--color-warning)]/35 bg-[var(--color-warning-soft)]",
    icon: "text-[var(--color-warning)]",
    Icon: TriangleAlertIcon,
  },
  danger: {
    ground: "border-[var(--color-destructive)]/35 bg-[var(--color-destructive-soft)]",
    icon: "text-[var(--color-destructive)]",
    Icon: OctagonAlertIcon,
  },
  success: {
    ground: "border-[var(--color-success)]/30 bg-[var(--color-success-soft)]",
    icon: "text-[var(--color-success)]",
    Icon: CircleCheckIcon,
  },
};

/**
 * Standardized inline banner: a short message tied to the content next to it.
 *
 * Tones: info (explanations, the default), warning (something will not work),
 * danger (something is blocked or failed), success (a completed one-time
 * action; rare). Amber is for warnings only.
 *
 * `variant="classic"` (the default) is the original: the words are drawn in
 * the tone. `variant="soft"` is the new look: the soft ground and an icon of
 * the tone, the words in the ordinary text colour, an optional `action` (a
 * link or one ghost button) at the end. The icon's shape and a hidden prefix
 * ("Warning:") carry the tone, so it is not colour alone.
 */
export function Callout({
  tone = "info",
  className,
  children,
  variant = "classic",
  action,
  role,
}: {
  tone?: CalloutTone;
  className?: string;
  children: React.ReactNode;
  variant?: "classic" | "soft";
  /** `soft` only: a link or one ghost Button, at the end of the message. */
  action?: React.ReactNode;
  /** Defaults to "alert" for the danger tone of the soft look, none otherwise. */
  role?: React.AriaRole;
}) {
  const t = useT();

  if (variant === "classic") {
    return (
      <div role={role} className={cn("rounded-lg border px-3 py-2 text-xs leading-relaxed", TONES[tone], className)}>
        {children}
      </div>
    );
  }

  const { ground, icon, Icon } = SOFT[tone];
  return (
    <div
      role={role ?? (tone === "danger" ? "alert" : undefined)}
      data-tone={tone}
      className={cn(
        "flex items-start gap-3 rounded-md border px-3 py-3 text-sm leading-relaxed text-[var(--color-foreground)]",
        ground,
        className,
      )}
    >
      <Icon aria-hidden className={cn("mt-0.5 size-4 shrink-0", icon)} />
      <div className="min-w-0 flex-1">
        <span className="sr-only">{t(`ui.frame.callout.${tone}`)} </span>
        {children}
      </div>
      {action && <div className="flex shrink-0 items-center">{action}</div>}
    </div>
  );
}
