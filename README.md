# TraceProof

> **In development.** This repository is being rebuilt as an LLM evaluation and observability
> platform. See [PROGRESS.md](PROGRESS.md) for what works today. The instructions below are for
> the original replay tool, which now lives in `legacy/`: run its commands from that folder.

Compare two sets of assistant responses against the same expectations. Start by opening **demo/index.html** in a browser. Select a status or search for a question, then expand a row to see the expected answer, both traces and the failed checks.

## Run locally

Python 3.10 or later is sufficient. Run the following commands from the folder containing this README. The project needs no network connection, API key or third-party packages.

~~~console
python -m unittest -v
python traceproof.py
~~~

Open **report/index.html**. Every run adds a comparison to **report/runs.sqlite** and rewrites the latest HTML, JSON and JUnit XML reports. The HTML contains the data it needs and works offline.

The example uses **12 fictional questions** about complaints and document access. The scripted baseline passes nine and the candidate passes eight. Comparing the totals alone hides changes. F04 produced an answer without sufficient evidence, F05 lost a citation and D05 selected the wrong tool. The candidate fixed F01 and D01. F06 stayed incorrect. All timing, token and price values in the example are simulated. No live model has been measured.

## Reproduce the regression gate

~~~console
python traceproof.py --fail-on-regression
python traceproof.py --candidate examples/baseline.jsonl --fail-on-regression
~~~

The first command exits with status 1 because the fixture includes three newly broken cases. The second exits with status 0 because the two files are identical. Input errors return 2. A pre-existing failure is recorded in the report but does not trigger the regression gate. The included CI workflow runs the tests and a clean self-comparison.

## Evaluate your own assistant

1. Write one JSON object per line, in UTF-8, with the fields in **examples/cases.jsonl**. Use a unique ID for every question. Provide the expected answer, tool and list of source IDs. Use the literal answer `ABSTAIN` for a required refusal and `none` for no tool.
2. Collect two independent runs on the same questions. Make each trace match the structure of **examples/baseline.jsonl**. The four usage fields can be null when the provider does not expose them. Unknown usage is never counted as zero.
3. Save your runs outside the examples directory. Compare them with a version label.

~~~console
python traceproof.py --cases cases.jsonl --baseline run_a.jsonl --candidate run_b.jsonl --label "prompt 03 vs 04" --out evaluation --fail-on-regression
~~~

A small adapter can record the elapsed time around an existing Python call. Have the adapter return an object with the answer string, tool name, sources and any known usage. The example below uses a stub. Replace its body with a call to your application, keeping the expected answers out of the request.

~~~python
import json
from traceproof import read_file, record

def ask(question):
    return {"answer": "ABSTAIN", "tool": "none", "sources": []}

cases = read_file("examples/cases.jsonl")
with open("run_a.jsonl", "w", encoding="utf-8") as out:
    for case in cases.values():
        result = record(case, ask, case["question"])
        out.write(json.dumps(result) + "\n")
~~~

The adapter records the exception type if a call fails. Answers are compared after trimming outer whitespace and folding case. Citations are exact sets of expected source IDs. These checks cannot tell whether a source entails a claim or whether a paraphrase is correct. Use constrained answers or add a domain-specific grader before evaluating free-form text.

## Inspect a run

~~~sql
SELECT comparison, case_id, failures_json
FROM traces
WHERE version = 'candidate' AND status = 'regression'
ORDER BY comparison DESC, case_id;
~~~

The local reports and database store full questions and answers. Use redacted data, keep reports private and do not commit credentials or sensitive traces.

## Suggested two-day extension

- **Day 1** Connect the adapter to a model or your existing document assistant. Write a small manually checked set of questions and expected evidence IDs. Freeze the cases before comparing prompts.
- **Day 2** Change one part of the prompt or retrieval strategy. Run both versions, review the failures and write up one concrete example where the result changed. Report the number of questions and repeat runs alongside any measured result.
