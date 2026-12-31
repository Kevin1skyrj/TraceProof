# API guide

All routes are in the [reference](reference/http-api.md). A running server shows every field at
`/docs`.

## Authentication

Send `Authorization: Bearer <token>` with one of these:

- **A project API key** (`tp_...`), for applications and CI. It acts as a member of its project and
  cannot manage keys, members or settings.
- **An access token** from `POST /api/v1/auth/login`, valid for 15 minutes. Renew it with the
  refresh token, which works once. Using a refresh token twice ends the session.

```bash
curl -H "Authorization: Bearer $TRACEPROOF_API_KEY" \
  "http://localhost:8000/api/v1/traces?status=error&sort=-latency_ms&limit=20"
```

With an access token, add `project_id=...`.

## Conventions

| | |
|---|---|
| Lists of traces | `next_cursor` in the reply; pass it as `cursor` for the next page |
| Other lists | `limit` and `offset`, with `total` in the reply |
| Times | ISO 8601 with a time zone; replies use UTC |
| Unknown values | `null`, never 0 |
| Request ids | Send `X-Request-ID` or use the one in the reply. Logs contain it |
| Body size | 10 MB at most |

Errors have one shape:

```json
{"error": {"code": "project_exists", "message": "The workspace already has a project with this name", "request_id": "..."}}
```

| Status | Meaning |
|---|---|
| 401 | Missing, expired or revoked credentials |
| 403 | You can see it, but your role does not allow this |
| 404 | It does not exist, or you may not know that it does |
| 409 | Conflict, for example a name that is taken |
| 422 | A field is invalid; the message names it |
| 429 | Too many requests; wait for `Retry-After` seconds |

## Safe to repeat

- **Traces.** The trace id is the key. A repeated trace is reported as a duplicate.
- **Runs.** Send an `idempotency_key`. The same key returns the same run.
- **Dataset imports.** Identical content returns the existing version.
