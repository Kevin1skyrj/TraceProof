const NONE = "–";
type Maybe = number | null | undefined;

const missing = (value: Maybe): value is null | undefined => value === null || value === undefined;

export function count(value: Maybe): string {
  if (missing(value)) return NONE;
  return value < 10_000
    ? value.toLocaleString("en-US")
    : new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(
        value,
      );
}

export function duration(ms: Maybe): string {
  if (missing(ms)) return NONE;
  if (ms < 1) return ms === 0 ? "0 ms" : "<1 ms";
  if (ms < 1_000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1_000).toFixed(ms < 10_000 ? 2 : 1)} s`;
  return `${Math.floor(ms / 60_000)} min ${Math.round((ms % 60_000) / 1_000)} s`;
}

/** Small amounts keep significant digits, so a real cost never reads as zero. */
export function usd(value: Maybe): string {
  if (missing(value)) return NONE;
  if (value === 0) return "$0";
  if (value < 0.01) return `$${Number(value.toPrecision(2)).toFixed(8).replace(/0+$/, "")}`;
  return `$${value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** For chart axes, where rounding to cents would repeat a label. */
export function usdTick(value: number): string {
  return value === 0 || value >= 1 ? usd(value) : `$${Number(value.toPrecision(3))}`;
}

export function percent(part: Maybe, whole?: number): string {
  if (missing(part) || whole === 0) return NONE;
  const share = (whole === undefined ? part : part / whole) * 100;
  return `${share.toFixed(share === 0 || share === 100 ? 0 : 1)}%`;
}

export function score(value: Maybe): string {
  return missing(value) ? NONE : value.toFixed(2);
}

export function dateTime(value: string | null | undefined): string {
  if (!value) return NONE;
  return new Date(value).toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function ago(value: string | null | undefined, now = Date.now()): string {
  if (!value) return "never";
  const seconds = Math.round((now - new Date(value).getTime()) / 1_000);
  if (seconds < 60) return "just now";
  for (const [unit, size, limit] of [
    ["min", 60, 3_600],
    ["h", 3_600, 86_400],
    ["d", 86_400, 30 * 86_400],
  ] as const) {
    if (seconds < limit) return `${Math.floor(seconds / size)} ${unit} ago`;
  }
  return new Date(value).toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

export function plural(value: number, one: string, many = `${one}s`): string {
  return `${count(value)} ${value === 1 ? one : many}`;
}

export function isPast(value: string | null | undefined, now = Date.now()): boolean {
  return !!value && Date.parse(value) < now;
}

export function text(value: unknown): string {
  if (value === null || value === undefined) return "";
  return typeof value === "string" ? value : JSON.stringify(value);
}
