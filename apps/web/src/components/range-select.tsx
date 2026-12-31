"use client";

import { useRange } from "@/lib/hooks";
import { RANGES, type RangeKey } from "@/lib/ranges";
import { Select } from "./ui/controls";

export function RangeSelect() {
  const [range, setRange] = useRange();
  return (
    <Select
      aria-label="Period"
      className="w-40"
      value={range}
      onChange={(e) => setRange(e.target.value as RangeKey)}
    >
      {Object.entries(RANGES).map(([key, { label }]) => (
        <option key={key} value={key}>
          {label}
        </option>
      ))}
    </Select>
  );
}
