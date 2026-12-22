import { UploadIcon } from "lucide-react";

import { cn } from "@/lib/utils";
import { hostLabel, type Translate } from "./repo-model";

const MARKS: Record<string, { cls: string; label: string }> = {
  github: { cls: "bg-[var(--color-provider-github)] text-[var(--color-provider-foreground)]", label: "GH" },
  // White on the GitLab orange is 3.6:1; the provider palette's own dark ink
  // (#18181b in both themes) is 4.9:1, enough for the 2xs label (WCAG 1.4.3).
  gitlab: { cls: "bg-[var(--color-provider-gitlab)] text-[var(--color-provider-github)]", label: "GL" },
  bitbucket: { cls: "bg-[var(--color-provider-bitbucket)] text-[var(--color-provider-foreground)]", label: "BB" },
};

/** The host as a two-letter mark. The word is in the title and for screen
 *  readers, so the mark is never the only way to tell hosts apart. */
export function ProviderMark({
  provider, t, className,
}: { provider: string; t: Translate; className?: string }) {
  const name = hostLabel(provider, t);
  const m = MARKS[provider];
  return (
    <span
      title={name}
      className={cn(
        "inline-flex size-6 shrink-0 items-center justify-center rounded-md text-2xs font-bold ring-1 ring-inset ring-[var(--color-border-strong)]",
        m ? m.cls : "bg-[var(--color-muted)] text-[var(--color-muted-foreground)]",
        className,
      )}
    >
      {m ? <span aria-hidden>{m.label}</span> : <UploadIcon aria-hidden className="size-3" />}
      <span className="sr-only">{name}</span>
    </span>
  );
}
