# Demo applications

Three small applications that use the SDK. All data is invented. Without configuration they call no
model: rule-based stand-ins answer, so their quality says nothing about a real model.

| Application | Shows | Code |
|---|---|---|
| Customer support assistant | Conversations, prompt versions, declining to answer | [support.py](src/traceproof_examples/support.py) |
| Complaint RAG assistant | Keyword, vector and hybrid retrieval, citations, structured output | [complaints.py](src/traceproof_examples/complaints.py) |
| Tool-calling agent | Tool choice, several steps, recovery from errors. Its tools only read | [agent.py](src/traceproof_examples/agent.py) |

```bash
uv run python -c "from traceproof_examples.support import answer; print(answer('When will my replacement card arrive?')['output'])"
uv run python -c "from traceproof_examples.agent import answer; print(answer('How much did I spend on groceries in March?')['output'])"
```

| Variable | Effect |
|---|---|
| `TRACEPROOF_API_KEY`, `TRACEPROOF_ENDPOINT` | Sends traces to a server |
| `DEMO_PROVIDER`, `DEMO_MODEL` | Calls a real model, which **may cost money**. Needs that provider's key |

## Fill a dashboard

```bash
uv run python -m traceproof_examples.seed --url http://localhost:8000
```

This creates an account and a project with a week of visits to the applications, sessions, feedback,
prompt versions, six experiment runs and two comparisons. Start times and durations are simulated.
Everything else is what the applications and evaluators produced.

## A planted regression

[prompt-regression/](prompt-regression) is the smallest useful set-up: an application with a good and
a bad prompt, some cases and thresholds. The root README shows how to run it.
