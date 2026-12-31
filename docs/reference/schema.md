<!-- Written by scripts/export_docs.py. Do not edit. -->

# Database schema

26 tables. The reasons behind them are in
[database design](../database-design.md). To keep the diagram readable it leaves
out the direct link that every project-owned table has to `projects`.

```mermaid
erDiagram
    users |o--o{ audit_events : actor_user_id
    workspaces ||--o{ audit_events : workspace_id
    workspaces ||--o{ models : workspace_id
    workspaces ||--o{ projects : workspace_id
    workspaces ||--o{ provider_configs : workspace_id
    users ||--o{ refresh_tokens : user_id
    users ||--o{ workspace_memberships : user_id
    workspaces ||--o{ workspace_memberships : workspace_id
    users |o--o{ api_keys : created_by
    projects ||--o{ datasets : project_id
    projects ||--o{ evaluator_definitions : project_id
    projects ||--o{ prompt_templates : project_id
    projects ||--o{ sessions : project_id
    projects ||--o{ usage_metrics : project_id
    datasets ||--o{ dataset_versions : dataset_id
    prompt_templates ||--o{ prompt_versions : template_id
    sessions |o--o{ traces : session_id
    dataset_versions ||--o{ dataset_examples : dataset_version_id
    dataset_versions ||--o{ experiments : dataset_version_id
    prompt_versions |o--o{ experiments : prompt_version_id
    traces ||--o{ human_feedback : trace_id
    users |o--o{ human_feedback : user_id
    traces ||--o{ spans : trace_id
    experiments ||--o{ experiment_runs : experiment_id
    experiment_runs ||--o{ evaluation_jobs : experiment_run_id
    dataset_examples ||--o{ evaluation_results : example_id
    experiment_runs ||--o{ evaluation_results : experiment_run_id
    traces |o--o{ evaluation_results : trace_id
    experiment_runs ||--o{ regression_reports : baseline_run_id
    experiment_runs ||--o{ regression_reports : candidate_run_id
    dataset_examples ||--o{ run_outputs : example_id
    experiment_runs ||--o{ run_outputs : experiment_run_id
```

## users

| Column | Type | Null |
|---|---|---|
| `email` | VARCHAR(320) | no |
| `name` | VARCHAR(200) | no |
| `password_hash` | TEXT | no |
| `is_active` | BOOLEAN | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## workspaces

| Column | Type | Null |
|---|---|---|
| `name` | VARCHAR(200) | no |
| `slug` | VARCHAR(100) | no |
| `trace_retention_days` | INTEGER | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## audit_events

| Column | Type | Null |
|---|---|---|
| `workspace_id` | UUID | no |
| `actor_user_id` | UUID | yes |
| `action` | VARCHAR(100) | no |
| `target_type` | VARCHAR(100) | no |
| `target_id` | VARCHAR(100) | no |
| `request_id` | VARCHAR(64) | yes |
| `details` | JSONB | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## models

| Column | Type | Null |
|---|---|---|
| `workspace_id` | UUID | no |
| `provider` | VARCHAR(50) | no |
| `name` | VARCHAR(200) | no |
| `input_usd_per_million` | NUMERIC(28, 10) | yes |
| `output_usd_per_million` | NUMERIC(28, 10) | yes |
| `price_source` | TEXT | yes |
| `price_checked_at` | TIMESTAMP WITH TIME ZONE | yes |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## projects

| Column | Type | Null |
|---|---|---|
| `workspace_id` | UUID | no |
| `name` | VARCHAR(200) | no |
| `slug` | VARCHAR(100) | no |
| `description` | TEXT | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## provider_configs

| Column | Type | Null |
|---|---|---|
| `workspace_id` | UUID | no |
| `provider` | VARCHAR(50) | no |
| `max_concurrency` | INTEGER | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## refresh_tokens

| Column | Type | Null |
|---|---|---|
| `user_id` | UUID | no |
| `family_id` | UUID | no |
| `token_hash` | VARCHAR(64) | no |
| `expires_at` | TIMESTAMP WITH TIME ZONE | no |
| `used_at` | TIMESTAMP WITH TIME ZONE | yes |
| `revoked_at` | TIMESTAMP WITH TIME ZONE | yes |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## workspace_memberships

