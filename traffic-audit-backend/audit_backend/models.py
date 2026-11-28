from uuid import uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, Boolean, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, UTCDateTime, now


def uid() -> str:
    return uuid4().hex


class Identity:
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=uid)
    created_at: Mapped[object] = mapped_column(UTCDateTime(), default=now)


class User(Identity, Base):
    __tablename__ = "users"
    username: Mapped[str] = mapped_column(String(100), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)


class LoginSession(Identity, Base):
    __tablename__ = "login_sessions"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    csrf_token: Mapped[str] = mapped_column(String(100))
    expires_at: Mapped[object] = mapped_column(UTCDateTime())


class Site(Identity, Base):
    __tablename__ = "sites"
    name: Mapped[str] = mapped_column(String(120))
    domain: Mapped[str] = mapped_column(String(255))
    timezone: Mapped[str] = mapped_column(String(80), default="Asia/Hong_Kong")
    log_format: Mapped[str] = mapped_column(String(30), default="nginx_combined")


class SiteMember(Base):
    __tablename__ = "site_members"
    site_id: Mapped[str] = mapped_column(ForeignKey("sites.id"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)


class Job(Identity, Base):
    __tablename__ = "jobs"
    kind: Mapped[str] = mapped_column(String(30))
    target_id: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    lease_token: Mapped[str | None] = mapped_column(String(40))
    lease_until: Mapped[object | None] = mapped_column(UTCDateTime())
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[object] = mapped_column(UTCDateTime(), default=now)


class ImportBatch(Identity, Base):
    __tablename__ = "import_batches"
    __table_args__ = (UniqueConstraint("site_id", "sha256"),)
    site_id: Mapped[str] = mapped_column(ForeignKey("sites.id"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    file_key: Mapped[str] = mapped_column(String(100))
    timezone: Mapped[str] = mapped_column(String(80))
    log_format: Mapped[str] = mapped_column(String(30))
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id"))
    total_lines: Mapped[int] = mapped_column(Integer, default=0)
    success_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[list] = mapped_column(JSON, default=list)
    preview: Mapped[list] = mapped_column(JSON, default=list)
    time_start: Mapped[object | None] = mapped_column(UTCDateTime())
    time_end: Mapped[object | None] = mapped_column(UTCDateTime())


class AccessLog(Identity, Base):
    __tablename__ = "access_logs"
    __table_args__ = (
        UniqueConstraint("batch_id", "source_line"),
        Index("ix_logs_site_time", "site_id", "timestamp"),
        Index("ix_logs_site_ip_time", "site_id", "client_ip", "timestamp"),
    )
    site_id: Mapped[str] = mapped_column(ForeignKey("sites.id"))
    batch_id: Mapped[str] = mapped_column(ForeignKey("import_batches.id"), index=True)
    timestamp: Mapped[object] = mapped_column(UTCDateTime())
    original_time: Mapped[str] = mapped_column(String(100))
    client_ip: Mapped[str] = mapped_column(String(50))
    method: Mapped[str] = mapped_column(String(20))
    path: Mapped[str] = mapped_column(Text)
    status_code: Mapped[int] = mapped_column(Integer)
    response_bytes: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[float | None] = mapped_column(Float)
    user_agent: Mapped[str] = mapped_column(Text)
    source_line: Mapped[int] = mapped_column(Integer)


class SecurityEvent(Identity, Base):
    __tablename__ = "security_events"
    __table_args__ = (UniqueConstraint("site_id", "fingerprint"),)
    site_id: Mapped[str] = mapped_column(ForeignKey("sites.id"), index=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("import_batches.id"))
    fingerprint: Mapped[str] = mapped_column(String(64))
    event_type: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    risk_level: Mapped[str] = mapped_column(String(20))
    time_start: Mapped[object] = mapped_column(UTCDateTime())
    time_end: Mapped[object] = mapped_column(UTCDateTime())
    client_ip: Mapped[str | None] = mapped_column(String(50))
    path: Mapped[str | None] = mapped_column(Text)
    rule: Mapped[dict] = mapped_column(JSON)
    evidence_ids: Mapped[list] = mapped_column(JSON, default=list)
    review_status: Mapped[str] = mapped_column(String(30), default="pending")
    review_note: Mapped[str] = mapped_column(Text, default="")


class ReviewRecord(Identity, Base):
    __tablename__ = "review_records"
    event_id: Mapped[str] = mapped_column(ForeignKey("security_events.id"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(30))
    note: Mapped[str] = mapped_column(Text)


class Document(Identity, Base):
    __tablename__ = "documents"
    site_id: Mapped[str] = mapped_column(ForeignKey("sites.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    category: Mapped[str] = mapped_column(String(40))


class DocumentVersion(Identity, Base):
    __tablename__ = "document_versions"
    __table_args__ = (UniqueConstraint("document_id", "version"),)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"))
    embedding_model: Mapped[str | None] = mapped_column(String(150))
    retrieval_mode: Mapped[str] = mapped_column(String(30), default="keyword")


class KnowledgeChunk(Identity, Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (UniqueConstraint("version_id", "position"),)
    site_id: Mapped[str] = mapped_column(ForeignKey("sites.id"), index=True)
    version_id: Mapped[str] = mapped_column(ForeignKey("document_versions.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(300))
    content: Mapped[str] = mapped_column(Text)
    line_start: Mapped[int] = mapped_column(Integer)
    line_end: Mapped[int] = mapped_column(Integer)
    embedding: Mapped[list | None] = mapped_column(Vector().with_variant(JSON(), "sqlite"))


class AuditRun(Identity, Base):
    __tablename__ = "audit_runs"
    __table_args__ = (UniqueConstraint("user_id", "idempotency_key"),)
    site_id: Mapped[str] = mapped_column(ForeignKey("sites.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"))
    event_id: Mapped[str | None] = mapped_column(ForeignKey("security_events.id"))
    parent_audit_id: Mapped[str | None] = mapped_column(ForeignKey("audit_runs.id"))
    question: Mapped[str] = mapped_column(Text)
    time_start: Mapped[object] = mapped_column(UTCDateTime())
    time_end: Mapped[object] = mapped_column(UTCDateTime())
    batch_ids: Mapped[list] = mapped_column(JSON)
    version_ids: Mapped[list] = mapped_column(JSON)
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    mode: Mapped[str] = mapped_column(String(40))
    report: Mapped[dict | None] = mapped_column(JSON)


class AuditStep(Identity, Base):
    __tablename__ = "audit_steps"
    __table_args__ = (UniqueConstraint("audit_id", "call_key"),)
    audit_id: Mapped[str] = mapped_column(ForeignKey("audit_runs.id"), index=True)
    call_key: Mapped[str] = mapped_column(String(64))
    tool: Mapped[str] = mapped_column(String(80))
    arguments: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)
    evidence_id: Mapped[str] = mapped_column(ForeignKey("evidence_items.id"))


class AuditStreamEvent(Base):
    __tablename__ = "audit_stream_events"
    audit_id: Mapped[str] = mapped_column(ForeignKey("audit_runs.id"), primary_key=True)
    sequence: Mapped[int] = mapped_column(Integer, primary_key=True)
    event: Mapped[str] = mapped_column(String(30))
    data: Mapped[dict] = mapped_column(JSON)


class Evidence(Identity, Base):
    __tablename__ = "evidence_items"
    site_id: Mapped[str] = mapped_column(ForeignKey("sites.id"), index=True)
    audit_id: Mapped[str | None] = mapped_column(ForeignKey("audit_runs.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    payload: Mapped[dict] = mapped_column(JSON)
