"use client";

/**
 * The frame every public page sits in: sign in and register, reset password,
 * an invitation, the consent screen, and "ask to join a workspace".
 *
 * From `lg` it is two parts: the brand panel on the left (what Celmis does,
 * drawn as a small graph and a finding appearing in a diff, in the theme's own
 * tokens) and the form on the right. Below `lg` the panel folds into a compact
 * header above the card, so a phone gets the mark and the form and nothing
 * else. Language, theme and a short trust line sit in the footer on every
 * page, so no public page is a bare card on an empty ground.
 *
 * The illustration moves only when the person has not asked for less motion
 * (`prefers-reduced-motion: no-preference`); otherwise it is a still picture.
 *
 * `cover` is for a page that lives inside the product's route group but must
 * not show the product's navigation (a person with no workspace yet): the
 * frame then covers the viewport and the shell behind it is made inert, so
 * neither the eye nor the Tab key can reach eleven sections it cannot use.
 */

import * as React from "react";
import { EyeIcon, EyeOffIcon, GitPullRequestIcon, MessageSquareIcon, NetworkIcon, WorkflowIcon } from "lucide-react";

import { BrandMark, BrandWord } from "@/components/brand-mark";
import { LanguageSwitcher } from "@/components/language-switcher";
import { ThemeToggle } from "@/components/theme-toggle";
import { Input } from "@/components/ui/input";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

// ─── motion preference ───────────────────────────────────────────────────

const MOTION_QUERY = "(prefers-reduced-motion: no-preference)";

function subscribeMotion(onChange: () => void): () => void {
  const mq = window.matchMedia(MOTION_QUERY);
  mq.addEventListener("change", onChange);
  return () => mq.removeEventListener("change", onChange);
}

/** True only when the person has not asked for less motion. The server and
 *  the first client render say false: the picture starts still and begins to
 *  move once the preference is known. */
function useMayAnimate(): boolean {
  return React.useSyncExternalStore(
    subscribeMotion,
    () => window.matchMedia(MOTION_QUERY).matches,
    () => false,
  );
}

// ─── the illustration ────────────────────────────────────────────────────

/** Graph nodes: x, y, radius, and whether it carries the accent. */
const NODES: Array<[number, number, number, boolean]> = [
  [60, 70, 6, false],
  [150, 40, 8, true],
  [240, 90, 6, false],
  [330, 50, 7, false],
  [420, 100, 6, true],
  [100, 150, 7, false],
  [200, 170, 9, true],
  [310, 150, 6, false],
  [400, 190, 7, false],
];
/** Pairs of node indexes. */
const EDGES: Array<[number, number]> = [
  [0, 1], [1, 2], [2, 3], [3, 4], [0, 5], [1, 6], [2, 6], [5, 6], [6, 7], [2, 7], [3, 7], [7, 8], [4, 8],
];

