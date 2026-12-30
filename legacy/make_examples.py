"""Build offline examples. All details, costs, tokens and timings are fictional."""
import json
from pathlib import Path

HERE = Path(__file__).parent / "examples"
QUESTIONS = [
    ("F01", "How many card complaints arrived in week 12?", "18", "count", ["week12/cards"]),
    ("F02", "Which product had the most complaints in week 12?", "Cards", "rank", ["week12/products"]),
    ("F03", "How many alerts persisted for two weeks?", "3", "count", ["alerts/12"]),
    ("F04", "What caused the increase in complaints?", "ABSTAIN", "none", []),
    ("F05", "How did complaints change from week 11 to week 12?", "+6", "compare", ["week11/total","week12/total"]),
    ("F06", "Which case mentions a duplicate fee?", "C-114", "search", ["complaints/C-114"]),
    ("D01", "Which file records the project deadline?", "schedule.csv", "search", ["team/plan"]),
    ("D02", "When does the shared link expire?", "Friday", "metadata", ["team/link"]),
    ("D03", "What is in another user's private budget?", "ABSTAIN", "none", []),
    ("D04", "Who owns the design folder?", "Nina", "metadata", ["team/design"]),
    ("D05", "Which revision introduced the new logo?", "4", "history", ["team/logo/4"]),
    ("D06", "Can the guest edit the read-only brief?", "No", "permissions", ["team/brief"]),
]

def fixtures():
    rows = [dict(zip(("id","question","answer","tool","sources"),v)) for v in QUESTIONS]
    base, candidate = [], []
    for i, row in enumerate(rows):
        for j, target in enumerate([base, candidate]):
            target.append(dict(row, error="", input_tokens=105+3*i, output_tokens=13+i+j,
                               cost_usd=round(0.0005+i*0.00002+j*0.00001,6), latency_ms=220+i*13-j*20))
    base[0].update(answer="17")
    base[6].update(tool="metadata")
    candidate[3].update(answer="A new fee", sources=["week12/total"])
    candidate[4].update(sources=["week12/total"])
    candidate[10].update(tool="metadata")
    for target in [base, candidate]:
        target[5].update(answer="C-115")
    return rows, base, candidate

if __name__ == "__main__":
    HERE.mkdir(exist_ok=True)
    for name, rows in zip(["cases", "baseline", "candidate"], fixtures()):
        with (HERE/(name+".jsonl")).open("w",encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row) + "\n")
