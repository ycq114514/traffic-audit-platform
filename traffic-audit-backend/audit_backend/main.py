import asyncio
import hashlib
import json
import logging
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Depends, FastAPI, File, Form, Header, Query, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import AwareDatetime
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException

from .agent import append_event, markdown_report, serialize_event
from .analytics import log_conditions, ready_batches, serialize_log, stable_hash, traffic_metrics
from .config import Settings
from .db import now
from .errors import APIError
from .jobs import TERMINAL
from .knowledge import active_versions
from .models import (
    AccessLog,
    AuditRun,
    AuditStreamEvent,
    Document,
    DocumentVersion,
    Evidence,
    ImportBatch,
    Job,
    KnowledgeChunk,
    LoginSession,
    ReviewRecord,
    SecurityEvent,
    Site,
    SiteMember,
    User,
    uid,
)
from .parsing import read_records, redact
from .responses import (
    AuditOut,
    BatchOut,
    DocumentOut,
    EventOut,
    EvidenceOut,
    LogOut,
    MetricsOut,
    Page,
    SiteOut,
)
from .runtime import Runtime
from .schemas import AuditInput, LoginInput, MemberInput, ReviewInput, SiteInput, TimeRange, UserInput, iso
from .security import (
    COOKIE,
    authenticate,
    bootstrap_admin,
    check_password,
    create_login,
    hash_password,
    require_site,
)

logger = logging.getLogger(__name__)


def get_session(request: Request):
    with request.app.state.runtime.db.session() as session:
        yield session


DB = Annotated[Session, Depends(get_session)]


@dataclass
class Context:
    runtime: Runtime
    session: Session
    user: User
    login: LoginSession


def get_context(
    request: Request,
    session: DB,
    csrf_token: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
):
    user, login = authenticate(request, session)
    return Context(request.app.state.runtime, session, user, login)


Ctx = Annotated[Context, Depends(get_context)]
PageNumber = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]


def page_result(session, query, page, page_size, serialize):
    total = session.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    items = session.scalars(query.offset((page - 1) * page_size).limit(page_size)).all()
    return {
        "items": [serialize(item) for item in items],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def site_out(row):
    return {
        "id": row.id,
        "name": row.name,
        "domain": row.domain,
        "timezone": row.timezone,
        "log_format": row.log_format,
        "created_at": iso(row.created_at),
    }


def batch_out(session, batch):
    job = session.get(Job, batch.job_id) if batch.job_id else None
    return {
        "id": batch.id,
        "batch_id": batch.id,
        "site_id": batch.site_id,
        "filename": batch.filename,
        "sha256": batch.sha256,
        "timezone": batch.timezone,
        "log_format": batch.log_format,
        "confirmed": batch.confirmed,
        "stage": "processing" if batch.confirmed else "preview",
        "status": job.status if job else "queued",
        "progress": job.progress if job else 0,
        "total_lines": batch.total_lines,
        "success_count": batch.success_count,
        "failed_count": batch.failed_count,
        "errors": batch.errors,
        "preview": batch.preview,
        "fields": [
            "timestamp",
            "client_ip",
            "method",
            "path",
            "status_code",
            "response_bytes",
            "duration_ms",
            "user_agent",
            "source_line",
        ],
        "time_start": iso(batch.time_start),
        "time_end": iso(batch.time_end),
        "error": job.error if job else None,
        "created_at": iso(batch.created_at),
    }


def audit_out(session, audit):
    job = session.get(Job, audit.job_id)
    return {
        "id": audit.id,
        "audit_id": audit.id,
        "site_id": audit.site_id,
        "event_id": audit.event_id,
        "parent_audit_id": audit.parent_audit_id,
        "question": audit.question,
        "time_range": {"start": iso(audit.time_start), "end": iso(audit.time_end)},
        "batch_ids": audit.batch_ids,
        "version_ids": audit.version_ids,
        "status": job.status,
        "progress": job.progress,
        "cancel_requested": job.cancel_requested,
        "analysis_mode": audit.mode,
        "report": audit.report,
        "error": job.error,
        "last_event_id": session.scalar(
            select(func.max(AuditStreamEvent.sequence)).where(AuditStreamEvent.audit_id == audit.id)
        )
        or 0,
        "created_at": iso(audit.created_at),
    }


def document_out(session, document, detail=False):
    versions = list(
        session.scalars(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == document.id)
            .order_by(DocumentVersion.version.desc())
        )
    )
    result = {
        "id": document.id,
        "site_id": document.site_id,
        "name": document.name,
        "category": document.category,
        "created_at": iso(document.created_at),
        "versions": [],
    }
    for version in versions:
        job = session.get(Job, version.job_id)
        result["versions"].append(
            {
                "id": version.id,
                "version": version.version,
                "status": job.status,
                "progress": job.progress,
                "error": job.error,
                "retrieval_mode": version.retrieval_mode,
                "embedding_model": version.embedding_model,
                "created_at": iso(version.created_at),
            }
        )
    if detail and versions:
        result["content"] = versions[0].content
        result["chunks"] = [
            {
                "id": chunk.id,
                "position": chunk.position,
                "title": chunk.title,
                "content": chunk.content,
                "line_start": chunk.line_start,
                "line_end": chunk.line_end,
            }
            for chunk in session.scalars(
                select(KnowledgeChunk)
                .where(KnowledgeChunk.version_id == versions[0].id)
                .order_by(KnowledgeChunk.position)
            )
        ]
    return result


