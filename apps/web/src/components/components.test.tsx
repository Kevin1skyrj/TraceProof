import type { UseQueryResult } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { ApiFailure } from "@/lib/api";
import type { Span } from "@/lib/spans";
import { Confirm } from "./confirm";
import { type Columns, DataTable, Pager } from "./data-table";
import { type Chosen, EvaluatorPicker } from "./evaluator-picker";
import { GateEditor, type Gates, readGates } from "./gate-editor";
import { JsonView } from "./json-view";
import { Loaded } from "./loaded";
import { Button } from "./ui/controls";
import { Waterfall } from "./waterfall";

describe("Loaded", () => {
  const query = (state: object) =>
    ({ data: undefined, error: null, isPlaceholderData: false, ...state }) as UseQueryResult<
      string,
      Error
    >;
  it("shows loading, then content", () => {
    const { rerender } = render(<Loaded query={query({})}>{(d) => d}</Loaded>);
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
    rerender(<Loaded query={query({ data: "ready" })}>{(d) => d}</Loaded>);
    expect(screen.getByText("ready")).toBeVisible();
  });
  it("offers a retry and the request id after a failure", async () => {
    const refetch = vi.fn();
    const error = new ApiFailure(500, "internal", "Something broke", "req-1");
    render(<Loaded query={query({ error, refetch })}>{(d) => d}</Loaded>);
    expect(screen.getByRole("alert")).toHaveTextContent("Something broke");
    expect(screen.getByText("Request req-1")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalledOnce();
  });
});

describe("DataTable", () => {
  const columns: Columns<{ name: string; calls: number }> = [
    { header: "Name", accessorKey: "name" },
    { header: "Calls", accessorKey: "calls", meta: { number: true } },
  ];
  const rows = [
    { name: "a", calls: 2 },
    { name: "b", calls: 10 },
  ];
  const names = () =>
    screen
      .getAllByRole("row")
      .slice(1)
      .map((r) => within(r).getAllByRole("cell")[0]?.textContent);
  it("sorts numbers as numbers and says so", async () => {
    render(
      <DataTable
        label="Models"
        sortable
        rows={rows}
        columns={columns}
        rowKey={(r) => r.name}
        empty="none"
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Calls" }));
    expect(names()).toEqual(["b", "a"]);
    expect(screen.getByRole("columnheader", { name: "Calls" })).toHaveAttribute(
      "aria-sort",
      "descending",
    );
  });
  it("replaces an empty table with an explanation", () => {
    render(
      <DataTable
        label="Models"
        rows={[]}
        columns={columns}
        rowKey={(r) => r.name}
        empty="Nothing here"
      />,
    );
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText("Nothing here")).toBeVisible();
  });
});

it("Pager stops at both ends", async () => {
  const onChange = vi.fn();
  const { rerender } = render(<Pager offset={0} limit={50} total={60} onChange={onChange} />);
  expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
  await userEvent.click(screen.getByRole("button", { name: "Next page" }));
  expect(onChange).toHaveBeenCalledWith(50);
  rerender(<Pager offset={50} limit={50} total={60} onChange={onChange} />);
  expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
  expect(screen.getByText("51–60 of 60")).toBeVisible();
});

it("JsonView renders untrusted text as text", () => {
  const { container } = render(
    <JsonView title="Output" value={{ html: "<img src=x onerror=alert(1)>" }} />,
  );
  expect(container.querySelector("img")).toBeNull();
  expect(screen.getByText(/onerror/)).toBeVisible();
});

it("Waterfall collapses and selects by keyboard", async () => {
  const base = { kind: "chain", status: "ok", started_at: "2026-01-01T00:00:00Z", latency_ms: 5 };
  const spans = [
    { ...base, id: "1", external_id: "root", parent_external_id: null, name: "answer" },
    {
      ...base,
      id: "2",
      external_id: "child",
      parent_external_id: "root",
      name: "search",
      status: "error",
    },
  ] as unknown as Span[];
  const onSelect = vi.fn();
  render(<Waterfall spans={spans} selected="root" onSelect={onSelect} />);
  expect(screen.getByLabelText("Failed")).toBeVisible();
  screen.getByRole("button", { name: /search/ }).focus();
  await userEvent.keyboard("{Enter}");
  expect(onSelect).toHaveBeenCalledWith("child");
  await userEvent.click(screen.getByRole("button", { name: "Collapse answer" }));
  expect(screen.queryByText("search")).toBeNull();
});

it("Confirm acts only after the second click", async () => {
  const onConfirm = vi.fn().mockResolvedValue(undefined);
  render(
    <Confirm
      title="Delete it?"
      description="For good."
      action="Delete"
      onConfirm={onConfirm}
      trigger={<Button>Remove</Button>}
    />,
  );
  await userEvent.click(screen.getByRole("button", { name: "Remove" }));
  expect(onConfirm).not.toHaveBeenCalled();
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
  expect(onConfirm).toHaveBeenCalledOnce();
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("EvaluatorPicker asks for the settings of chosen evaluators only", async () => {
  const seen: Chosen[] = [];
  function Form() {
    const [chosen, setChosen] = useState<Chosen>({});
    seen.push(chosen);
    const evaluator = {
      name: "regex_match",
      version: "1",
      category: "deterministic",
      description: "Matches a pattern.",
      calls_model: false,
      first_used_at: null,
      config_schema: { required: ["pattern"], properties: { pattern: { type: "string" } } },
    } as const;
    return <EvaluatorPicker evaluators={[evaluator]} chosen={chosen} onChange={setChosen} />;
  }
  render(<Form />);
  expect(screen.queryByLabelText("pattern")).toBeNull();
  await userEvent.click(screen.getByRole("checkbox", { name: /regex_match/ }));
  await userEvent.type(screen.getByLabelText("pattern"), "a+");
  expect(seen.at(-1)).toEqual({ regex_match: { pattern: "a+" } });
  await userEvent.click(screen.getByRole("checkbox", { name: /regex_match/ }));
  expect(seen.at(-1)).toEqual({});
});

it("GateEditor offers each gate once", async () => {
  let gates: Gates = [];
  function Form() {
    const [value, setValue] = useState<Gates>([{ name: "max_regressions", limit: "0" }]);
    gates = value;
    return <GateEditor gates={value} evaluators={["exact_match"]} onChange={setValue} />;
  }
  render(<Form />);
  await userEvent.click(screen.getByRole("button", { name: "Add gate" }));
  const second = screen.getAllByRole("combobox", { name: "Gate" })[1]!;
  expect(within(second).queryByRole("option", { name: /Newly failing/ })).toBeNull();
  await userEvent.selectOptions(second, "exact_match");
  await userEvent.type(screen.getByRole("spinbutton", { name: /exact_match/ }), "0.9");
  expect(readGates(gates)).toEqual({ max_regressions: 0, exact_match: 0.9 });
});