| Column | Type | Null |
|---|---|---|
| `workspace_id` | UUID | no |
| `user_id` | UUID | no |
| `role` | VARCHAR(20) | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## api_keys

| Column | Type | Null |
|---|---|---|
| `name` | VARCHAR(200) | no |
| `prefix` | VARCHAR(16) | no |
| `key_hash` | VARCHAR(64) | no |
| `created_by` | UUID | yes |
| `last_used_at` | TIMESTAMP WITH TIME ZONE | yes |
| `expires_at` | TIMESTAMP WITH TIME ZONE | yes |
| `revoked_at` | TIMESTAMP WITH TIME ZONE | yes |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## datasets

| Column | Type | Null |
|---|---|---|
| `name` | VARCHAR(200) | no |
| `description` | TEXT | no |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## evaluator_definitions

| Column | Type | Null |
|---|---|---|
| `name` | VARCHAR(100) | no |
| `version` | VARCHAR(50) | no |
| `category` | VARCHAR(50) | no |
| `config` | JSONB | no |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## prompt_templates

| Column | Type | Null |
|---|---|---|
| `name` | VARCHAR(200) | no |
| `description` | TEXT | no |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## sessions

| Column | Type | Null |
|---|---|---|
| `external_id` | VARCHAR(200) | no |
| `user_identifier` | VARCHAR(200) | yes |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## usage_metrics

| Column | Type | Null |
|---|---|---|
| `bucket` | TIMESTAMP WITH TIME ZONE | no |
| `provider` | VARCHAR(50) | no |
| `model` | VARCHAR(200) | no |
| `requests` | BIGINT | no |
| `errors` | BIGINT | no |
| `input_tokens` | BIGINT | no |
| `output_tokens` | BIGINT | no |
| `tokens_unknown` | BIGINT | no |
| `estimated_cost_usd` | NUMERIC(28, 10) | no |
| `cost_unknown` | BIGINT | no |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## dataset_versions

| Column | Type | Null |
|---|---|---|
| `dataset_id` | UUID | no |
| `version` | INTEGER | no |
| `content_hash` | VARCHAR(64) | no |
| `example_count` | INTEGER | no |
| `note` | TEXT | no |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## prompt_versions

| Column | Type | Null |
|---|---|---|
| `template_id` | UUID | no |
| `version` | INTEGER | no |
| `content` | TEXT | no |
| `variables` | JSONB | no |
| `content_hash` | VARCHAR(64) | no |
| `note` | TEXT | no |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## traces

| Column | Type | Null |
|---|---|---|
| `external_id` | VARCHAR(64) | no |
| `session_id` | UUID | yes |
| `user_identifier` | VARCHAR(200) | yes |
| `name` | VARCHAR(200) | no |
| `status` | VARCHAR(10) | no |
| `started_at` | TIMESTAMP WITH TIME ZONE | no |
| `ended_at` | TIMESTAMP WITH TIME ZONE | no |
| `latency_ms` | DOUBLE PRECISION | no |
| `input` | JSONB | yes |
| `output` | JSONB | yes |
| `input_tokens` | BIGINT | yes |
| `output_tokens` | BIGINT | yes |
| `estimated_cost_usd` | NUMERIC(28, 10) | yes |
| `tags` | JSONB | no |
| `attributes` | JSONB | no |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## dataset_examples

| Column | Type | Null |
|---|---|---|
| `dataset_version_id` | UUID | no |
| `external_id` | VARCHAR(200) | no |
| `category` | VARCHAR(100) | no |
| `difficulty` | VARCHAR(20) | no |
| `split` | VARCHAR(20) | no |
| `provenance` | VARCHAR(20) | no |
| `input` | JSONB | no |
| `expected` | JSONB | no |
| `criteria` | JSONB | no |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## experiments

