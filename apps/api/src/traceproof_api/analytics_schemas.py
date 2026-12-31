"""Responses of the analytics endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel


class RequestPoint(BaseModel):
    bucket: datetime
    requests: int
    errors: int
    latency_p95_ms: float | None


class Overview(BaseModel):
    bucket: str
    requests: int
    errors: int
    latency_mean_ms: float | None
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    latency_p99_ms: float | None
    ttft_p50_ms: float | None
    ttft_p95_ms: float | None
    input_tokens: int
    output_tokens: int
    tokens_unknown: int
    estimated_cost_usd: float
    cost_unknown: int
    evaluations_passed: int
    evaluations_failed: int
    series: list[RequestPoint]


class LatencyPoint(BaseModel):
    bucket: datetime
    p50_ms: float
    p95_ms: float
    p99_ms: float


class Step(BaseModel):
    kind: str
    name: str
    calls: int
    errors: int
    p50_ms: float
    p95_ms: float


class Latency(BaseModel):
    bucket: str
    series: list[LatencyPoint]
    steps: list[Step]


class ModelUsage(BaseModel):
    provider: str
    model: str
    requests: int
    errors: int
    input_tokens: int
    output_tokens: int
    tokens_unknown: int
    estimated_cost_usd: float
    cost_unknown: int
    latency_p50_ms: float | None = None
    latency_p95_ms: float | None = None
    ttft_p50_ms: float | None = None


class CostPoint(BaseModel):
    bucket: datetime
    provider: str
    model: str
    estimated_cost_usd: float


class Cost(BaseModel):
    bucket: str
    models: list[ModelUsage]
    series: list[CostPoint]


class EvaluatorQuality(BaseModel):
    evaluator: str
    passed: int
    failed: int
    unavailable: int
    errors: int
    mean_score: float | None


class QualityPoint(BaseModel):
    bucket: datetime
    passed: int
    failed: int


class FeedbackCount(BaseModel):
    label: str
    count: int
    mean_score: float | None


class Quality(BaseModel):
    bucket: str
    evaluators: list[EvaluatorQuality]
    series: list[QualityPoint]
    feedback: list[FeedbackCount]


class ErrorGroup(BaseModel):
    error_type: str
    name: str
    kind: str
    count: int
    last_seen: datetime
    trace_id: uuid.UUID


class ToolUsage(BaseModel):
    name: str
    calls: int
    errors: int
    p95_ms: float


class Failures(BaseModel):
    errors: list[ErrorGroup]
    tools: list[ToolUsage]