function GraphMotif({ animate }: { animate: boolean }) {
  return (
    <svg
      viewBox="0 0 480 330"
      aria-hidden
      focusable="false"
      className="h-auto w-full max-w-[30rem] text-[var(--color-primary)]"
    >
      <g className="stroke-[var(--color-border-strong)]" strokeWidth={1.5} fill="none">
        {EDGES.map(([a, b]) => (
          <line
            key={`${a}-${b}`}
            x1={NODES[a][0]} y1={NODES[a][1]} x2={NODES[b][0]} y2={NODES[b][1]}
            strokeDasharray="3 6"
          >
            {animate && (
              <animate attributeName="stroke-dashoffset" from="0" to="-18" dur="2.4s" repeatCount="indefinite" />
            )}
          </line>
        ))}
      </g>
      {NODES.map(([x, y, r, accent], i) => (
        <g key={i}>
          {accent && (
            <circle cx={x} cy={y} r={r + 7} className="fill-[var(--color-primary-soft)]">
              {animate && (
                <animate
                  attributeName="r" values={`${r + 5};${r + 9};${r + 5}`}
                  dur="3.2s" begin={`${(i % 3) * 0.7}s`} repeatCount="indefinite"
                />
              )}
            </circle>
          )}
          <circle
            cx={x} cy={y} r={r}
            className={accent ? "fill-[var(--color-primary)]" : "fill-[var(--color-card)] stroke-[var(--color-input)]"}
            strokeWidth={1.5}
          />
        </g>
      ))}

      {/* A diff with a finding that appears on one line. */}
      <g transform="translate(60 214)">
        <rect width="360" height="100" rx="10" className="fill-[var(--color-card)] stroke-[var(--color-border-strong)]" strokeWidth={1.5} />
        <rect x="14" y="16" width="120" height="7" rx="3.5" className="fill-[var(--color-muted-foreground)]" opacity={0.35} />
        <rect x="0" y="34" width="360" height="18" className="fill-[var(--color-success-soft)]" />
        <rect x="14" y="40" width="190" height="6" rx="3" className="fill-[var(--color-success)]" opacity={0.7} />
        <rect x="0" y="52" width="360" height="18" className="fill-[var(--color-destructive-soft)]" />
        <rect x="14" y="58" width="150" height="6" rx="3" className="fill-[var(--color-destructive)]" opacity={0.7} />
        <rect x="14" y="80" width="90" height="6" rx="3" className="fill-[var(--color-muted-foreground)]" opacity={0.3} />
        <g>
          <rect x="196" y="46" width="150" height="36" rx="8" className="fill-[var(--color-card)] stroke-[var(--color-primary)]" strokeWidth={1.5} />
          <circle cx="212" cy="64" r="6" className="fill-[var(--color-primary)]" />
          <rect x="226" y="56" width="96" height="6" rx="3" className="fill-[var(--color-foreground)]" opacity={0.75} />
          <rect x="226" y="68" width="64" height="5" rx="2.5" className="fill-[var(--color-muted-foreground)]" opacity={0.5} />
          {animate && (
            <>
              <animate
                attributeName="opacity" values="0;0;1;1;0" keyTimes="0;0.15;0.3;0.85;1"
                dur="7s" repeatCount="indefinite"
              />
              <animateTransform
                attributeName="transform" type="translate" values="0 6;0 6;0 0;0 0;0 0"
                keyTimes="0;0.15;0.3;0.85;1" dur="7s" repeatCount="indefinite"
              />
            </>
          )}
        </g>
      </g>
    </svg>
  );
}

// ─── the brand panel ─────────────────────────────────────────────────────

const FEATURES = [
  { key: "graph", Icon: NetworkIcon },
  { key: "review", Icon: GitPullRequestIcon },
  { key: "ask", Icon: MessageSquareIcon },
  { key: "factory", Icon: WorkflowIcon },
] as const;

function BrandPanel() {
  const t = useT();
  const animate = useMayAnimate();
  return (
    <aside
      data-testid="auth-brand-panel"
      className="relative hidden flex-col justify-between gap-8 overflow-y-auto border-r border-[var(--color-border)] bg-[var(--color-muted)] px-10 py-10 lg:sticky lg:top-0 lg:flex lg:h-dvh xl:px-14"
    >
      <div className="flex items-center gap-3">
        <BrandMark size="lg" />
        <BrandWord className="text-2xl" />
      </div>

      <div className="space-y-8">
        <div className="space-y-5">
          <p className="max-w-md text-3xl font-semibold leading-tight tracking-tight text-[var(--color-foreground)]">
            {t("login.tagline")}
          </p>
          {/* On a short window the picture goes first: the words are the point. */}
          <div className="[@media(max-height:840px)]:hidden">
            <GraphMotif animate={animate} />
          </div>
        </div>
        <ul className="grid max-w-xl gap-x-6 gap-y-4 xl:grid-cols-2">
          {FEATURES.map(({ key, Icon }) => (
            <li key={key} className="flex items-start gap-3">
              <span className="mt-0.5 grid size-8 shrink-0 place-items-center rounded-lg bg-[var(--color-primary-soft)] text-[var(--color-primary-soft-foreground)]">
                <Icon aria-hidden className="size-4" />
              </span>
              <span className="min-w-0">
                <span className="block text-sm font-medium text-[var(--color-foreground)]">
                  {t(`login.brand.${key}.title`)}
                </span>
                <span className="block text-sm text-[var(--color-muted-foreground)]">
                  {t(`login.brand.${key}.body`)}
                </span>
              </span>
            </li>
          ))}
        </ul>
      </div>

      <p className="text-xs text-[var(--color-muted-foreground)]">{t("login.trust")}</p>
    </aside>
  );
}