| Column | Type | Null |
|---|---|---|
| `name` | VARCHAR(200) | no |
| `dataset_version_id` | UUID | no |
| `prompt_version_id` | UUID | yes |
| `config` | JSONB | no |
| `config_hash` | VARCHAR(64) | no |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## human_feedback

| Column | Type | Null |
|---|---|---|
| `trace_id` | UUID | no |
| `user_id` | UUID | yes |
| `label` | VARCHAR(50) | no |
| `score` | DOUBLE PRECISION | yes |
| `comment` | TEXT | no |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## spans

| Column | Type | Null |
|---|---|---|
| `trace_id` | UUID | no |
| `external_id` | VARCHAR(64) | no |
| `parent_external_id` | VARCHAR(64) | yes |
| `name` | VARCHAR(200) | no |
| `kind` | VARCHAR(20) | no |
| `status` | VARCHAR(10) | no |
| `started_at` | TIMESTAMP WITH TIME ZONE | no |
| `ended_at` | TIMESTAMP WITH TIME ZONE | no |
| `latency_ms` | DOUBLE PRECISION | no |
| `time_to_first_token_ms` | DOUBLE PRECISION | yes |
| `input` | JSONB | yes |
| `output` | JSONB | yes |
| `provider` | VARCHAR(50) | yes |
| `model` | VARCHAR(200) | yes |
| `model_parameters` | JSONB | no |
| `prompt_version` | VARCHAR(200) | yes |
| `input_tokens` | BIGINT | yes |
| `output_tokens` | BIGINT | yes |
| `estimated_cost_usd` | NUMERIC(28, 10) | yes |
| `error_type` | VARCHAR(200) | yes |
| `error_message` | TEXT | yes |
| `attributes` | JSONB | no |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## experiment_runs

| Column | Type | Null |
|---|---|---|
| `experiment_id` | UUID | no |
| `run_number` | INTEGER | no |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## evaluation_jobs

| Column | Type | Null |
|---|---|---|
| `experiment_run_id` | UUID | no |
| `idempotency_key` | VARCHAR(200) | no |
| `status` | VARCHAR(30) | no |
| `total_items` | INTEGER | no |
| `completed_items` | INTEGER | no |
| `failed_items` | INTEGER | no |
| `attempts` | INTEGER | no |
| `cancel_requested` | BOOLEAN | no |
| `started_at` | TIMESTAMP WITH TIME ZONE | yes |
| `finished_at` | TIMESTAMP WITH TIME ZONE | yes |
| `heartbeat_at` | TIMESTAMP WITH TIME ZONE | yes |
| `error` | TEXT | yes |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## evaluation_results

| Column | Type | Null |
|---|---|---|
| `experiment_run_id` | UUID | no |
| `example_id` | UUID | no |
| `trace_id` | UUID | yes |
| `evaluator` | VARCHAR(100) | no |
| `evaluator_version` | VARCHAR(50) | no |
| `outcome` | VARCHAR(20) | no |
| `score` | DOUBLE PRECISION | yes |
| `threshold` | DOUBLE PRECISION | yes |
| `explanation` | TEXT | no |
| `evidence` | JSONB | no |
| `duration_ms` | DOUBLE PRECISION | no |
| `error` | TEXT | yes |
| `cost_usd` | NUMERIC(28, 10) | yes |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## regression_reports

| Column | Type | Null |
|---|---|---|
| `baseline_run_id` | UUID | no |
| `candidate_run_id` | UUID | no |
| `passed` | BOOLEAN | no |
| `gates` | JSONB | no |
| `summary` | JSONB | no |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |

## run_outputs

| Column | Type | Null |
|---|---|---|
| `experiment_run_id` | UUID | no |
| `example_id` | UUID | no |
| `observed` | JSONB | no |
| `latency_ms` | DOUBLE PRECISION | yes |
| `input_tokens` | BIGINT | yes |
| `output_tokens` | BIGINT | yes |
| `cost_usd` | NUMERIC(28, 10) | yes |
| `project_id` | UUID | no |
| `id` | UUID | no |
| `created_at` | TIMESTAMP WITH TIME ZONE | no |
