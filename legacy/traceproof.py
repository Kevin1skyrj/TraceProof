"""TraceProof: replay structured answers, compare two runs and export regression reports."""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import math
import sqlite3
import statistics
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parent
FIELDS = ("id", "question", "answer", "tool", "sources")
METRICS = ("latency_ms", "input_tokens", "output_tokens", "cost_usd")


def validate(row, trace=False):
    if not isinstance(row, dict):
        raise ValueError("Each record must be an object")
    strings = FIELDS[:-1] + (("error",) if trace else ())
    for key in strings:
        if not isinstance(row.get(key), str) or (key != "error" and not row[key].strip()):
            raise ValueError("Expected a string for " + key)
    vals = row.get("sources")
    if not isinstance(vals, list) or not all(isinstance(v, str) and v for v in vals):
        raise ValueError("Expected a list of source IDs")
    if len(vals) != len(set(vals)):
        raise ValueError("Duplicate citations")
    if trace:
        for key in METRICS:
            val = row.get(key)
            if val is None and key in row:
                continue
            if type(val) not in (int, float) or not math.isfinite(val) or val < 0:
                raise ValueError("Expected nonnegative number or null for " + key)
            if key.endswith("tokens") and type(val) != int:
                raise ValueError("Expected integer token counts")
    return row


def record(case, call, *args, **kwargs):
    """Wrap an endpoint adapter. Supply structured answers and optional usage fields."""
    started = perf_counter_ns()
    try:
        output = call(*args, **kwargs)
        if not isinstance(output, dict):
            raise TypeError("adapter")
        data = {k: output[k] for k in ("tool", "sources", "answer")}
        data.update({k: output.get(k) for k in METRICS[1:]})
        data["error"] = ""
    except Exception as exc:
        # Never write exception messages, environment variables or credentials to the log.
        data = dict(tool="none", sources=[], answer="ERROR", error=type(exc).__name__,
                    input_tokens=None, output_tokens=None, cost_usd=None)
    data.update(id=case["id"], question=case["question"],
                latency_ms=round((perf_counter_ns() - started) / 1_000_000, 4))
    return validate(data, True)


def read_file(path, trace=False):
    rows = {}
    with Path(path).open(encoding="utf-8-sig") as source:
        for i, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                row = validate(json.loads(line), trace)
                if row["id"] in rows:
                    raise ValueError("Duplicate case " + row["id"])
                rows[row["id"]] = row
            except ValueError as exc:
                raise ValueError(f"{Path(path).name}, line {i}: {exc}") from exc
    if not rows:
        raise ValueError("Empty input: " + str(path))
    return rows


def grade(case, output):
    if case["id"] != output["id"] or case["question"] != output["question"]:
        raise ValueError("Prompt or ID changed for " + case["id"])
    issues = []
    if output["error"]:
        issues.append("runtime error")
    if case["tool"] != output["tool"]:
        issues.append("tool choice")
    if case["answer"].strip().casefold() != output["answer"].strip().casefold():
        issues.append("refusal" if "ABSTAIN" in (case["answer"], output["answer"]) else "answer")
    expected, got = set(case["sources"]), set(output["sources"])
    if expected - got:
        issues.append("missing citation")
    if got - expected:
        issues.append("unexpected citation")
    return issues


def compare(cases, base, candidate):
    if set(cases) != set(base) or set(cases) != set(candidate):
        raise ValueError("Case IDs must match exactly across both runs and the dataset")
    rows = []
    for key, case in cases.items():
        a, b = base[key], candidate[key]
        before, after = grade(case, a), grade(case, b)
        status = ("failing" if before else "regression") if after else ("fixed" if before else "passing")
        rows.append(dict(id=key, case=case, baseline=a, candidate=b, before=before,
                         after=after, status=status))
    return sorted(rows, key=lambda row: (["regression","failing","fixed","passing"].index(row["status"]),row["id"]))


def stats(rows, which):
    field = "before" if which == "baseline" else "after"
    out = dict(passed=sum(not r[field] for r in rows), total=len(rows))
    for key in METRICS:
        values = [r[which][key] for r in rows]
        agg = statistics.median if key == "latency_ms" else sum
        out[key] = None if None in values else round(agg(values), 8)
    return out


def report(rows, out, label):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    payload = dict(label=label, baseline=stats(rows, "baseline"), candidate=stats(rows, "candidate"),
                   regressions=sum(r["status"] == "regression" for r in rows),
                   fixed=sum(r["status"] == "fixed" for r in rows), cases=rows)
    raw = json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False)
    (out / "report.json").write_text(raw, encoding="utf-8")
    with closing(sqlite3.connect(out / "runs.sqlite")) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS comparisons(id INTEGER PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP, label TEXT)")
        db.execute("""CREATE TABLE IF NOT EXISTS traces(
                      comparison INTEGER, case_id TEXT, version TEXT, status TEXT,
                      trace_json TEXT, failures_json TEXT, PRIMARY KEY(comparison, case_id, version))""")
        run_id = db.execute("INSERT INTO comparisons(label) VALUES (?)", (label,)).lastrowid
        for row in rows:
            for version, key in (("baseline", "before"), ("candidate", "after")):
                db.execute("INSERT INTO traces VALUES (?,?,?,?,?,?)",
                    (run_id, row["id"], version, row["status"], json.dumps(row[version]), json.dumps(row[key])))
    suite = ET.Element("testsuite", name="TraceProof regression comparison", tests=str(len(rows)),
                       failures=str(payload["regressions"]), errors="0")
    for row in rows:
        t = ET.SubElement(suite, "testcase", name=row["id"], classname="comparison")
        if row["status"] == "regression":
            ET.SubElement(t, "failure", message=", ".join(row["after"])).text = json.dumps(row["candidate"])
        elif row["after"]:
            ET.SubElement(t, "system-out").text = "Pre-existing failure: " + ", ".join(row["after"])
    ET.ElementTree(suite).write(out / "junit.xml", encoding="utf-8", xml_declaration=True)
    template = (ROOT / "dashboard.html").read_text(encoding="utf-8")
    # Escape the JSON script boundary. The dashboard displays user input only via textContent.
    (out / "index.html").write_text(template.replace("__PAYLOAD__", raw.replace("<", "\\u003c")),
                                   encoding="utf-8")
    return payload


def main(args=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=ROOT / "examples" / "cases.jsonl")
    parser.add_argument("--baseline", type=Path, default=ROOT / "examples" / "baseline.jsonl")
    parser.add_argument("--candidate", type=Path, default=ROOT / "examples" / "candidate.jsonl")
    parser.add_argument("--out", type=Path, default=Path("report"))
    parser.add_argument("--fail-on-regression", action="store_true")
    parser.add_argument("--label", default="")
    opt = parser.parse_args(args)
    try:
        rows = compare(read_file(opt.cases), read_file(opt.baseline, True), read_file(opt.candidate, True))
        demo = all(p.resolve().parent == ROOT / "examples" for p in (opt.cases,opt.baseline,opt.candidate))
        label = opt.label or ("Synthetic replay · simulated usage" if demo else "Local replay")
        summary = report(rows, opt.out, label)
    except (ValueError, OSError, sqlite3.Error) as exc:
        print("Cannot compare:", exc, file=sys.stderr)
        return 2
    print(f"{len(rows)} cases  |  {summary['regressions']} regressions  |  {summary['fixed']} fixed")
    print("Dashboard:", (opt.out / "index.html").resolve())
    return int(opt.fail_on_regression and summary["regressions"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
