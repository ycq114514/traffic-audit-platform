from datetime import datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class SiteOut(BaseModel):
    id: str
    name: str
    domain: str
    timezone: str
    log_format: str
    created_at: datetime


class LogOut(BaseModel):
    id: str
    site_id: str
    batch_id: str
    timestamp: datetime
    original_time: str
    client_ip: str
    method: str
    path: str
    status_code: int
    response_bytes: int | None
    duration_ms: float | None
    user_agent: str
    source_line: int


class BatchOut(BaseModel):
    id: str
    batch_id: str
    site_id: str
    filename: str
    sha256: str
    timezone: str
    log_format: str
    confirmed: bool
    stage: str
    status: str
    progress: int
    total_lines: int
    success_count: int
    failed_count: int
    errors: list[dict[str, Any]]
    preview: list[dict[str, Any]]
    fields: list[str]
    time_start: datetime | None
    time_end: datetime | None
    error: str | None
    created_at: datetime


class MetricsOut(BaseModel):
    request_count: int
    unique_ip_count: int
    http_4xx_ratio: float | None
    http_5xx_ratio: float | None
    average_duration_ms: float | None
    duration_sample_count: int
    unavailable_metrics: list[str]
    trend: list[dict[str, Any]]
    bucket_seconds: int
    status_distribution: list[dict[str, Any]]
    top_paths: list[dict[str, Any]]
    top_ips: list[dict[str, Any]]
    scope: dict[str, Any]
    truncated: bool


class EventOut(BaseModel):
    id: str
    site_id: str
    batch_id: str
    event_type: str
    title: str
    risk_level: str
    time_start: datetime
    time_end: datetime
    client_ip: str | None
    path: str | None
    rule: dict[str, Any]
    evidence_ids: list[str]
    review_status: str
    review_note: str


class AuditOut(BaseModel):
    id: str
    audit_id: str
    site_id: str
    event_id: str | None
    parent_audit_id: str | None
    question: str
    time_range: dict[str, str]
    batch_ids: list[str]
    version_ids: list[str]
    status: str
    progress: int
    cancel_requested: bool
    analysis_mode: str
    report: dict[str, Any] | None
    error: str | None
    last_event_id: int
    created_at: datetime


class EvidenceOut(BaseModel):
    id: str
    site_id: str
    audit_id: str | None
    kind: str
    payload: dict[str, Any]
    created_at: datetime


class VersionOut(BaseModel):
    id: str
    version: int
    status: str
    progress: int
    error: str | None
    retrieval_mode: str
    embedding_model: str | None
    created_at: datetime


class DocumentOut(BaseModel):
    id: str
    site_id: str
    name: str
    category: str
    versions: list[VersionOut]
    created_at: datetime
    content: str | None = None
    chunks: list[dict[str, Any]] | None = None
