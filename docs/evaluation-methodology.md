# Evaluation methodology

## From a case to a decision

1. A **case** has a query, optional context and optional expectations: an answer, sources, tool
   calls, or that the application should decline.
2. The application answers. Its output, retrieved sources, tool calls, latency and usage are kept.
3. Each **evaluator** gives one result: score, pass or fail, explanation, evidence, threshold,
   duration and version.
4. A case **passes** when every measured evaluator passes.
5. Two runs are **compared** case by case, and **gates** decide.

The [evaluator reference](reference/evaluators.md) has the definition of all 37.

## Four outcomes, not two

| Outcome | Meaning | Counts in the mean |
|---|---|---|
| `PASSED`, `FAILED` | Measured | yes |
| `UNAVAILABLE` | The metric is undefined here, usually because no ground truth exists | no |
| `ERROR` | The evaluator or provider broke | no, but `max_evaluator_errors` can gate it |

Treating a missing label as 0 punishes honest data sets. Treating it as 1 hides gaps. Reports
therefore show how many cases each mean rests on. In expectations, "not labelled" and "none
expected" are different values, because the second one can be checked.

## Formulas that are easy to get wrong

`R` is the set of relevant sources and `D` the ranked list that was retrieved.

| Metric | Formula |
|---|---|
| Recall@k | `|R ∩ D[:k]| / |R|` |
| Precision@k | `|R ∩ D[:k]| / k`, even when fewer than k were returned |
| Context precision | Mean of precision@i over the ranks i that hold a relevant source |
| Reciprocal rank | `1 / rank` of the first relevant source, or 0 |
| Tool selection | F1 over names as a multiset, so calling a tool twice counts twice |
| Tool sequence | Longest common subsequence over the longer length |
| Groundedness | Supported claims / all claims |

The tests compare each one with values worked out by hand.

## Comparing runs

A case that passed and now fails is a regression, and the reverse is a fix. A comparison is refused
when the dataset content, the covered cases or an evaluator's version or configuration differ.
Otherwise a changed ruler would look like a changed application.

The number of regressions is a better gate than the mean. In the original example data the candidate
passes one case fewer, but that hides three regressions and two fixes.

## Gates

```yaml
evaluation:
  dataset: cases.jsonl
  evaluators:
    - refusal
    - {name: recall_at_k, config: {k: 4}}
  thresholds:
    refusal: 0.95              # mean score of an evaluator
    max_regressions: 0         # needs a baseline
    max_evaluator_errors: 0
    max_latency_ms: 2000       # P95
    max_cost_usd: 0.01         # mean per request
  prices:                      # USD per million tokens, yours to fill in
    openai/your-model: {input: 0, output: 0}
```

Gates fail closed. A metric that was never measured fails its gate, so a misspelled name or a
provider outage cannot let a release through.

## Judges

A judge is a language model that grades against a rubric. It is the only automatic way to check
some properties, and it is an instrument with errors of its own.

**What is done about it**

- Rubrics have versions, and a test fails when a text changes without a new version.
- The reply must match a JSON schema. An unusable reply is asked for again, then is an `ERROR`.
- For claim-based rubrics the score is computed from the lists of claims. Models often report a
  number that contradicts their own lists.
- Each quote is looked up in the material and marked as verified or not.
- Tokens and estimated cost of the judge are recorded, failed attempts included.
- The material is sent as JSON, separate from the instructions, and is declared untrusted. This
  makes injected instructions harder to follow. It cannot make them impossible.

**What remains**

- Judges tend to prefer long and confident answers, and answers of their own model family.
- A new model version can change scores without a change in this repository.
- Scores are ordinal. The step from 0.5 to 0.75 is not the same amount as from 0.75 to 1.

Therefore no gate in this repository rests on a judge alone.

### Calibrate before you trust one

```bash
uv run python scripts/calibrate_judge.py
uv run python scripts/calibrate_judge.py --provider anthropic --model <model> --yes   # costs money
```

This judges 24 hand-labelled cases several times and reports self-consistency, agreement with the
labels, Cohen's kappa, and which cases it got wrong. For the offline judge the agreement is 0.62 and
kappa 0.25 ([details](benchmarks/results.md)). No hosted judge has been calibrated. The labels come
from one person, so agreement between people is unknown.

In the dashboard, reviewers can label traces by hand. Where people and evaluators disagree, look at
the case before trusting either.

## Datasets

`datasets/benchmarks/traceproof-100.jsonl` has 100 synthetic cases in six categories: factual
questions, citations, tool calls, structured output, abstention and multi-step tasks. 69 are for
development and 31 are held out. Tune on `dev` only, and look at `held_out` to confirm. Similar
questions are kept in the same split, and `traceproof datasets check` looks for leaks.

The benchmark was written for this repository. It says nothing about how a model does on real
customers.

## Statistics to keep in mind

With 31 held-out cases, one case is 3.2 points. A difference of a few cases can be chance, which is
why the reports list cases instead of claiming significance. Significance tests are not
implemented.
