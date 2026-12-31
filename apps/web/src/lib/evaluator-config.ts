export interface ConfigField {
  name: string;
  type: "number" | "integer" | "string" | "boolean" | "list" | "json";
  required: boolean;
  choices?: string[];
  initial?: unknown;
  minimum?: number;
  maximum?: number;
}

type Property = Record<string, unknown> & { anyOf?: Property[] };

/** Form fields for the settings of an evaluator, from its JSON Schema. */
export function configFields(schema: Record<string, unknown>): ConfigField[] {
  const required = (schema.required as string[] | undefined) ?? [];
  const properties = (schema.properties ?? {}) as Record<string, Property>;
  return Object.entries(properties).map(([name, property]) => {
    // Optional settings are a union with null.
    const kind = property.anyOf?.find((option) => option.type !== "null") ?? property;
    const type =
      kind.type === "array"
        ? "list"
        : ["number", "integer", "string", "boolean"].includes(String(kind.type))
          ? (kind.type as ConfigField["type"])
          : "json";
    return {
      name,
      type,
      required: required.includes(name),
      choices: kind.enum as string[] | undefined,
      initial: property.default ?? undefined,
      minimum: kind.minimum as number | undefined,
      maximum: kind.maximum as number | undefined,
    };
  });
}

/** What was typed, as settings. Fields left empty keep the evaluator's own default. */
export function readConfig(fields: ConfigField[], values: Record<string, string>) {
  const config: Record<string, unknown> = {};
  for (const { name, type, required } of fields) {
    const value = (values[name] ?? "").trim();
    if (!value) {
      if (required) throw new Error(`${name} is required`);
      continue;
    }
    if (type === "number" || type === "integer") config[name] = Number(value);
    else if (type === "boolean") config[name] = value === "true";
    else if (type === "list")
      config[name] = value
        .split("\n")
        .map((v) => v.trim())
        .filter(Boolean);
    else if (type === "json") {
      try {
        config[name] = JSON.parse(value);
      } catch {
        throw new Error(`${name} is not valid JSON`);
      }
    } else config[name] = value;
  }
  return config;
}
