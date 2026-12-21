export type MeterLevel = "ok" | "warning" | "danger";

/** 0-100, rounded, clamped. A zero or missing limit reads as empty. */
export function percent(value: number, max: number): number {
  if (!Number.isFinite(value) || !Number.isFinite(max) || max <= 0) return 0;
  return Math.round(Math.min(1, Math.max(0, value / max)) * 100);
}

/**
 * Where a quantity stands against its limit. `threshold` is the fraction at
 * which it turns to a warning (0.8 by default); at or past the limit it is
 * danger. A quantity under the threshold is just ok.
 */
export function meterLevel(value: number, limit: number, threshold = 0.8): MeterLevel {
  if (!(limit > 0)) return "ok";
  if (value >= limit) return "danger";
  return value >= limit * threshold ? "warning" : "ok";
}

/** Fill width of a bar that must show something once there is something. */
export function fillPercent(value: number, max: number): number {
  const p = percent(value, max);
  return value > 0 && p === 0 ? 1 : p;
}
