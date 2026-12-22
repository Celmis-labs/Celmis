import { describe, expect, it } from "vitest";

import type { IncomingAlert } from "@/lib/api";
import {
  NO_REPO, alertSeverity, curlExample, fixFromHereHref, focusAfterAction, formatWhen, ingestUrl, isNarrowed, neighbours,
  repoChoices, toView, viewCounts, visibleAlerts,
} from "./alerts-logic";

function alert(p: Partial<IncomingAlert> & { id: string }): IncomingAlert {
  return {
    source: "grafana",
    title: `Alert ${p.id}`,
    body: "",
    severity: "warning",
    status: "new",
    repo_hint: null,
    session_id: null,
    created_at: "2026-12-20T10:00:00Z",
    ...p,
  };
}

const ALERTS: IncomingAlert[] = [
  alert({ id: "a", title: "5xx rate above 2% on api", severity: "critical", repo_hint: "org/service-a", created_at: "2026-12-21T10:00:00Z" }),
  alert({ id: "b", title: "Queue lag", status: "acked", created_at: "2026-12-21T09:00:00Z" }),
  alert({ id: "c", title: "Disk full", status: "fixed", severity: "error", repo_hint: "org/infra", body: "on db-1", created_at: "2026-12-21T11:00:00Z" }),
  alert({ id: "d", title: "Latency", repo_hint: "org/service-a", severity: "info", created_at: "2026-12-21T08:00:00Z" }),
];

const NONE = { q: "", severity: "", repo: "" };

describe("toView", () => {
  it("falls back to new for anything unknown", () => {
    expect(toView("acked")).toBe("acked");
    expect(toView("all")).toBe("all");
    expect(toView("bogus")).toBe("new");
    expect(toView(null)).toBe("new");
  });
});

describe("alertSeverity", () => {
  it("maps the four words and reads anything else as info", () => {
    expect(alertSeverity("critical")).toBe("critical");
    expect(alertSeverity("error")).toBe("error");
    expect(alertSeverity("warning")).toBe("warning");
    expect(alertSeverity("info")).toBe("info");
    expect(alertSeverity("page")).toBe("info");
  });
});

describe("visibleAlerts", () => {
  it("shows one state, newest first", () => {
    expect(visibleAlerts(ALERTS, { view: "new", ...NONE }).map((a) => a.id)).toEqual(["a", "d"]);
    expect(visibleAlerts(ALERTS, { view: "all", ...NONE }).map((a) => a.id)).toEqual(["c", "a", "b", "d"]);
  });

  it("narrows by severity, repository and text", () => {
    expect(visibleAlerts(ALERTS, { view: "all", ...NONE, severity: "critical" }).map((a) => a.id)).toEqual(["a"]);
    expect(visibleAlerts(ALERTS, { view: "all", ...NONE, repo: "org/service-a" }).map((a) => a.id)).toEqual(["a", "d"]);
    expect(visibleAlerts(ALERTS, { view: "all", ...NONE, repo: NO_REPO }).map((a) => a.id)).toEqual(["b"]);
    expect(visibleAlerts(ALERTS, { view: "all", ...NONE, q: "DB-1" }).map((a) => a.id)).toEqual(["c"]);
    expect(visibleAlerts(ALERTS, { view: "all", ...NONE, q: "infra" }).map((a) => a.id)).toEqual(["c"]);
  });

  it("does not reorder the input", () => {
    const input = [...ALERTS];
    visibleAlerts(input, { view: "all", ...NONE });
    expect(input.map((a) => a.id)).toEqual(["a", "b", "c", "d"]);
  });
});

describe("viewCounts", () => {
  it("counts every state, after the other filters", () => {
    expect(viewCounts(ALERTS, NONE)).toEqual({ new: 2, acked: 1, fixed: 1, all: 4 });
    expect(viewCounts(ALERTS, { ...NONE, repo: "org/service-a" })).toEqual({ new: 2, acked: 0, fixed: 0, all: 2 });
  });
});

