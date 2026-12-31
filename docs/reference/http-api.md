<!-- Written by scripts/export_docs.py. Do not edit. -->

# HTTP API

A running server shows every field at `/docs`. The full OpenAPI schema is in
[apps/web/openapi.json](../../apps/web/openapi.json). How to call the API is in
[the API guide](../api.md).

## Analytics

| Method | Path | |
|---|---|---|
| GET | `/api/v1/analytics/cost` | Cost |
| GET | `/api/v1/analytics/failures` | Failures |
| GET | `/api/v1/analytics/latency` | Latency |
| GET | `/api/v1/analytics/overview` | Overview |
| GET | `/api/v1/analytics/quality` | Quality |

## Authentication

| Method | Path | |
|---|---|---|
| POST | `/api/v1/auth/login` | Login |
| POST | `/api/v1/auth/logout` | Logout |
| GET | `/api/v1/auth/me` | Me |
| POST | `/api/v1/auth/refresh` | Refresh |
| POST | `/api/v1/auth/register` | Register |

## Datasets

| Method | Path | |
|---|---|---|
| GET | `/api/v1/datasets` | List Datasets |
| POST | `/api/v1/datasets` | Create Dataset |
| POST | `/api/v1/datasets/import` | Import Dataset |
| GET | `/api/v1/datasets/{dataset_id}` | Get Dataset |
| POST | `/api/v1/datasets/{dataset_id}/versions` | Add Dataset Version |

## Evaluations

| Method | Path | |
|---|---|---|
| GET | `/api/v1/evaluations` | List Evaluations |
| POST | `/api/v1/evaluations` | Create Evaluation |
| GET | `/api/v1/evaluations/{job_id}` | Get Evaluation |
| POST | `/api/v1/evaluations/{job_id}/cancel` | Cancel Evaluation |
| GET | `/api/v1/evaluations/{job_id}/cases` | List Cases |
| GET | `/api/v1/evaluators` | List Evaluators |
| GET | `/api/v1/regression-reports` | List Reports |
| GET | `/api/v1/regression-reports/{report_id}` | Get Report |
| GET | `/api/v1/regression-reports/{report_id}/download` | Download Report |

## Experiments

| Method | Path | |
|---|---|---|
| GET | `/api/v1/experiments` | List Experiments |
| POST | `/api/v1/experiments` | Create Experiment |
| POST | `/api/v1/experiments/compare` | Compare Runs |
| GET | `/api/v1/experiments/{experiment_id}` | Get Experiment |
| GET | `/api/v1/experiments/{experiment_id}/examples` | List Experiment Examples |
| POST | `/api/v1/experiments/{experiment_id}/run` | Run Experiment |

## Health

| Method | Path | |
|---|---|---|
| GET | `/health/live` | Live |
| GET | `/health/ready` | Ready |

## Human feedback

| Method | Path | |
|---|---|---|
| GET | `/api/v1/feedback` | List Feedback |
| POST | `/api/v1/feedback` | Add Feedback |

## Projects

| Method | Path | |
|---|---|---|
| GET | `/api/v1/projects` | List Projects |
| POST | `/api/v1/projects` | Create Project |
| DELETE | `/api/v1/projects/{project_id}` | Delete Project |
| GET | `/api/v1/projects/{project_id}` | Get Project |
| PATCH | `/api/v1/projects/{project_id}` | Update Project |
| GET | `/api/v1/projects/{project_id}/api-keys` | List Api Keys |
| POST | `/api/v1/projects/{project_id}/api-keys` | Create Api Key |
| DELETE | `/api/v1/projects/{project_id}/api-keys/{key_id}` | Revoke Api Key |

## Prompts

| Method | Path | |
|---|---|---|
| GET | `/api/v1/prompts` | List Prompts |
| POST | `/api/v1/prompts` | Create Prompt |
| POST | `/api/v1/prompts/{prompt_id}/render` | Render Prompt |
| POST | `/api/v1/prompts/{prompt_id}/restore` | Restore Prompt |
| GET | `/api/v1/prompts/{prompt_id}/versions` | List Prompt Versions |
| POST | `/api/v1/prompts/{prompt_id}/versions` | Add Prompt Version |

## Tracing

| Method | Path | |
|---|---|---|
| GET | `/api/v1/sessions` | List Sessions |
| GET | `/api/v1/traces` | List Traces |
| POST | `/api/v1/traces` | Ingest Trace |
| POST | `/api/v1/traces/batch` | Ingest Batch |
| GET | `/api/v1/traces/{trace_id}` | Get Trace |
| GET | `/api/v1/traces/{trace_id}/evaluations` | Get Trace Evaluations |
| GET | `/api/v1/traces/{trace_id}/spans` | Get Spans |

## Workspaces

| Method | Path | |
|---|---|---|
| GET | `/api/v1/workspaces` | List Workspaces |
| POST | `/api/v1/workspaces` | Create Workspace |
| PATCH | `/api/v1/workspaces/{workspace_id}` | Update Workspace |
| GET | `/api/v1/workspaces/{workspace_id}/audit-events` | List Audit Events |
| GET | `/api/v1/workspaces/{workspace_id}/members` | List Members |
| POST | `/api/v1/workspaces/{workspace_id}/members` | Add Member |
| DELETE | `/api/v1/workspaces/{workspace_id}/members/{member_id}` | Remove Member |
| PATCH | `/api/v1/workspaces/{workspace_id}/members/{member_id}` | Change Role |
| GET | `/api/v1/workspaces/{workspace_id}/models` | List Models |
| PUT | `/api/v1/workspaces/{workspace_id}/models` | Save Model |
| DELETE | `/api/v1/workspaces/{workspace_id}/models/{model_id}` | Delete Model |
| GET | `/api/v1/workspaces/{workspace_id}/provider-limits` | List Provider Limits |
| PUT | `/api/v1/workspaces/{workspace_id}/provider-limits/{provider}` | Save Provider Limit |