def owned(ctx, model, identifier):
    row = ctx.session.get(model, identifier)
    if not row:
        raise APIError(404, "NOT_FOUND", "记录不存在或无访问权限")
    require_site(ctx.session, ctx.user, row.site_id)
    return row


def validate_range(start, end):
    if (start is None) != (end is None):
        raise APIError(422, "INVALID_TIME_RANGE", "start 和 end 必须同时提供")
    if start is not None:
        try:
            TimeRange(start=start, end=end)
        except ValueError as exc:
            raise APIError(422, "INVALID_TIME_RANGE", "时间范围无效或超过 366 天") from exc


def create_app(settings: Settings | None = None):
    runtime = Runtime(settings or Settings())

    @asynccontextmanager
    async def lifespan(app):
        if runtime.settings.environment != "production":
            runtime.db.initialize()
        bootstrap_admin(runtime)
        if runtime.settings.task_mode == "local":
            runtime.jobs.start()
        yield
        runtime.jobs.stop()
        runtime.db.engine.dispose()

    app = FastAPI(
        title="网站流量审计 API",
        version="0.2.0",
        lifespan=lifespan,
        description="RAG + ReAct traffic audit. Authentication: session cookie + X-CSRF-Token.",
    )
    app.state.runtime = runtime
    app.add_middleware(
        CORSMiddleware,
        allow_origins=runtime.settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token", "Idempotency-Key", "Last-Event-ID"],
        expose_headers=["X-Request-ID", "Content-Disposition"],
    )

    def error_response(request, status, code, message):
        return JSONResponse(
            status_code=status,
            content={
                "error": {
                    "code": code,
                    "message": message,
                    "request_id": getattr(request.state, "request_id", uid()),
                }
            },
        )

    @app.middleware("http")
    async def request_metadata(request, call_next):
        request.state.request_id = uid()
        origin = request.headers.get("origin")
        if (
            request.method not in {"GET", "HEAD", "OPTIONS"}
            and origin
            and origin not in runtime.settings.allowed_origins
        ):
            return error_response(request, 403, "ORIGIN_DENIED", "请求来源不在允许列表中")
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(APIError)
    async def api_error(request, exc):
        return error_response(request, exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # Do not echo passwords, uploaded content or sensitive input in error responses.
        fields = [".".join(str(part) for part in item["loc"]) for item in exc.errors()]
        return error_response(request, 422, "VALIDATION_ERROR", "参数格式无效：" + ", ".join(fields))

    @app.exception_handler(IntegrityError)
    async def conflict(request, exc):
        return error_response(request, 409, "CONFLICT", "记录冲突，请刷新后重试")

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return error_response(request, exc.status_code, "HTTP_ERROR", str(exc.detail))

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        logger.error("Request failed: %s", request.state.request_id, exc_info=exc)
        return error_response(request, 500, "INTERNAL_ERROR", "服务端处理失败，请提供 request_id 排查")

    @app.get("/health", tags=["system"])
    def health():
        with runtime.db.session() as session:
            session.execute(select(1))
        return {
            "status": "ok",
            "task_mode": runtime.settings.task_mode,
            "model_provider": runtime.settings.model_provider,
            "retrieval_mode": "hybrid" if runtime.settings.embedding_model else "keyword",
        }

    prefix = "/api/v1"
    login_attempts = defaultdict(deque)

    @app.post(prefix + "/auth/login", tags=["auth"])
    def login(data: LoginInput, request: Request, response: Response, session: DB):
        key = request.client.host if request.client else "unknown"
        attempts = login_attempts[key]
        current = time.monotonic()
        while attempts and attempts[0] < current - 300:
            attempts.popleft()
        if len(attempts) >= 10:
            raise APIError(429, "LOGIN_RATE_LIMIT", "尝试过于频繁，请稍后重试")
        user = session.scalar(select(User).where(User.username == data.username))
        if not user or not check_password(data.password, user.password_hash):
            attempts.append(current)
            raise APIError(401, "INVALID_CREDENTIALS", "用户名或密码错误")
        token, record = create_login(session, user, runtime.settings)
        session.commit()
        attempts.clear()
        response.set_cookie(
            COOKIE,
            token,
            httponly=True,
            secure=runtime.settings.cookie_secure,
            samesite="lax",
            max_age=runtime.settings.session_hours * 3600,
            path="/",
        )
        return {
            "user": {"id": user.id, "username": user.username, "is_admin": user.is_admin},
            "csrf_token": record.csrf_token,
        }

    @app.get(prefix + "/auth/me", tags=["auth"])
    def me(ctx: Ctx):
        return {
            "user": {"id": ctx.user.id, "username": ctx.user.username, "is_admin": ctx.user.is_admin},
            "csrf_token": ctx.login.csrf_token,
        }

    @app.post(prefix + "/auth/logout", status_code=204, tags=["auth"])
    def logout(ctx: Ctx, response: Response):
        ctx.session.delete(ctx.login)
        ctx.session.commit()
        response.delete_cookie(COOKIE, path="/")

    @app.post(prefix + "/users", status_code=201, tags=["auth"])
    def create_user(data: UserInput, ctx: Ctx):
        if not ctx.user.is_admin:
            raise APIError(403, "FORBIDDEN", "仅管理员可创建用户")
        user = User(username=data.username, password_hash=hash_password(data.password))
        ctx.session.add(user)
        ctx.session.commit()
        return {"id": user.id, "username": user.username}

    @app.get(prefix + "/sites", response_model=Page[SiteOut], tags=["sites"])
    def list_sites(ctx: Ctx, page: PageNumber = 1, page_size: PageSize = 20):
        query = (
            select(Site)
            .join(SiteMember)
            .where(SiteMember.user_id == ctx.user.id)
            .order_by(Site.created_at.desc())
        )
        return page_result(ctx.session, query, page, page_size, site_out)

    @app.post(prefix + "/sites", status_code=201, response_model=SiteOut, tags=["sites"])
    def create_site(data: SiteInput, ctx: Ctx):
        site = Site(**data.model_dump())
        ctx.session.add(site)
        ctx.session.flush()
        ctx.session.add(SiteMember(site_id=site.id, user_id=ctx.user.id))
        ctx.session.commit()
        return site_out(site)

    @app.post(prefix + "/sites/{site_id}/members", status_code=201, tags=["sites"])
    def add_member(site_id: str, data: MemberInput, ctx: Ctx):
        require_site(ctx.session, ctx.user, site_id)
        if not ctx.user.is_admin:
            raise APIError(403, "FORBIDDEN", "仅管理员可添加网站成员")
        if not ctx.session.get(User, data.user_id):
            raise APIError(404, "NOT_FOUND", "用户不存在")
        member = ctx.session.get(SiteMember, {"site_id": site_id, "user_id": data.user_id})
        if not member:
            ctx.session.add(SiteMember(site_id=site_id, user_id=data.user_id))
            ctx.session.commit()
        return {"site_id": site_id, "user_id": data.user_id}

    @app.post(prefix + "/sites/{site_id}/imports/preview", response_model=BatchOut, tags=["imports"])
    async def preview_import(
        site_id: str,
        ctx: Ctx,
        file: UploadFile = File(...),
        timezone: str | None = Form(None),
        log_format: str | None = Form(None),
    ):
        site = require_site(ctx.session, ctx.user, site_id)
        zone, format_name = timezone or site.timezone, log_format or site.log_format
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise APIError(422, "INVALID_TIMEZONE", "未知时区") from exc
        if format_name not in {"nginx_combined", "jsonl"}:
            raise APIError(422, "INVALID_FORMAT", "支持 nginx_combined 或 jsonl")
        key, digest, size = uid() + ".log", hashlib.sha256(), 0
        target = runtime.settings.data_dir / "uploads" / key
        try:
            with target.open("wb") as handle:
                while chunk := await file.read(65536):
                    size += len(chunk)
                    if size > runtime.settings.upload_limit_mb * 1024 * 1024:
                        raise APIError(413, "UPLOAD_TOO_LARGE", "文件超过上传大小限制")
                    digest.update(chunk)
                    handle.write(chunk)
            if not size:
                raise APIError(422, "EMPTY_FILE", "文件为空")
            existing = ctx.session.scalar(
                select(ImportBatch).where(
                    ImportBatch.site_id == site_id, ImportBatch.sha256 == digest.hexdigest()
                )
            )
            if existing:
                if existing.log_format != format_name or existing.timezone != zone:
                    raise APIError(409, "IMPORT_SETTINGS_CONFLICT", "相同文件已使用其他解析配置预览")
                target.unlink(missing_ok=True)
                return batch_out(ctx.session, existing)

            def parse_preview():
                examples, errors, total, valid, failed = [], [], 0, 0, 0
                start, end = None, None
                for _, record, error in read_records(
                    target, format_name, zone, runtime.settings.max_line_chars
                ):
                    total += 1
                    if error:
                        failed += 1
                        if len(errors) < 20:
                            errors.append(error)
                    else:
                        valid += 1
                        start = min(start, record["timestamp"]) if start else record["timestamp"]
                        end = max(end, record["timestamp"]) if end else record["timestamp"]
                        if len(examples) < 10:
                            examples.append(jsonable_encoder(record))
                return total, valid, failed, errors, examples, start, end

            total, valid, failed, errors, examples, start, end = await run_in_threadpool(parse_preview)
            batch = ImportBatch(
                site_id=site_id,
                filename=redact(Path((file.filename or "access.log").replace("\\", "/")).name)[:255],
                sha256=digest.hexdigest(),
                file_key=key,
                timezone=zone,
                log_format=format_name,
                total_lines=total,
                success_count=valid,
                failed_count=failed,
                errors=errors,
                preview=examples,
                time_start=start,
                time_end=end,
            )
            ctx.session.add(batch)
            try:
                ctx.session.commit()
            except IntegrityError:
                ctx.session.rollback()
                target.unlink(missing_ok=True)
                existing = ctx.session.scalar(
                    select(ImportBatch).where(
                        ImportBatch.site_id == site_id, ImportBatch.sha256 == digest.hexdigest()
                    )
                )
                if not existing or existing.log_format != format_name or existing.timezone != zone:
                    raise APIError(409, "IMPORT_SETTINGS_CONFLICT", "相同文件已使用其他解析配置")
                return batch_out(ctx.session, existing)
            return batch_out(ctx.session, batch)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        finally:
            await file.close()

    @app.get(prefix + "/sites/{site_id}/imports", response_model=Page[BatchOut], tags=["imports"])
    def list_imports(site_id: str, ctx: Ctx, page: PageNumber = 1, page_size: PageSize = 20):
        require_site(ctx.session, ctx.user, site_id)
        return page_result(
            ctx.session,
            select(ImportBatch).where(ImportBatch.site_id == site_id).order_by(ImportBatch.created_at.desc()),
            page,
            page_size,
            lambda row: batch_out(ctx.session, row),
        )

    @app.get(prefix + "/imports/{batch_id}", response_model=BatchOut, tags=["imports"])
    def get_import(batch_id: str, ctx: Ctx):
        return batch_out(ctx.session, owned(ctx, ImportBatch, batch_id))

    def queue_import(ctx, batch_id, retry=False):
        batch = owned(ctx, ImportBatch, batch_id)
        ctx.session.refresh(batch, with_for_update=True)
        if batch.job_id:
            job = ctx.session.get(Job, batch.job_id)
            if not retry or job.status not in {"failed", "partial"}:
                return batch_out(ctx.session, batch)
            job.status, job.progress, job.error = "queued", 0, None
            job.cancel_requested, job.lease_token, job.lease_until = False, None, None
        else:
            if not batch.success_count:
                raise APIError(422, "NO_VALID_LOGS", "没有可导入的有效日志")
            job = Job(kind="import", target_id=batch.id)
            ctx.session.add(job)
            ctx.session.flush()
            batch.job_id, batch.confirmed = job.id, True
        ctx.session.commit()
        return batch_out(ctx.session, batch)

    @app.post(
        prefix + "/imports/{batch_id}/confirm", status_code=202, response_model=BatchOut, tags=["imports"]
    )
    def confirm_import(batch_id: str, ctx: Ctx):
        return queue_import(ctx, batch_id)

    @app.post(
        prefix + "/imports/{batch_id}/retry", status_code=202, response_model=BatchOut, tags=["imports"]
    )
    def retry_import(batch_id: str, ctx: Ctx):
        return queue_import(ctx, batch_id, retry=True)

    @app.get(prefix + "/sites/{site_id}/logs", response_model=Page[LogOut], tags=["traffic"])
    def list_logs(
        site_id: str,
        ctx: Ctx,
        start: AwareDatetime | None = None,
        end: AwareDatetime | None = None,
        client_ip: str | None = None,
        path: str | None = None,
        method: str | None = None,
        status_code: Annotated[int | None, Query(ge=100, le=599)] = None,
        page: PageNumber = 1,
        page_size: PageSize = 20,
        sort: str = "-timestamp",
    ):
        require_site(ctx.session, ctx.user, site_id)
        validate_range(start, end)
        columns = {
            "timestamp": AccessLog.timestamp,
            "status_code": AccessLog.status_code,
            "duration_ms": AccessLog.duration_ms,
        }
        if sort.lstrip("-") not in columns:
            raise APIError(422, "INVALID_SORT", "不支持该排序字段")
        column = columns[sort.lstrip("-")]
        query = (
            select(AccessLog)
            .where(
                *log_conditions(
                    site_id,
                    start,
                    end,
                    ready_batches(ctx.session, site_id),
                    client_ip,
                    path,
                    method,
                    status_code,
                )
            )
            .order_by(column.desc() if sort.startswith("-") else column, AccessLog.id)
        )
        return page_result(ctx.session, query, page, page_size, serialize_log)

    @app.get(prefix + "/logs/{log_id}", response_model=LogOut, tags=["traffic"])
    def get_log(log_id: str, ctx: Ctx):
        log = owned(ctx, AccessLog, log_id)
        if log.batch_id not in ready_batches(ctx.session, log.site_id):
            raise APIError(409, "IMPORT_NOT_READY", "该批次尚未完成导入")
        return serialize_log(log)

    @app.get(prefix + "/sites/{site_id}/metrics", response_model=MetricsOut, tags=["traffic"])
    def metrics(
        site_id: str,
        start: AwareDatetime,
        end: AwareDatetime,
        ctx: Ctx,
        client_ip: str | None = None,
        path: str | None = None,
        bucket_seconds: Annotated[int, Query(ge=60, le=86400)] = 300,
    ):
        require_site(ctx.session, ctx.user, site_id)
        validate_range(start, end)
        return traffic_metrics(
            ctx.session,
            site_id,
            start,
            end,
            ready_batches(ctx.session, site_id),
            client_ip,
            path,
            bucket_seconds,
        )

    @app.get(prefix + "/sites/{site_id}/events", response_model=Page[EventOut], tags=["events"])
    def list_events(
        site_id: str,
        ctx: Ctx,
        start: AwareDatetime | None = None,
        end: AwareDatetime | None = None,
        event_type: str | None = None,
        risk_level: str | None = None,
        review_status: str | None = None,
        page: PageNumber = 1,
        page_size: PageSize = 20,
    ):
        require_site(ctx.session, ctx.user, site_id)
        validate_range(start, end)
        query = select(SecurityEvent).where(
            SecurityEvent.site_id == site_id, SecurityEvent.batch_id.in_(ready_batches(ctx.session, site_id))
        )
        if start is not None:
            query = query.where(SecurityEvent.time_start < end, SecurityEvent.time_end > start)
        for column, value in (
            (SecurityEvent.event_type, event_type),
            (SecurityEvent.risk_level, risk_level),
            (SecurityEvent.review_status, review_status),
        ):
            if value is not None:
                query = query.where(column == value)
        return page_result(
            ctx.session,
            query.order_by(SecurityEvent.time_start.desc(), SecurityEvent.id),
            page,
            page_size,
            serialize_event,
        )

    @app.get(prefix + "/events/{event_id}", response_model=EventOut, tags=["events"])
    def get_event(event_id: str, ctx: Ctx):
        return serialize_event(owned(ctx, SecurityEvent, event_id))

    @app.patch(prefix + "/events/{event_id}/review", response_model=EventOut, tags=["events"])
    def review_event(event_id: str, data: ReviewInput, ctx: Ctx):
        event = owned(ctx, SecurityEvent, event_id)
        event.review_status, event.review_note = data.status, redact(data.note)
        ctx.session.add(
            ReviewRecord(event_id=event.id, user_id=ctx.user.id, status=data.status, note=event.review_note)
        )
        ctx.session.commit()
        return serialize_event(event)

    @app.post(prefix + "/audits", status_code=202, response_model=AuditOut, tags=["audits"])
    def create_audit(
        data: AuditInput, ctx: Ctx, idempotency_key: Annotated[str | None, Header(max_length=128)] = None
    ):
        require_site(ctx.session, ctx.user, data.site_id)
        request_hash = stable_hash(data.model_dump(mode="json"))
        if idempotency_key:
            existing = ctx.session.scalar(
                select(AuditRun).where(
                    AuditRun.user_id == ctx.user.id, AuditRun.idempotency_key == idempotency_key
                )
            )
            if existing:
                if existing.request_hash != request_hash:
                    raise APIError(409, "IDEMPOTENCY_CONFLICT", "同一幂等键对应不同请求")
                return audit_out(ctx.session, existing)
        parent = owned(ctx, AuditRun, data.parent_audit_id) if data.parent_audit_id else None
        if parent and parent.site_id != data.site_id:
            raise APIError(422, "SCOPE_MISMATCH", "追问不能跨网站")
        available = ready_batches(ctx.session, data.site_id)
        batch_ids = list(
            dict.fromkeys(
                data.batch_ids if data.batch_ids is not None else parent.batch_ids if parent else available
            )
        )
        if not batch_ids or not set(batch_ids).issubset(available):
            raise APIError(422, "IMPORT_NOT_READY", "请选择已完成导入的有效日志批次")
        if data.event_id:
            event = owned(ctx, SecurityEvent, data.event_id)
            if (
                event.site_id != data.site_id
                or event.batch_id not in batch_ids
                or event.time_start < data.time_range.start
                or event.time_end > data.time_range.end
            ):
                raise APIError(422, "SCOPE_MISMATCH", "事件与所选网站、批次或时间范围不一致")
        audit_id = uid()
        job = Job(kind="audit", target_id=audit_id)
        ctx.session.add(job)
        ctx.session.flush()
        audit = AuditRun(
            id=audit_id,
            site_id=data.site_id,
            user_id=ctx.user.id,
            job_id=job.id,
            event_id=data.event_id,
            parent_audit_id=data.parent_audit_id,
            question=redact(data.question),
            time_start=data.time_range.start,
            time_end=data.time_range.end,
            batch_ids=batch_ids,
            version_ids=parent.version_ids if parent else active_versions(ctx.session, data.site_id),
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            mode="react" if runtime.settings.model_provider != "disabled" else "rules",
        )
        ctx.session.add(audit)
        try:
            ctx.session.flush()
            append_event(ctx.session, audit.id, "status", {"status": "queued", "mode": audit.mode})
            ctx.session.commit()
        except IntegrityError:
            ctx.session.rollback()
            existing = (
                ctx.session.scalar(
                    select(AuditRun).where(
                        AuditRun.user_id == ctx.user.id, AuditRun.idempotency_key == idempotency_key
                    )
                )
                if idempotency_key
                else None
            )
            if existing and existing.request_hash == request_hash:
                return audit_out(ctx.session, existing)
            raise APIError(409, "IDEMPOTENCY_CONFLICT", "请求冲突，请刷新后重试")
        return audit_out(ctx.session, audit)

    @app.get(prefix + "/audits", response_model=Page[AuditOut], tags=["audits"])
    def list_audits(site_id: str, ctx: Ctx, page: PageNumber = 1, page_size: PageSize = 20):
        require_site(ctx.session, ctx.user, site_id)
        return page_result(
            ctx.session,
            select(AuditRun).where(AuditRun.site_id == site_id).order_by(AuditRun.created_at.desc()),
            page,
            page_size,
            lambda row: audit_out(ctx.session, row),
        )

    @app.get(prefix + "/audits/{audit_id}", response_model=AuditOut, tags=["audits"])
    def get_audit(audit_id: str, ctx: Ctx):
        return audit_out(ctx.session, owned(ctx, AuditRun, audit_id))

    @app.post(prefix + "/audits/{audit_id}/cancel", status_code=202, response_model=AuditOut, tags=["audits"])
    def cancel_audit(audit_id: str, ctx: Ctx):
        audit = owned(ctx, AuditRun, audit_id)
        job = ctx.session.scalar(select(Job).where(Job.id == audit.job_id).with_for_update())
        if job.status not in TERMINAL:
            job.cancel_requested = True
            ctx.session.commit()
        return audit_out(ctx.session, audit)

    @app.get(
        prefix + "/audits/{audit_id}/stream",
        tags=["audits"],
        response_class=StreamingResponse,
        responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
    )
    async def stream_audit(
        audit_id: str,
        request: Request,
        ctx: Ctx,
        after: Annotated[int, Query(ge=0)] = 0,
        last_event_id: Annotated[str | None, Header()] = None,
    ):
        site_id = owned(ctx, AuditRun, audit_id).site_id
        try:
            header_cursor = int(last_event_id or 0)
            if header_cursor < 0:
                raise ValueError()
            cursor = max(after, header_cursor)
        except ValueError as exc:
            raise APIError(422, "INVALID_EVENT_ID", "事件序号必须为非负整数") from exc
        user_id, login_id = ctx.user.id, ctx.login.id
        # Release the dependency's read transaction before a potentially long-lived stream.
        ctx.session.rollback()

        async def generate():
            nonlocal cursor
            heartbeat = time.monotonic()
            while not await request.is_disconnected():
                with runtime.db.session() as session:
                    login_record = session.get(LoginSession, login_id)
                    membership = session.get(SiteMember, {"site_id": site_id, "user_id": user_id})
                    if not login_record or login_record.expires_at <= now() or not membership:
                        return
                    events = list(
                        session.scalars(
                            select(AuditStreamEvent)
                            .where(AuditStreamEvent.audit_id == audit_id, AuditStreamEvent.sequence > cursor)
                            .order_by(AuditStreamEvent.sequence)
                            .limit(100)
                        )
                    )
                    payloads = [(event.sequence, event.event, event.data) for event in events]
                    audit = session.get(AuditRun, audit_id)
                    done = session.get(Job, audit.job_id).status in TERMINAL
                for sequence, kind, data in payloads:
                    cursor = sequence
                    yield f"id: {sequence}\nevent: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
                if done and len(payloads) < 100:
                    return
                if time.monotonic() - heartbeat > 10:
                    yield ": heartbeat\n\n"
                    heartbeat = time.monotonic()
                await asyncio.sleep(0.25)

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get(prefix + "/audits/{audit_id}/report", tags=["audits"])
    def download_report(audit_id: str, ctx: Ctx, format: str = "md"):
        audit = owned(ctx, AuditRun, audit_id)
        if format != "md":
            raise APIError(422, "INVALID_FORMAT", "第一版支持 Markdown 报告")
        if not audit.report:
            raise APIError(409, "REPORT_NOT_READY", "报告尚未生成")
        return Response(
            markdown_report(audit),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="audit-{audit.id}.md"'},
        )

    @app.get(prefix + "/evidence/{evidence_id}", response_model=EvidenceOut, tags=["evidence"])
    def get_evidence(evidence_id: str, ctx: Ctx):
        evidence = owned(ctx, Evidence, evidence_id)
        return {
            "id": evidence.id,
            "site_id": evidence.site_id,
            "audit_id": evidence.audit_id,
            "kind": evidence.kind,
            "payload": evidence.payload,
            "created_at": iso(evidence.created_at),
        }

    async def read_document(file):
        name = Path((file.filename or "document.md").replace("\\", "/")).name
        if Path(name).suffix.lower() not in {".md", ".txt"}:
            raise APIError(422, "INVALID_FORMAT", "知识文档支持 UTF-8 TXT 或 Markdown")
        try:
            content = await file.read(1024 * 1024 + 1)
        finally:
            await file.close()
        if len(content) > 1024 * 1024:
            raise APIError(413, "UPLOAD_TOO_LARGE", "知识文档不得超过 1 MB")
        try:
            value = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise APIError(422, "INVALID_ENCODING", "知识文档必须使用 UTF-8") from exc
        if not value.strip():
            raise APIError(422, "EMPTY_FILE", "知识文档为空")
        return redact(name)[:255], redact(value)

    def add_version(ctx, document, content):
        ctx.session.refresh(document, with_for_update=True)
        version_id = uid()
        job = Job(kind="index", target_id=version_id)
        ctx.session.add(job)
        ctx.session.flush()
        latest = (
            ctx.session.scalar(
                select(func.max(DocumentVersion.version)).where(DocumentVersion.document_id == document.id)
            )
            or 0
        )
        ctx.session.add(
            DocumentVersion(
                id=version_id, document_id=document.id, version=latest + 1, content=content, job_id=job.id
            )
        )
        ctx.session.commit()
        return document_out(ctx.session, document, detail=True)

    @app.post(
        prefix + "/sites/{site_id}/documents", status_code=202, response_model=DocumentOut, tags=["knowledge"]
    )
    async def upload_document(
        site_id: str, ctx: Ctx, file: UploadFile = File(...), category: str = Form("rule")
    ):
        require_site(ctx.session, ctx.user, site_id)
        if category not in {"rule", "interface", "case"}:
            raise APIError(422, "INVALID_CATEGORY", "类别可选 rule、interface、case")
        name, content = await read_document(file)
        document = Document(site_id=site_id, name=name, category=category)
        ctx.session.add(document)
        ctx.session.flush()
        return add_version(ctx, document, content)

    @app.get(prefix + "/sites/{site_id}/documents", response_model=Page[DocumentOut], tags=["knowledge"])
    def list_documents(site_id: str, ctx: Ctx, page: PageNumber = 1, page_size: PageSize = 20):
        require_site(ctx.session, ctx.user, site_id)
        return page_result(
            ctx.session,
            select(Document).where(Document.site_id == site_id).order_by(Document.created_at.desc()),
            page,
            page_size,
            lambda row: document_out(ctx.session, row),
        )

    @app.get(prefix + "/documents/{document_id}", response_model=DocumentOut, tags=["knowledge"])
    def get_document(document_id: str, ctx: Ctx):
        return document_out(ctx.session, owned(ctx, Document, document_id), detail=True)

    @app.post(
        prefix + "/documents/{document_id}/versions",
        status_code=202,
        response_model=DocumentOut,
        tags=["knowledge"],
    )
    async def upload_version(document_id: str, ctx: Ctx, file: UploadFile = File(...)):
        document = owned(ctx, Document, document_id)
        _, content = await read_document(file)
        return add_version(ctx, document, content)

    @app.post(
        prefix + "/documents/{document_id}/reindex",
        status_code=202,
        response_model=DocumentOut,
        tags=["knowledge"],
    )
    def reindex(document_id: str, ctx: Ctx, version_id: str | None = None):
        document = owned(ctx, Document, document_id)
        query = select(DocumentVersion).where(DocumentVersion.document_id == document.id)
        if version_id:
            query = query.where(DocumentVersion.id == version_id)
        version = ctx.session.scalar(query.order_by(DocumentVersion.version.desc()).limit(1))
        if not version:
            raise APIError(404, "NOT_FOUND", "文档版本不存在")
        job = ctx.session.scalar(select(Job).where(Job.id == version.job_id).with_for_update())
        if job.status in TERMINAL:
            job.status, job.error, job.progress = "queued", None, 0
            job.cancel_requested, job.lease_token, job.lease_until = False, None, None
            ctx.session.commit()
        return document_out(ctx.session, document, detail=True)

    return app


def app_factory():
    return create_app()