describe("repoChoices", () => {
  it("lists named repositories once, sorted, and says whether any alert named none", () => {
    expect(repoChoices(ALERTS)).toEqual({ repos: ["org/infra", "org/service-a"], hasNone: true });
    expect(repoChoices([ALERTS[0]])).toEqual({ repos: ["org/service-a"], hasNone: false });
  });
});

describe("isNarrowed", () => {
  it("ignores blank search text", () => {
    expect(isNarrowed(NONE)).toBe(false);
    expect(isNarrowed({ ...NONE, q: "  " })).toBe(false);
    expect(isNarrowed({ ...NONE, severity: "error" })).toBe(true);
  });
});

describe("neighbours", () => {
  const rows = [{ id: "x" }, { id: "y" }, { id: "z" }];
  it("finds the rows around the open one", () => {
    expect(neighbours(rows, "y")).toEqual({ previous: { id: "x" }, next: { id: "z" } });
    expect(neighbours(rows, "x")).toEqual({ previous: undefined, next: { id: "y" } });
    expect(neighbours(rows, "gone")).toEqual({});
    expect(neighbours(rows, null)).toEqual({});
  });
});

describe("fixFromHereHref", () => {
  it("hands prompt, repository and alert to a new session", () => {
    const href = fixFromHereHref(ALERTS[0]);
    expect(href.startsWith("/claude?")).toBe(true);
    const q = new URLSearchParams(href.slice("/claude?".length));
    expect(q.get("prompt")).toBe("Fix this production alert:\n\n5xx rate above 2% on api\n\n");
    expect(q.get("repo")).toBe("org/service-a");
    expect(q.get("alert")).toBe("a");
  });

  it("leaves the repository out when the alert names none, and caps the prompt", () => {
    const q = new URLSearchParams(fixFromHereHref(alert({ id: "z", body: "x".repeat(5000) })).split("?")[1]);
    expect(q.has("repo")).toBe(false);
    expect(q.get("prompt")!.length).toBe(4000);
  });
});

describe("ingestUrl and curlExample", () => {
  it("absolutises the path behind /backend, and has nothing without one", () => {
    expect(ingestUrl("https://celmis.example", "/webhook/alerts/w.s")).toBe("https://celmis.example/backend/webhook/alerts/w.s");
    expect(ingestUrl("https://celmis.example", null)).toBeNull();
  });

  it("uses a placeholder until the URL is revealed", () => {
    expect(curlExample(null)).toContain("curl -X POST <ingest-url>");
    expect(curlExample("https://h/x")).toContain("curl -X POST https://h/x");
    expect(curlExample(null)).toContain('"title": "Payment API 500s"');
  });
});

describe("formatWhen", () => {
  it("formats in the language it is given, not the browser's", () => {
    const iso = "2026-12-21T14:32:00Z";
    const opts: Intl.DateTimeFormatOptions = { dateStyle: "short", timeStyle: "short" };
    expect(formatWhen(iso, "uk")).toBe(new Intl.DateTimeFormat("uk", opts).format(new Date(iso)));
    expect(formatWhen(iso, "en")).toBe(new Intl.DateTimeFormat("en", opts).format(new Date(iso)));
    expect(formatWhen(iso, "uk")).not.toBe(formatWhen(iso, "en"));
  });

  it("says nothing for nothing and keeps text it cannot read", () => {
    expect(formatWhen(null, "en")).toBe("—");
    expect(formatWhen("soon", "en")).toBe("soon");
  });
});

describe("focusAfterAction", () => {
  it("waits while the write is in flight", () => {
    expect(focusAfterAction("new", "new", true)).toBeNull();
  });
  it("lands on Mark fixed after Acknowledge, on the title after Mark fixed", () => {
    expect(focusAfterAction("new", "acked", false)).toBe("markFixed");
    expect(focusAfterAction("new", "fixed", false)).toBe("title");
    expect(focusAfterAction("acked", "fixed", false)).toBe("title");
  });
  it("goes back to the pressed button when nothing changed", () => {
    expect(focusAfterAction("new", "new", false)).toBe("pressed");
  });
});
