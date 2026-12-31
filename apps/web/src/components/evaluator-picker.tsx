"use client";

import { useId } from "react";
import type { Schemas } from "@/lib/api";
import { type ConfigField, configFields } from "@/lib/evaluator-config";
import { text } from "@/lib/format";
import { Field, Input, Select, Textarea } from "./ui/controls";
import { Badge } from "./ui/display";

type Evaluator = Schemas["EvaluatorOut"];
/** What was typed for each chosen evaluator, by setting. */
export type Chosen = Record<string, Record<string, string>>;

function Setting({
  field,
  value,
  onChange,
}: {
  field: ConfigField;
  value: string;
  onChange: (value: string) => void;
}) {
  const options = field.type === "boolean" ? ["true", "false"] : field.choices;
  const shared = {
    value,
    required: field.required,
    onChange: (e: { target: { value: string } }) => onChange(e.target.value),
  };
  const fallback = field.initial === undefined ? "" : `Default: ${text(field.initial)}`;
  return (
    <Field
      label={field.name}
      hint={
        field.type === "list" ? "One per line" : field.type === "json" ? "A JSON value" : undefined
      }
    >
      {(ids) =>
        options ? (
          <Select {...ids} {...shared}>
            <option value="">{fallback || "Choose"}</option>
            {options.map((o) => (
              <option key={o}>{o}</option>
            ))}
          </Select>
        ) : field.type === "list" || field.type === "json" ? (
          <Textarea {...ids} {...shared} rows={2} placeholder={fallback} />
        ) : (
          <Input
            {...ids}
            {...shared}
            placeholder={fallback}
            {...(field.type === "string"
              ? {}
              : {
                  type: "number",
                  step: field.type === "integer" ? 1 : "any",
                  min: field.minimum,
                  max: field.maximum,
                })}
          />
        )
      }
    </Field>
  );
}

export function EvaluatorPicker({
  evaluators,
  chosen,
  onChange,
}: {
  evaluators: Evaluator[];
  chosen: Chosen;
  onChange: (chosen: Chosen) => void;
}) {
  const id = useId();
  const toggle = (name: string, on: boolean) => {
    const next = { ...chosen };
    if (on) next[name] = {};
    else delete next[name];
    onChange(next);
  };
  return (
    <fieldset>
      <legend className="mb-1 text-sm font-medium">
        Evaluators ({Object.keys(chosen).length} chosen)
      </legend>
      <ul className="max-h-72 divide-y overflow-y-auto rounded-md border">
        {evaluators.map((e) => {
          const values = chosen[e.name];
          return (
            <li key={e.name} className="px-3 py-2">
              <div className="flex items-start gap-2 text-sm">
                <input
                  id={`${id}-${e.name}`}
                  type="checkbox"
                  className="mt-0.5 size-4 accent-(--accent)"
                  checked={values !== undefined}
                  onChange={(event) => toggle(e.name, event.target.checked)}
                />
                <label htmlFor={`${id}-${e.name}`} className="min-w-0 flex-1">
                  <span className="font-medium">{e.name}</span> <Badge>{e.category}</Badge>
                  <span className="block text-xs text-soft">{e.description.split("\n")[0]}</span>
                </label>
              </div>
              {values && (
                <div className="mt-2 grid gap-3 pl-6 sm:grid-cols-2">
                  {configFields(e.config_schema).map((field) => (
                    <Setting
                      key={field.name}
                      field={field}
                      value={values[field.name] ?? ""}
                      onChange={(value) =>
                        onChange({ ...chosen, [e.name]: { ...values, [field.name]: value } })
                      }
                    />
                  ))}
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </fieldset>
  );
}
