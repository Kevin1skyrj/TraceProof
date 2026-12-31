export const RANGES = {
  "24h": { label: "Last 24 hours", hours: 24 },
  "7d": { label: "Last 7 days", hours: 7 * 24 },
  "30d": { label: "Last 30 days", hours: 30 * 24 },
  "90d": { label: "Last 90 days", hours: 90 * 24 },
} as const;
export type RangeKey = keyof typeof RANGES;

export function isRange(value: string | null): value is RangeKey {
  return value !== null && value in RANGES;
}

export function windowOf(range: RangeKey, now = Date.now()): { start: string; end: string } {
  return {
    start: new Date(now - RANGES[range].hours * 3_600_000).toISOString(),
    end: new Date(now).toISOString(),
  };
}

/**
 * Adds the buckets that the server left out because nothing happened in them. `empty` holds
 * what they mean: zero requests, but an unknown latency.
 */
export function fillBuckets<T extends { bucket: string }>(
  points: T[],
  bucket: string,
  range: RangeKey,
  empty: Omit<T, "bucket">,
  now = Date.now(),
): T[] {
  const step = bucket === "hour" ? 3_600_000 : 86_400_000;
  const known = new Map(points.map((p) => [new Date(p.bucket).getTime(), p]));
  const filled: T[] = [];
  const first = Math.floor((now - RANGES[range].hours * 3_600_000) / step) * step;
  for (let at = first; at <= now; at += step) {
    filled.push(known.get(at) ?? ({ ...empty, bucket: new Date(at).toISOString() } as T));
  }
  return filled;
}

export function bucketLabel(value: string, bucket: string): string {
  const date = new Date(value);
  return bucket === "hour"
    ? date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })
    : // Days are cut in UTC, so they are also named in UTC.
      date.toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" });
}