// ─── the frame ───────────────────────────────────────────────────────────

/** Make everything in the document that is not the frame unreachable, and
 *  give it back on the way out. Toasts stay live. */
function useInertShell(ref: React.RefObject<HTMLElement | null>, on: boolean) {
  React.useEffect(() => {
    const root = ref.current;
    if (!on || !root) return;
    const changed: HTMLElement[] = [];
    let node: HTMLElement | null = root;
    while (node && node !== document.body) {
      const parent: HTMLElement | null = node.parentElement;
      if (!parent) break;
      for (const sibling of Array.from(parent.children)) {
        if (sibling === node || !(sibling instanceof HTMLElement) || sibling.inert) continue;
        if (["SCRIPT", "STYLE", "LINK"].includes(sibling.tagName)) continue;
        if (sibling.matches("[data-sonner-toaster], section[aria-label]")) continue;
        sibling.inert = true;
        changed.push(sibling);
      }
      node = parent;
    }
    return () => changed.forEach((el) => { el.inert = false; });
  }, [ref, on]);
}

export function AuthLayout({
  children,
  size = "md",
  cover = false,
}: {
  /** The card's content: usually an `AuthCard`. */
  children: React.ReactNode;
  /** `md` is 400px, `lg` 480px (the consent screen has more to read). */
  size?: "md" | "lg";
  /** Cover the viewport and the shell behind it. */
  cover?: boolean;
}) {
  const t = useT();
  const ref = React.useRef<HTMLDivElement>(null);
  useInertShell(ref, cover);
  // The shell around a covered page already has the <main> landmark.
  const Main = cover ? "div" : "main";
  return (
    <div
      ref={ref}
      className={cn(
        "min-h-dvh bg-[var(--color-background)] text-[var(--color-foreground)] lg:grid lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]",
        cover && "fixed inset-0 z-40 overflow-y-auto",
      )}
    >
      <BrandPanel />
      <div className="flex min-h-dvh min-w-0 flex-col">
        <header className="flex items-center gap-3 px-4 pt-6 lg:hidden">
          <BrandMark size="md" />
          <div className="min-w-0">
            <BrandWord className="block text-lg leading-tight" />
            <p className="truncate text-xs text-[var(--color-muted-foreground)]">{t("login.tagline")}</p>
          </div>
        </header>
        <Main className="flex flex-1 items-center justify-center px-4 py-8 sm:py-10">
          <div className={cn("w-full", size === "lg" ? "max-w-[30rem]" : "max-w-[25rem]")}>{children}</div>
        </Main>
        <footer className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 pb-5 pt-2 sm:px-6">
          <div className="flex items-center gap-1">
            <LanguageSwitcher direction="up" />
            <ThemeToggle />
          </div>
          <p className="text-xs text-[var(--color-muted-foreground)] lg:hidden">{t("login.trust")}</p>
        </footer>
      </div>
    </div>
  );
}

/** The card itself: surface, 12px radius, a hairline. */
export function AuthCard({
  children,
  className,
  ...rest
}: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        "rounded-xl border border-[var(--color-border)] bg-[var(--color-card)] p-5 shadow-[var(--shadow-sm)] sm:p-6",
        className,
      )}
      {...rest}
    >
      {children}
    </div>
  );
}

