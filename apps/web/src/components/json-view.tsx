"use client";

import { Check, Copy } from "lucide-react";
import { useState } from "react";
import { Button } from "./ui/controls";
import { Code } from "./ui/display";

const MANY = 50;

function Scalar({ value }: { value: unknown }) {
  if (typeof value === "string") {
    return <span className="break-words whitespace-pre-wrap">&quot;{value}&quot;</span>;
  }
  return <span className="text-accent">{String(value)}</span>;
}

function Node({ name, value, depth }: { name?: string; value: unknown; depth: number }) {
  const [shown, setShown] = useState(MANY);
  const label = name !== undefined && <span className="text-soft">{name}: </span>;
  if (value === null || typeof value !== "object") {
    return (
      <div>
        {label}
        <Scalar value={value} />
      </div>
    );
  }
  const entries = Object.entries(value);
  const size = Array.isArray(value) ? `[${entries.length}]` : `{${entries.length}}`;
  if (!entries.length) {
    return (
      <div>
        {label}
        {Array.isArray(value) ? "[]" : "{}"}
      </div>
    );
  }
  return (
    <details open={depth < 2}>
      <summary>
        {label}
        <span className="text-soft">{size}</span>
      </summary>
      <div className="ml-1.5 border-l pl-3">
        {entries.slice(0, shown).map(([key, item]) => (
          <Node key={key} name={key} value={item} depth={depth + 1} />
        ))}
        {entries.length > shown && (
          <Button tone="ghost" size="small" onClick={() => setShown(shown + 10 * MANY)}>
            Show more ({entries.length - shown} left)
          </Button>
        )}
      </div>
    </details>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <Button
      tone="ghost"
      size="small"
      onClick={async () => {
        await navigator.clipboard.writeText(text);
        setCopied(true);
        setTimeout(() => setCopied(false), 1_500);
      }}
    >
      {copied ? <Check /> : <Copy />}
      <span aria-live="polite">{copied ? "Copied" : label}</span>
    </Button>
  );
}

/** Values are untrusted. They are only ever rendered as text. */
export function JsonView({ title, value }: { title: string; value: unknown }) {
  const isText = typeof value === "string";
  const raw = isText ? value : JSON.stringify(value, null, 2);
  const missing = value === null || value === undefined;
  return (
    <div>
      <div className="flex min-h-7 items-center justify-between">
        <h3 className="text-xs font-medium text-soft">{title}</h3>
        {!missing && <CopyButton text={raw} />}
      </div>
      {missing ? (
        <p className="text-sm text-soft">Not recorded</p>
      ) : isText ? (
        <Code>{value}</Code>
      ) : (
        <div
          className="max-h-96 overflow-auto rounded-md bg-sunken p-3 font-mono text-xs"
          tabIndex={0}
        >
          <Node value={value} depth={0} />
        </div>
      )}
    </div>
  );
}
