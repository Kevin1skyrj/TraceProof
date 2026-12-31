<!-- Written by scripts/export_docs.py. Do not edit. -->

# Evaluators

37 evaluators. Every score is between 0 and 1, and higher is better.
A case passes when the score reaches the threshold. An evaluator whose input is
missing reports `UNAVAILABLE`, never 0.

## Deterministic

Rules. Free, fast and repeatable.

| Name | Version | Threshold | What it measures | Options |
|---|---|---|---|---|
| `citation_ids` | 1 | 1 | F1 between cited and expected source ids, ignoring order and repeats. | none |
| `contains` | 1 | 1 | Fraction of required substrings found. Falls back to the reference answer. | `substrings` |
| `exact_match` | 1 | 1 | 1 when the output equals the reference answer character for character, else 0. | none |
| `json_schema` | 1 | 1 | Validates against the configured schema, or the one attached to the case. | `allow_code_fence`, `json_schema` |
| `json_valid` | 1 | 1 | 1 when the whole output parses as JSON, else 0. | `allow_code_fence` |
| `normalized_match` | 1 | 1 | Equality with the reference answer, ignoring case, character width and spacing. | none |
| `numeric_tolerance` | 1 | 1 | Compares one number in the output with the reference. By default the output must contain exactly one number. Guessing which of several numbers is the answer would let a wrong answer pass. | `absolute`, `relative`, `position` |
| `refusal` | 1 | 1 | 1 when the application declined exactly when it should have, else 0. | none |
| `regex_match` | 2 | 1 | 1 when the pattern occurs in the output, or matches all of it if `full` is set. Patterns use RE2 syntax, which has no lookaround and no backreferences. | `pattern` (required), `full` |
| `required_fields` | 1 | 1 | Fraction of required keys present and not null. Use dots for nested keys. | `allow_code_fence`, `fields` (required) |
| `tool_arguments` | 1 | 1 | Fraction of expected calls made with exactly the expected arguments. | none |
| `tool_selection` | 1 | 1 | F1 between called and expected tool names, counting repeats and ignoring order. | none |

## Rag

Retrieval and citations. Most need the ids of the relevant sources on the case.

| Name | Version | Threshold | What it measures | Options |
|---|---|---|---|---|
| `citation_validity` | 1 | 1 | Fraction of cited ids that were actually retrieved. Detects invented citations. | none |
| `context_precision` | 1 | 1 | Mean of precision@i over the ranks i that hold a relevant source. Rewards placing relevant sources first. It ignores relevant sources that were never retrieved, so read it together with context recall. | none |
| `context_recall` | 1 | 1 | \|R ∩ D\| / \|R\|, over everything retrieved. | none |
| `evidence_coverage` | 1 | 1 | Fraction of relevant sources that were both retrieved and cited. | none |
| `precision_at_k` | 1 | 1 | \|R ∩ D[:k]\| / k. Returning fewer than k results lowers the score. | `k` |
| `recall_at_k` | 1 | 1 | \|R ∩ D[:k]\| / \|R\| | `k` |
| `reciprocal_rank` | 1 | 1 | 1 / rank of the first relevant source, or 0. Its dataset average is the MRR. | none |
| `retrieval_relevance` | 1 | 0.3 | Mean cosine between the query and each retrieved text. Needs no labels. | `provider` (required), `model` (required) |

## Agent

How an agent uses its tools.

| Name | Version | Threshold | What it measures | Options |
|---|---|---|---|---|
| `error_recovery` | 1 | 1 | Fraction of failed calls followed later by a successful call to the same tool. Switching to a different tool is not credited, because rules alone cannot tell whether the other tool served the same purpose. | none |
| `step_count` | 1 | 1 | min(1, max_steps / steps), where a step is one tool call. | `max_steps` (required) |
| `tool_execution_success` | 1 | 1 | Fraction of tool calls that returned without an error. | none |
| `tool_sequence` | 1 | 1 | Longest common subsequence of tool names, over the length of the longer sequence. | none |
| `unnecessary_tool_calls` | 1 | 1 | 1 - (calls beyond the expected ones) / (all calls). | none |

## Semantic

Embedding similarity. Needs an embedding provider; `offline` hashes words.

| Name | Version | Threshold | What it measures | Options |
|---|---|---|---|---|
| `answer_relevance` | 1 | 0.5 | cosine(output, query). Shows whether the answer is on topic, not whether it is right. | `provider` (required), `model` (required) |
| `embedding_similarity` | 1 | 0.8 | cosine(output, reference) | `provider` (required), `model` (required) |
| `semantic_agreement` | 1 | 0.8 | Sentence-level F1. P is the mean, over output sentences, of the best similarity to any reference sentence. R is the same from the reference side. The score is 2PR / (P + R). Unlike a single cosine, it drops when the output leaves out or adds a sentence. | `provider` (required), `model` (required) |

## Judge

A language model grades against a rubric. Read the limits in [evaluation methodology](../evaluation-methodology.md) first.

| Name | Version | Threshold | What it measures | Options |
|---|---|---|---|---|
| `answer_correctness` | 1 | 0.75 | Whether the output agrees with the reference answer. | `provider` (required), `model` (required), `temperature`, `max_output_tokens`, `max_attempts` |
| `citation_support` | 1 | 0.75 | supported claims / all claims, among claims that cite a source. | `provider` (required), `model` (required), `temperature`, `max_output_tokens`, `max_attempts` |
| `completeness` | 1 | 0.75 | Whether every part of the question is answered. | `provider` (required), `model` (required), `temperature`, `max_output_tokens`, `max_attempts` |
| `faithfulness` | 1 | 0.75 | Whether the output distorts its sources. Silence in a source is not penalised. | `provider` (required), `model` (required), `temperature`, `max_output_tokens`, `max_attempts` |
| `groundedness` | 1 | 0.75 | supported claims / all claims, against the retrieved context only. | `provider` (required), `model` (required), `temperature`, `max_output_tokens`, `max_attempts` |
| `instruction_following` | 1 | 0.75 | Whether the output obeys the instructions in the query. | `provider` (required), `model` (required), `temperature`, `max_output_tokens`, `max_attempts` |
| `relevance` | 1 | 0.75 | Whether the output addresses the question that was asked. | `provider` (required), `model` (required), `temperature`, `max_output_tokens`, `max_attempts` |
| `task_completion` | 1 | 0.75 | Whether the task was finished, judging by the output and tool results. | `provider` (required), `model` (required), `temperature`, `max_output_tokens`, `max_attempts` |
| `unsupported_claims` | 1 | 1 | Passes only when every claim is supported by some part of the material. | `provider` (required), `model` (required), `temperature`, `max_output_tokens`, `max_attempts` |