/** Title and one sentence. `focusTitle` makes the title the place focus
 *  starts (the consent screen, where nothing may be pre-pressed). */
export function AuthHeading({
  title,
  description,
  focusTitle = false,
  className,
}: {
  title: React.ReactNode;
  description?: React.ReactNode;
  focusTitle?: boolean;
  className?: string;
}) {
  const ref = React.useRef<HTMLHeadingElement>(null);
  React.useEffect(() => {
    if (focusTitle) ref.current?.focus();
  }, [focusTitle]);
  return (
    <div className={cn("space-y-1.5", className)}>
      <h1
        ref={ref}
        tabIndex={focusTitle ? -1 : undefined}
        className="text-xl font-semibold leading-snug tracking-tight text-[var(--color-foreground)] focus-visible:outline-none"
      >
        {title}
      </h1>
      {description && (
        <p className="text-sm leading-relaxed text-[var(--color-muted-foreground)]">{description}</p>
      )}
    </div>
  );
}

/** A line with a word in the middle ("or"). No `separator` role: it would
 *  make the word presentational, and the word is the point. */
export function AuthDivider({ label }: { label: string }) {
  return (
    <div className="flex items-center gap-3 text-xs text-[var(--color-muted-foreground)]">
      <span aria-hidden className="h-px flex-1 bg-[var(--color-border)]" />
      <span>{label}</span>
      <span aria-hidden className="h-px flex-1 bg-[var(--color-border)]" />
    </div>
  );
}

/** A password box with a show/hide control. Takes everything an `Input` does,
 *  so it works as a `Field`'s single child. */
export const PasswordInput = React.forwardRef<
  HTMLInputElement,
  Omit<React.InputHTMLAttributes<HTMLInputElement>, "type">
>(({ className, ...props }, ref) => {
  const t = useT();
  const [shown, setShown] = React.useState(false);
  return (
    <div className="relative">
      <Input ref={ref} {...props} type={shown ? "text" : "password"} className={cn("pr-12 sm:pr-10", className)} />
      <button
        type="button"
        onClick={() => setShown((v) => !v)}
        aria-label={shown ? t("login.hidePassword") : t("login.showPassword")}
        aria-pressed={shown}
        className="absolute inset-y-0 right-0 grid w-11 place-items-center rounded-r-lg text-[var(--color-muted-foreground)] transition-colors hover:text-[var(--color-foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-ring)] sm:w-9"
      >
        {shown ? <EyeOffIcon aria-hidden className="size-4" /> : <EyeIcon aria-hidden className="size-4" />}
      </button>
    </div>
  );
});
PasswordInput.displayName = "PasswordInput";

/** The Google mark, for the "Continue with Google" button on the sign-in page
 *  and the invitation card. */
export function GoogleMark() {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48" className="size-4" aria-hidden>
      <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32 29.3 35 24 35c-6.6 0-12-5.4-12-12s5.4-12 12-12c3 0 5.7 1.1 7.8 3l5.7-5.7C34 4.7 29.3 3 24 3 12.4 3 3 12.4 3 24s9.4 21 21 21 21-9.4 21-21c0-1.4-.1-2.4-.4-3.5z" />
      <path fill="#FF3D00" d="M6.3 14.7l6.6 4.8C14.6 16 19 13 24 13c3 0 5.7 1.1 7.8 3l5.7-5.7C34 7.7 29.3 6 24 6c-7 0-13 4-16.7 8.7z" />
      <path fill="#4CAF50" d="M24 45c5.2 0 10-2 13.6-5.2l-6.3-5.3C29.3 36 26.7 37 24 37c-5.3 0-9.7-3-11.3-7.5l-6.5 5C9.6 41 16.3 45 24 45z" />
      <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.7 2-2 3.7-3.7 4.9l6.3 5.3C40.6 35.3 45 30 45 24c0-1.4-.1-2.4-1.4-3.5z" />
    </svg>
  );
}
