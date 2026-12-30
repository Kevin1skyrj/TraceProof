"""Renders a comparison as JSON, JUnit XML, Markdown and a self-contained HTML page."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from html import escape
from pathlib import Path

from traceproof_core.evaluation import Outcome
from traceproof_core.gates import GateResult
from traceproof_core.runs import CaseRun, Change, Comparison

# Characters that XML 1.0 forbids even when escaped.
_NOT_XML = re.compile("[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_MARKDOWN = re.compile(r"([\\`*_{}\[\]<>#|~!@])")
LABELS = {
    Change.REGRESSION: "Regressions",
    Change.FAILING: "Still failing",
    Change.FIXED: "Fixed",
    Change.UNDECIDED: "Undecided",
    Change.PASSING: "Passing",
}


def number(value: float | None, unit: str = "", digits: int = 3) -> str:
    if value is None:
        return "unknown"
    text = f"{value:,.{digits}f}".rstrip("0").rstrip(".") if digits else f"{value:,.0f}"
    return f"${text}" if unit == "$" else text + unit


def _problems(case: CaseRun) -> list[str]:
    failed = [
        f"{r.evaluator}: {r.explanation}"
        for r in case.results
        if r.outcome in (Outcome.FAILED, Outcome.ERROR)
    ]
    return ([f"application error: {case.error}"] if case.error else []) + failed


def _metric_rows(c: Comparison) -> list[tuple[str, str, str]]:
    a, b = c.baseline_summary, c.candidate_summary
    rows = [
        ("Cases passed", f"{a.passed} of {a.cases}", f"{b.passed} of {b.cases}"),
        ("Cases undecided", str(a.undecided), str(b.undecided)),
        ("P50 latency", number(a.latency_p50_ms, " ms", 1), number(b.latency_p50_ms, " ms", 1)),
        ("P95 latency", number(a.latency_p95_ms, " ms", 1), number(b.latency_p95_ms, " ms", 1)),
        ("Total cost", number(a.total_cost_usd, "$", 6), number(b.total_cost_usd, "$", 6)),
        ("Input tokens", number(a.total_input_tokens, "", 0), number(b.total_input_tokens, "", 0)),
        (
            "Output tokens",
            number(a.total_output_tokens, "", 0),
            number(b.total_output_tokens, "", 0),
        ),
    ]
    for name in sorted(a.evaluators.keys() | b.evaluators.keys()):
        cells = []
        for summary in (a, b):
            e = summary.evaluators[name]
            measured = e.passed + e.failed
            text = f"{number(e.mean_score)} ({e.passed} of {measured} passed"
            cells.append(text + (f", {e.errors} errors)" if e.errors else ")"))
        rows.append((name, cells[0], cells[1]))
    return rows


def to_json(comparison: Comparison, gates: list[GateResult]) -> str:
    payload = {
        "schema_version": 1,
        "passed": all(g.passed for g in gates),
        "counts": {change.value: comparison.count(change) for change in Change},
        "lost_measurements": comparison.lost_measurements,
        "gates": [g.model_dump() for g in gates],
        "comparison": comparison.model_dump(mode="json"),
    }
    return json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False)


def to_junit(comparison: Comparison, gates: list[GateResult]) -> str:
    def text(value: str) -> str:
        return _NOT_XML.sub("\ufffd", value)

    root = ET.Element("testsuites", name="TraceProof")
    suite = ET.SubElement(
        root,
        "testsuite",
        name="regressions",
        tests=str(len(comparison.cases)),
        failures=str(comparison.count(Change.REGRESSION)),
    )
    for case in comparison.cases:
        element = ET.SubElement(
            suite, "testcase", classname=text(case.category), name=text(case.example_id)
        )
        problems = text("\n".join(_problems(case.candidate)))
        if case.change is Change.REGRESSION:
            failure = ET.SubElement(element, "failure", message="Passed before, fails now")
            failure.text = problems
        elif case.change is Change.UNDECIDED:
            ET.SubElement(element, "skipped", message="Not measured in both runs")
        elif case.change is Change.FAILING:
            ET.SubElement(element, "system-out").text = "Not a new failure.\n" + problems
    failed = sum(not g.passed for g in gates)
    suite = ET.SubElement(
        root, "testsuite", name="quality gates", tests=str(len(gates)), failures=str(failed)
    )
    for gate in gates:
        element = ET.SubElement(suite, "testcase", classname="gate", name=text(gate.name))
        if not gate.passed:
            ET.SubElement(element, "failure", message=text(gate.detail))
    return ET.tostring(root, encoding="unicode", xml_declaration=True)


def to_markdown(comparison: Comparison, gates: list[GateResult], limit: int = 20) -> str:
    """Suitable for a pull request comment. Values are escaped, so data cannot add markup."""

    def cell(value: str, width: int = 160) -> str:
        flat = " ".join(value.split())
        short = flat if len(flat) <= width else flat[: width - 1] + "…"
        # A zero-width space after @ prevents mentions of real people.
        return _MARKDOWN.sub(r"\\\1", short).replace("@", "@\u200b")

    c = comparison
    verdict = "passed" if all(g.passed for g in gates) else "failed"
    out = [
        f"## TraceProof: quality gates {verdict}" if gates else "## TraceProof comparison",
        "",
        f"{cell(c.baseline.name)} → {cell(c.candidate.name)} on {cell(c.baseline.dataset)}. "
        f"Source: {cell(c.candidate.source)}.",
        "",
        ", ".join(f"{c.count(change)} {LABELS[change].lower()}" for change in Change) + ".",
    ]
    if c.lost_measurements:
        out += ["", f"{c.lost_measurements} measurements exist only in the baseline."]
    if gates:
        out += ["", "| Gate | Result | Detail |", "|---|---|---|"]
        out += [
            f"| {cell(g.name)} | {'pass' if g.passed else '**fail**'} | {cell(g.detail)} |"
            for g in gates
        ]
    out += ["", "| Metric | Baseline | Candidate |", "|---|---|---|"]
    out += [f"| {cell(name)} | {cell(a)} | {cell(b)} |" for name, a, b in _metric_rows(c)]
    regressions = [x for x in c.cases if x.change is Change.REGRESSION]
    if regressions:
        out += ["", "### Regressions", "", "| Case | Query | Problem |", "|---|---|---|"]
        out += [
            f"| {cell(x.example_id)} | {cell(x.query, 80)} "
            f"| {cell('; '.join(_problems(x.candidate)))} |"
            for x in regressions[:limit]
        ]
        if len(regressions) > limit:
            out += ["", f"{len(regressions) - limit} more are in the full report."]
    return "\n".join(out) + "\n"


_STYLE = """
:root{color-scheme:light dark;--line:#8884;--bad:#b3261e;--good:#1b7f4d}
@media(prefers-color-scheme:dark){:root{--bad:#ff8a80;--good:#6fd39b}}
body{font:15px/1.5 system-ui,sans-serif;max-width:1100px;margin:0 auto;padding:24px 16px}
table{border-collapse:collapse;width:100%;margin:12px 0 28px}
th,td{text-align:left;padding:6px 10px;border-bottom:1px solid var(--line);vertical-align:top}
.bad{color:var(--bad)}.good{color:var(--good)}
details{border-bottom:1px solid var(--line);padding:8px 0}summary{cursor:pointer}
.pair{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px}
"""


def to_html(comparison: Comparison, gates: list[GateResult]) -> str:
    """No scripts, and every value is escaped, so untrusted output cannot run."""
    c = comparison

    def table(head: tuple[str, ...], rows: Sequence[tuple[str, ...]]) -> str:
        top = "".join(f"<th>{escape(h)}</th>" for h in head)
        body = "".join("<tr>" + "".join(f"<td>{v}</td>" for v in row) + "</tr>" for row in rows)
        return f"<table><thead><tr>{top}</tr></thead><tbody>{body}</tbody></table>"

    def side(title: str, case: CaseRun) -> str:
        problems = "".join(f'<li class="bad">{escape(p)}</li>' for p in _problems(case))
        usage = f"{number(case.latency_ms, ' ms', 1)}, {number(case.cost_usd, '$', 6)}"
        return (
            f"<div><strong>{title}</strong><pre>{escape(case.output)}</pre>"
            f"<small>{escape(usage)}</small><ul>{problems}</ul></div>"
        )

    parts = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        '<meta http-equiv="Content-Security-Policy" '
        "content=\"default-src 'none'; style-src 'unsafe-inline'\">",
        f"<title>TraceProof comparison</title><style>{_STYLE}</style></head><body>",
        "<h1>Run comparison</h1>",
        f"<p>{escape(c.baseline.name)} → {escape(c.candidate.name)} on "
        f"{escape(c.baseline.dataset)}. Source: {escape(c.candidate.source)}.</p>",
    ]
    if gates:
        rows = [
            (
                escape(g.name),
                '<span class="good">pass</span>' if g.passed else '<span class="bad">fail</span>',
                escape(g.detail),
            )
            for g in gates
        ]
        parts += ["<h2>Quality gates</h2>", table(("Gate", "Result", "Detail"), rows)]
    metrics = [(escape(n), escape(a), escape(b)) for n, a, b in _metric_rows(c)]
    parts += ["<h2>Metrics</h2>", table(("Metric", "Baseline", "Candidate"), metrics)]
    for change in Change:
        cases = [x for x in c.cases if x.change is change]
        if not cases:
            continue
        parts.append(f"<h2>{LABELS[change]} ({len(cases)})</h2>")
        parts += [
            f"<details{' open' if change is Change.REGRESSION else ''}>"
            f"<summary><code>{escape(x.example_id)}</code> {escape(x.query)}</summary>"
            f'<div class="pair">{side("Baseline", x.baseline)}{side("Candidate", x.candidate)}'
            "</div></details>"
            for x in cases
        ]
    return "".join(parts) + "</body></html>"


def write_reports(comparison: Comparison, gates: list[GateResult], directory: Path) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    contents = {
        "report.json": to_json(comparison, gates),
        "junit.xml": to_junit(comparison, gates),
        "summary.md": to_markdown(comparison, gates),
        "report.html": to_html(comparison, gates),
    }
    paths = []
    for name, content in contents.items():
        path = directory / name
        path.write_text(content, encoding="utf-8", errors="replace", newline="\n")
        paths.append(path)
    return paths
