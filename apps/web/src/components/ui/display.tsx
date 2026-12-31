import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  CircleDashed,
  CircleSlash,
  Clock,
  type LucideIcon,
  XCircle,
} from "lucide-react";
import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/lib/cn";

export type Tone = "good" | "bad" | "warn" | "neutral" | "accent";
const TONES: Record<Tone, string> = {
  good: "bg-good-wash text-good",
  bad: "bg-bad-wash text-bad",
  warn: "bg-warn-wash text-warn",
  neutral: "bg-sunken text-soft",
  accent: "bg-accent-wash text-accent",
};

export function Badge({
  tone = "neutral",
  icon: Icon,
  children,
  className,
}: {
  tone?: Tone;
  icon?: LucideIcon;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-medium whitespace-nowrap",
        TONES[tone],
        className,
      )}
    >
      {Icon && <Icon className="size-3" aria-hidden />}
      {children}
    </span>
  );
}

const STATES: Record<string, [Tone, LucideIcon, string]> = {
  ok: ["good", CheckCircle2, "OK"],
  error: ["bad", XCircle, "Error"],
  PASSED: ["good", CheckCircle2, "Passed"],
  FAILED: ["bad", XCircle, "Failed"],
  UNAVAILABLE: ["neutral", CircleSlash, "Not measured"],
  ERROR: ["warn", AlertTriangle, "Evaluator error"],
  QUEUED: ["neutral", Clock, "Queued"],
  RUNNING: ["accent", CircleDashed, "Running"],
  COMPLETED: ["good", CheckCircle2, "Completed"],
  PARTIALLY_COMPLETED: ["warn", AlertTriangle, "Partly completed"],
  CANCELLED: ["neutral", Ban, "Cancelled"],
  regression: ["bad", XCircle, "Newly failing"],
  failing: ["warn", AlertTriangle, "Still failing"],
  fixed: ["good", CheckCircle2, "Fixed"],
  undecided: ["neutral", CircleSlash, "Undecided"],
  passing: ["neutral", CheckCircle2, "Still passing"],
};

/** A state is always an icon and a word, never a color alone. */
export function State({ value }: { value: string }) {
  const [tone, icon, label] = STATES[value] ?? ["neutral", CircleSlash, value];
  return (
    <Badge tone={tone} icon={icon}>
      {label}
    </Badge>
  );
}

export function Panel({
  title,
  action,
  children,
  className,
  flush,
}: {
  title?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
  /** No padding, for tables that reach the edges. */
  flush?: boolean;
}) {
  return (
    <section className={cn("min-w-0 rounded-lg border bg-surface", className)}>
      {(title || action) && (
        <div className="flex min-h-11 flex-wrap items-center justify-between gap-2 px-4 pt-2.5 pb-1">
          <h2 className="text-sm font-semibold">{title}</h2>
          {action}
        </div>
      )}
      <div className={flush ? undefined : cn("px-4 pb-4", !title && !action && "pt-4")}>
        {children}
      </div>
    </section>
  );
}

export function Stat({
  label,
  value,
  note,
}: {
  label: string;
  value: ReactNode;
  note?: ReactNode;
}) {
  return (
    <div className="min-w-0 bg-surface px-4 py-3">
      <dt className="text-xs text-soft">{label}</dt>
      <dd className="mt-0.5 text-xl font-semibold">{value}</dd>
      {note && <dd className="mt-0.5 text-xs text-soft">{note}</dd>}
    </div>
  );
}

/** Figures that share one frame, divided by hairlines. */
export function Stats({ children }: { children: ReactNode }) {
  return (
    <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border bg-line *:grow sm:flex sm:flex-wrap *:sm:basis-36">
      {children}
    </dl>
  );
}

export function PageHeader({
  title,
  description,
  children,
}: {
  title: ReactNode;
  description?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-lg font-semibold break-words">{title}</h1>
        {description && <div className="mt-0.5 max-w-3xl text-sm text-soft">{description}</div>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </header>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="px-4 py-10 text-center">
      <p className="font-medium">{title}</p>
      {children && <div className="mx-auto mt-1 max-w-md text-sm text-soft">{children}</div>}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("animate-pulse rounded-md bg-sunken", className)} />;
}

export function Code({ className, ...props }: ComponentProps<"pre">) {
  return (
    <pre
      tabIndex={0} // so that the keyboard can scroll it
      className={cn(
        "max-h-96 overflow-auto rounded-md bg-sunken p-3 font-mono text-xs break-words whitespace-pre-wrap",
        className,
      )}
      {...props}
    />
  );
}
