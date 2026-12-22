/**
 * How the health page reads the statuses the endpoint returns.
 *
 * Health is not the same as setting: "healthy" and "connected" say a thing
 * answered, "degraded", "unreachable" and "error" say it is in trouble;
 * "configured", "not configured", "enabled" and "disabled" say what someone
 * switched on or off, which is not a verdict, so they stay plain words.
 */

export type HealthTone = "ok" | "partial" | "failed" | "setting";

export function healthTone(status: string): HealthTone {
  switch (status) {
    case "healthy":
    case "connected":
      return "ok";
    case "degraded":
      return "partial";
    case "unreachable":
    case "error":
      return "failed";
    default:
      return "setting";
  }
}

export type HealthSummary = { total: number; ok: number; degraded: number; failed: number };

export function summarize(cards: readonly { status: string }[]): HealthSummary {
  const out: HealthSummary = { total: cards.length, ok: 0, degraded: 0, failed: 0 };
  for (const c of cards) {
    const tone = healthTone(c.status);
    if (tone === "ok") out.ok += 1;
    else if (tone === "partial") out.degraded += 1;
    else if (tone === "failed") out.failed += 1;
  }
  return out;
}
