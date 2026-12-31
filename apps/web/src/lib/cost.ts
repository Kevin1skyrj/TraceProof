import type { Schemas } from "./api";

const LARGEST = 7;
export const OTHER_MODELS = "Other models";

export interface CostSeries {
  /** Names in a stable order. The last may stand for all smaller models. */
  names: string[];
  points: ({ bucket: string } & Record<string, number | string>)[];
}

export const modelName = (m: { provider: string; model: string }) => `${m.provider} / ${m.model}`;

/** Cost per bucket and model, with everything past the seven largest added up. */
export function costSeries(cost: Schemas["Cost"]): CostSeries {
  const priced = cost.models.filter((m) => m.estimated_cost_usd > 0);
  const largest = [...priced]
    .sort((a, b) => b.estimated_cost_usd - a.estimated_cost_usd)
    .slice(0, LARGEST)
    .map(modelName)
    .sort(); // by name, so that a model keeps its color when costs change places
  const names = priced.length > LARGEST ? [...largest, OTHER_MODELS] : largest;
  const buckets = new Map<string, { bucket: string } & Record<string, number | string>>();
  for (const point of cost.series) {
    const row =
      buckets.get(point.bucket) ??
      Object.assign({ bucket: point.bucket }, Object.fromEntries(names.map((n) => [n, 0])));
    buckets.set(point.bucket, row);
    const own = modelName(point);
    const name = largest.includes(own) ? own : OTHER_MODELS;
    if (names.includes(name)) row[name] = Number(row[name] ?? 0) + point.estimated_cost_usd;
  }
  return { names, points: [...buckets.values()] };
}
