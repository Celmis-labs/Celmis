import { createElement, type ComponentType, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { Callout } from "@/components/ui/callout";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { LockedState } from "@/components/ui/locked-state";
import { NotFoundState } from "@/components/ui/not-found-state";

/** `children` as the third argument of createElement, which the types of a required `children` prop do not allow. */
type Loose = ComponentType<Record<string, unknown>>;
const html = (el: ReactElement) => renderToStaticMarkup(el);
const http = (status: number, message = `${status} x`, extra: Record<string, unknown> = {}) =>
  Object.assign(new Error(message), { status }, extra);

describe("EmptyState", () => {
  it("keeps its original form by default", () => {
    const out = html(createElement(EmptyState, { title: "Nothing", description: "Add one", action: "A" }));
    expect(out).toContain("py-12");
    expect(out).toContain("text-sm font-semibold");
    expect(out).not.toContain("<svg");
    expect(out).not.toContain("data-state");
  });

  it("draws the graph motif and a heading only on first use", () => {
    const out = html(createElement(EmptyState, { variant: "first-use", title: "No repos", description: "Connect one" }));
    expect(out).toContain('data-state="empty-first-use"');
    expect(out).toContain("<svg");
    expect(out).toContain('aria-hidden="true"');
    expect(out).toContain('role="heading"');
    expect(out).toContain("max-w-[420px]");
  });

  it("is one line without a motif when compact, with Clear filters only on request", () => {
    const plain = html(createElement(EmptyState, { variant: "compact", title: "No match" }));
    expect(plain).toContain("No match");
    expect(plain).not.toContain("<svg");
    expect(plain).not.toContain("Clear filters");
    const withClear = html(createElement(EmptyState, { variant: "compact", title: "No match", onClearFilters: () => {} }));
    expect(withClear).toContain("Clear filters");
  });

  it("says what a filter found in a status region when compact", () => {
    const out = html(createElement(EmptyState, { variant: "compact", title: "No match" }));
    expect(out).toContain('<span role="status">No match</span>');
  });
});

describe("Callout", () => {
  it("renders the classic look unchanged by default", () => {
    const out = html(createElement(Callout as Loose, { tone: "warning" }, "Careful"));
    expect(out).toContain("text-xs");
    expect(out).toContain("text-[var(--color-warning)]");
    expect(out).not.toContain("<svg");
    expect(out).not.toContain("sr-only");
  });

  it("puts the tone in the ground and the icon, and the words in the text colour, when soft", () => {
    const out = html(createElement(Callout as Loose, { tone: "info", variant: "soft" }, "Note this"));
    expect(out).toContain("bg-[var(--color-info-soft)]");
    expect(out).toContain("text-[var(--color-foreground)]");
    expect(out).toContain("<svg");
    expect(out).toContain("Note:");
  });

  it("names the tone to a screen reader and announces only danger", () => {
    const danger = html(createElement(Callout as Loose, { tone: "danger", variant: "soft" }, "Broke"));
    expect(danger).toContain('role="alert"');
    expect(danger).toContain("Error:");
    const success = html(createElement(Callout as Loose, { tone: "success", variant: "soft" }, "Done"));
    expect(success).not.toContain("role=");
    expect(success).toContain("Done:");
  });

  it("shows an action at the end", () => {
    const out = html(createElement(Callout as Loose, { variant: "soft", action: createElement("a", { href: "/x" }, "Open") }, "Hi"));
    expect(out).toContain('href="/x"');
  });
});

describe("LockedState", () => {
  it("says what the page is, which role opens it, and offers one way back", () => {
    const out = html(createElement(LockedState, { title: "Server logs", role: "global administrators" }));
    expect(out).toContain("Server logs");
    expect(out).toContain("Only global administrators can open it.");
    expect(out).toContain('href="/dashboard"');
    expect(out).toContain("Go to Overview");
  });

  it("uses the muted colour for the lock, never the warning colour", () => {
    const out = html(createElement(LockedState, { title: "x" }));
    expect(out).toContain("text-[var(--color-subtle-foreground)]");
    expect(out).not.toContain("warning");
  });

  it("says what an unlicensed module does", () => {
    const out = html(createElement(LockedState, { variant: "module", moduleName: "SSO", description: "Sign in with your IdP" }));
    expect(out).toContain("SSO is not part of your licence");
    expect(out).toContain("Sign in with your IdP");
  });
});

describe("NotFoundState", () => {
  it("names the object and links to the list", () => {
    const out = html(createElement(NotFoundState, { object: "repository", backHref: "/repositories", backLabel: "Back to repositories" }));
    expect(out).toContain("This repository does not exist or you cannot see it.");
    expect(out).toContain('href="/repositories"');
  });

  it("has a sentence without an object", () => {
    expect(html(createElement(NotFoundState, {}))).toContain("This page does not exist or you cannot see it.");
  });
});

describe("ErrorState", () => {
  const render = (error: unknown, props: Record<string, unknown> = {}) =>
    html(createElement(ErrorState, { error, onRetry: () => {}, ...props }));

  it("says 401 in words and links to sign-in", () => {
    const out = render(http(401));
    expect(out).toContain("Sign in again to continue");
    expect(out).toContain('href="/login"');
    expect(out).toContain('role="alert"');
  });

  it("renders LockedState for 403 and NotFoundState for 404", () => {
    expect(render(http(403))).toContain('data-state="locked"');
    expect(render(http(404))).toContain('data-state="not-found"');
  });

  it("counts down a 429 from Retry-After", () => {
    const out = render(http(429, "x", { retryAfter: 12 }), { freezeCountdown: true });
    expect(out).toContain("Too many requests, trying again in 12 seconds.");
  });

  it("falls back to the fixed backoff when no wait is named", () => {
    expect(render(http(429), { freezeCountdown: true })).toContain("in 10 seconds");
  });

  it("does not promise a retry it will not make", () => {
    expect(render(http(429, "x", { retryAfter: 600 }))).toContain("Wait a moment, then try again.");
    expect(render(http(429, "x", { retryAfter: 5 }), { autoRetry: false })).toContain("Wait a moment");
  });

  it("says the server cannot be reached", () => {
    expect(render(new TypeError("Failed to fetch"))).toContain("Cannot reach the server");
  });

  it("keeps the technical message hidden until asked", () => {
    const closed = render(http(500, "Internal Server Error"));
    expect(closed).toContain("Show details");
    expect(closed).toContain('aria-expanded="false"');
    expect(closed).not.toContain("HTTP 500: Internal Server Error");
    const open = render(http(500, "Internal Server Error"), { defaultDetailsOpen: true });
    expect(open).toContain("HTTP 500: Internal Server Error");
    expect(open).toContain("font-mono");
    expect(open).toContain("Hide details");
    // It scrolls, so the keyboard can reach it, and it has a name.
    expect(open).toMatch(/<pre[^>]*tabindex="0"[^>]*aria-label="[^"]+"/);
  });

  it("has no Retry button without a handler", () => {
    const out = html(createElement(ErrorState, { error: http(500) }));
    expect(out).not.toContain("Retry");
  });
});
