"""Writes the reference pages in docs/reference from the code.

    uv run python scripts/export_docs.py

With --check it changes nothing and fails when a page is out of date.
"""

from __future__ import annotations

import argparse
import inspect
import json
from itertools import groupby
from pathlib import Path

from pydantic_core import PydanticUndefined
from sqlalchemy.dialects import postgresql

from traceproof_database.models import Base
from traceproof_evaluators.registry import available

ROOT = Path(__file__).parents[1]
OUT = ROOT / "docs" / "reference"
NOTE = "<!-- Written by scripts/export_docs.py. Do not edit. -->\n"
CATEGORIES = {
    "deterministic": "Rules. Free, fast and repeatable.",
    "rag": "Retrieval and citations. Most need the ids of the relevant sources on the case.",
    "agent": "How an agent uses its tools.",
    "semantic": "Embedding similarity. Needs an embedding provider; `offline` hashes words.",
    "judge": "A language model grades against a rubric. Read the limits in "
    "[evaluation methodology](../evaluation-methodology.md) first.",
}


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", r"\|")


def evaluators() -> str:
    kinds = available().values()
    lines = [NOTE, "# Evaluators\n"]
    lines.append(f"{len(kinds)} evaluators. Every score is between 0 and 1, and higher is better.")
    lines.append("A case passes when the score reaches the threshold. An evaluator whose input is")
    lines.append("missing reports `UNAVAILABLE`, never 0.\n")
    for category, about in CATEGORIES.items():
        lines += [f"## {category.capitalize()}\n", about + "\n"]
        lines += [
            "| Name | Version | Threshold | What it measures | Options |",
            "|---|---|---|---|---|",
        ]
        for kind in (k for k in kinds if k.category == category):
            options = []
            for name, field in kind.model_fields.items():
                if name == "threshold":
                    continue
                required = field.default is PydanticUndefined and field.default_factory is None
                options.append(f"`{name}`" + (" (required)" if required else ""))
            lines.append(
                f"| `{kind.name}` | {kind.version} | {kind.model_fields['threshold'].default:g} "
                f"| {_cell(inspect.getdoc(kind) or '')} | {', '.join(options) or 'none'} |"
            )
        lines.append("")
    return "\n".join(lines)


def schema() -> str:
    tables = Base.metadata.sorted_tables
    lines = [NOTE, "# Database schema\n"]
    lines.append(f"{len(tables)} tables. The reasons behind them are in")
    lines.append("[database design](../database-design.md). To keep the diagram readable it leaves")
    lines.append("out the direct link that every project-owned table has to `projects`.\n")
    lines += ["```mermaid", "erDiagram"]
    for table in tables:
        for key in sorted(table.foreign_key_constraints, key=lambda k: tuple(k.column_keys)):
            columns = [c.name for c in key.columns]
            parent = key.elements[0].column.table.name
            if columns == ["project_id"] and len(table.foreign_key_constraints) > 1:
                continue
            optional = any(c.nullable for c in key.columns)
            lines.append(
                f"    {parent} {'|o' if optional else '||'}--o{{ {table.name} : {columns[-1]}"
            )
    lines += ["```\n"]
    for table in tables:
        lines += [f"## {table.name}\n", "| Column | Type | Null |", "|---|---|---|"]
        for column in table.columns:
            kind = _cell(column.type.compile(postgresql.dialect()))
            lines.append(f"| `{column.name}` | {kind} | {'yes' if column.nullable else 'no'} |")
        lines.append("")
    return "\n".join(lines)


def http_api() -> str:
    spec = json.loads((ROOT / "apps" / "web" / "openapi.json").read_text("utf-8"))
    routes = [
        (operation.get("tags", ["Health"])[0], method.upper(), path, operation.get("summary", ""))
        for path, operations in spec["paths"].items()
        for method, operation in operations.items()
        if method in {"get", "post", "put", "patch", "delete"}
    ]
    lines = [NOTE, "# HTTP API\n"]
    lines.append("A running server shows every field at `/docs`. The full OpenAPI schema is in")
    lines.append("[apps/web/openapi.json](../../apps/web/openapi.json). How to call the API is in")
    lines.append("[the API guide](../api.md).\n")
    for tag, group in groupby(sorted(routes, key=lambda r: r[0]), key=lambda r: r[0]):
        lines += [f"## {tag}\n", "| Method | Path | |", "|---|---|---|"]
        lines += [
            f"| {method} | `{path}` | {_cell(summary)} |" for _, method, path, summary in group
        ]
        lines.append("")
    return "\n".join(lines)


PAGES = {"evaluators.md": evaluators, "schema.md": schema, "http-api.md": http_api}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check
    stale = []
    OUT.mkdir(parents=True, exist_ok=True)
    for name, page in PAGES.items():
        path, text = OUT / name, page()
        if check:
            if not path.exists() or path.read_text("utf-8") != text:
                stale.append(name)
        else:
            path.write_text(text, encoding="utf-8", newline="\n")
    if stale:
        print(f"Out of date: {', '.join(stale)}. Run scripts/export_docs.py.")
    return bool(stale)


if __name__ == "__main__":
    raise SystemExit(main())
