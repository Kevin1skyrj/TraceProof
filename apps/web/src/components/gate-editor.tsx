"use client";

import { Plus, X } from "lucide-react";
import { Button, Input, Select } from "./ui/controls";

export type Gates = { name: string; limit: string }[];

const FIXED: Record<string, string> = {
  max_regressions: "Newly failing cases, at most",
  min_pass_rate: "Share of cases passed, at least (0 to 1)",
  max_latency_ms: "P95 latency in ms, at most",
  max_cost_usd: "Mean cost per case in USD, at most",
  max_evaluator_errors: "Evaluator errors, at most",
};

export function readGates(gates: Gates): Record<string, number> {
  return Object.fromEntries(
    gates.filter((g) => g.limit.trim() !== "").map((g) => [g.name, Number(g.limit)]),
  );
}

export function GateEditor({
  gates,
  evaluators,
  onChange,
}: {
  gates: Gates;
  evaluators: string[];
  onChange: (gates: Gates) => void;
}) {
  const names = {
    ...FIXED,
    ...Object.fromEntries(evaluators.map((e) => [e, `Mean ${e} score, at least (0 to 1)`])),
  };
  const unused = Object.keys(names).filter((name) => !gates.some((g) => g.name === name));
  const update = (index: number, change: Partial<Gates[number]>) =>
    onChange(gates.map((g, i) => (i === index ? { ...g, ...change } : g)));
  return (
    <div className="space-y-2">
      {gates.map((gate, i) => (
        <div key={gate.name} className="flex gap-2">
          <Select
            aria-label="Gate"
            value={gate.name}
            onChange={(e) => update(i, { name: e.target.value })}
          >
            {[gate.name, ...unused].map((name) => (
              <option key={name} value={name}>
                {names[name] ?? name}
              </option>
            ))}
          </Select>
          <Input
            aria-label={`Limit: ${names[gate.name] ?? gate.name}`}
            type="number"
            min={0}
            step="any"
            required
            className="w-28"
            value={gate.limit}
            onChange={(e) => update(i, { limit: e.target.value })}
          />
          <Button
            tone="ghost"
            size="icon"
            aria-label={`Remove gate: ${names[gate.name] ?? gate.name}`}
            onClick={() => onChange(gates.filter((_, other) => other !== i))}
          >
            <X />
          </Button>
        </div>
      ))}
      {unused[0] && (
        <Button size="small" onClick={() => onChange([...gates, { name: unused[0]!, limit: "" }])}>
          <Plus />
          Add gate
        </Button>
      )}
    </div>
  );
}
