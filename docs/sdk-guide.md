# SDK guide

The SDK needs Python 3.12 or later and HTTPX. It is not on PyPI yet. Install it from a checkout:

```bash
pip install ./packages/sdk
```

Create an API key in the dashboard under *API keys*. The key decides which project receives the data.

## Traces and spans

`trace` works as a decorator or context manager, for normal and `async` code. A trace that starts
inside another becomes a span of it.

```python
from traceproof import TraceProof

client = TraceProof(api_key="tp_...", project="support", base_url="http://localhost:8000")


@client.trace("answer", tags=["beta"])
async def answer(question: str) -> str:
    async with client.span("generate", kind="llm", input=question) as span:
        reply = await call_model(question)
        span.set_model("your-model", provider="openai", prompt_version="v3")
        span.set_usage(input_tokens=reply.input_tokens, output_tokens=reply.output_tokens)
        span.set_output(reply.text)
    return reply.text
```

The decorator records arguments, return value and exceptions. Exceptions are always raised again.

| Kind | For |
|---|---|
| `llm`, `embedding` | Model calls. Only these count in token and cost totals |
| `retrieval`, `rerank`, `tool` | Steps with their own analysis in the dashboard |
| `chain`, `other` | Everything else |

| Method | Records |
|---|---|
| `set_input`, `set_output` | Any value; it is turned into JSON |
| `set_model` | Model, provider, parameters and prompt version |
| `set_usage` | Tokens and estimated cost. **Leave out what you do not know; do not pass 0** |
| `mark_first_token` | Time to first token of a streamed reply |
| `set_attributes` | Your own fields |
| `record_error` | An error that you handle yourself |

Group a conversation with `client.trace(..., session_id="...", user_id="...")`.

## Threads

The active span follows `await` by itself. Threads need `bind`:

```python
with ThreadPoolExecutor() as pool:
    pool.submit(client.bind(search), question)
```

## Private data

By default the values of keys such as `password`, `api_key` and `authorization` are replaced. **Free
text is not inspected.** Pass your own function to remove more:

```python
client = TraceProof(..., redactor=lambda value: mask_emails(redact_sensitive_keys(value)))
```

If a redactor raises an error, the value is left out and never sent unredacted.

## Options

| Option | Default | |
|---|---|---|
| `enabled` | `True` | `False` turns the SDK off without code changes |
| `sample_rate` | `1.0` | Share of traces to keep, decided once per trace |
| `max_chars` | `32000` | Longer strings are cut and marked |
| `batch_size`, `flush_interval` | `50`, `1.0` s | When a batch is sent |
| `max_queue_size` | `2000` | More waiting traces than this are dropped |
| `timeout`, `max_retries` | `5.0` s, `4` | For each request |

## Delivery

Traces are sent in the background, retried on network errors and stored once per trace id. The
application never waits for the server and never sees its errors. `client.stats` counts what was
sent and dropped.

Call `client.flush()` before a short-lived process ends, for example in a serverless function. A
normal exit does it for you, and a killed process loses what is in memory.
