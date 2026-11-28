import logging
import threading
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import func, or_, select, update

from .analytics import detect_events
from .db import now
from .errors import Cancelled, LeaseLost
from .knowledge import chunks, embed
from .models import AccessLog, AuditRun, DocumentVersion, ImportBatch, Job, KnowledgeChunk
from .parsing import read_records

logger = logging.getLogger(__name__)
TERMINAL = {"succeeded", "partial", "failed", "cancelled"}


class JobContext:
    def __init__(self, runtime, job_id, token):
        self.runtime, self.job_id, self.token = runtime, job_id, token

    def guard(self, session):
        job = session.scalar(
            select(Job)
            .where(Job.id == self.job_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if not job or job.lease_token != self.token or job.status != "running":
            raise LeaseLost()
        if job.cancel_requested:
            raise Cancelled()
        job.lease_until = now() + timedelta(seconds=self.runtime.settings.lease_seconds)
        job.updated_at = now()
        return job

    def heartbeat(self):
        with self.runtime.db.session.begin() as session:
            self.guard(session)


class JobRunner:
    def __init__(self, runtime):
        self.runtime = runtime
        self.stop_event = threading.Event()
        self.thread = None

    def candidates(self, limit=30):
        with self.runtime.db.session() as session:
            return list(
                session.scalars(
                    select(Job.id)
                    .where(or_(Job.status == "queued", (Job.status == "running") & (Job.lease_until < now())))
                    .order_by(Job.created_at)
                    .limit(limit)
                )
            )

    def run_once(self, job_id=None):
        candidates = [job_id] if job_id else self.candidates(1)
        if not candidates:
            return False
        token = uuid4().hex
        with self.runtime.db.session.begin() as session:
            result = session.execute(
                update(Job)
                .where(
                    Job.id == candidates[0],
                    or_(Job.status == "queued", (Job.status == "running") & (Job.lease_until < now())),
                )
                .values(
                    status="running",
                    lease_token=token,
                    lease_until=now() + timedelta(seconds=self.runtime.settings.lease_seconds),
                    attempts=Job.attempts + 1,
                    updated_at=now(),
                )
            )
            if not result.rowcount:
                return False
            job = session.get(Job, candidates[0])
            kind, target_id = job.kind, job.target_id
        context = JobContext(self.runtime, candidates[0], token)
        status, error = "succeeded", None
        try:
            context.heartbeat()
            if kind == "import":
                status = import_file(context, target_id)
            elif kind == "index":
                status = index_document(context, target_id)
            elif kind == "audit":
                from .agent import run_audit

                status = run_audit(context, target_id)
            else:
                raise ValueError("Unknown job type")
        except Cancelled:
            status = "cancelled"
        except LeaseLost:
            return False
        except Exception:
            logger.exception("Job %s failed", candidates[0])
            status, error = "failed", "后台处理失败，可重试；详情请按任务 ID 查询服务端日志。"
        with self.runtime.db.session.begin() as session:
            job = session.scalar(select(Job).where(Job.id == candidates[0]).with_for_update())
            if job.lease_token != token or job.status != "running":
                return False
            if job.cancel_requested:
                status = "cancelled"
            job.status, job.error, job.updated_at = status, error, now()
            job.progress = 100 if status in {"succeeded", "partial"} else job.progress
            job.lease_until, job.lease_token = None, None
            if kind == "audit":
                from .agent import append_event

                audit = session.get(AuditRun, target_id)
                if audit.report is not None:
                    audit.report = {**audit.report, "status": status}
                append_event(session, target_id, "status", {"status": status, "error": error})
                if status == "failed":
                    append_event(session, target_id, "error", {"message": error})
        return True

    def start(self):
        def loop():
            while not self.stop_event.is_set():
                try:
                    worked = self.run_once()
                except Exception:
                    logger.exception("Worker polling failed")
                    worked = False
                if not worked:
                    self.stop_event.wait(0.25)

        self.thread = threading.Thread(target=loop, name="audit-local-worker", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=self.runtime.settings.model_request_timeout + 5)


def import_file(context, batch_id):
    runtime = context.runtime
    with runtime.db.session() as session:
        batch = session.get(ImportBatch, batch_id)
        file_path = runtime.settings.data_dir / "uploads" / batch.file_key
        log_format, timezone = batch.log_format, batch.timezone
    errors, pending, total, failed = [], [], 0, 0

    def flush():
        with runtime.db.session.begin() as session:
            job = context.guard(session)
            if pending:
                existing = set(
                    session.scalars(
                        select(AccessLog.source_line).where(
                            AccessLog.batch_id == batch_id,
                            AccessLog.source_line.in_([r["source_line"] for r in pending]),
                        )
                    )
                )
                session.add_all(
                    [
                        AccessLog(site_id=batch.site_id, batch_id=batch_id, **record)
                        for record in pending
                        if record["source_line"] not in existing
                    ]
                )
            session.flush()
            current = session.get(ImportBatch, batch_id)
            current.total_lines, current.failed_count, current.errors = total, failed, list(errors)
            current.success_count = session.scalar(
                select(func.count()).select_from(AccessLog).where(AccessLog.batch_id == batch_id)
            )
            job.progress = min(95, int(100 * total / max(batch.total_lines, total, 1)))
        pending.clear()

    for _, record, error in read_records(file_path, log_format, timezone, runtime.settings.max_line_chars):
        total += 1
        if error:
            failed += 1
            if len(errors) < 20:
                errors.append(error)
        else:
            pending.append(record)
        if total % 500 == 0:
            flush()
    flush()
    with runtime.db.session.begin() as session:
        context.guard(session)
        batch = session.get(ImportBatch, batch_id)
        batch.time_start, batch.time_end = session.execute(
            select(func.min(AccessLog.timestamp), func.max(AccessLog.timestamp)).where(
                AccessLog.batch_id == batch_id
            )
        ).one()
        if not batch.success_count:
            raise ValueError("No valid log records")
        detect_events(session, batch, runtime.settings)
    return "partial" if failed else "succeeded"


def index_document(context, version_id):
    runtime = context.runtime
    with runtime.db.session() as session:
        version = session.get(DocumentVersion, version_id)
        document_id = version.document_id
        from .models import Document

        site_id = session.get(Document, document_id).site_id
        content = version.content
    pieces = list(chunks(content))
    if not pieces:
        raise ValueError("Empty document")
    for index, piece in enumerate(pieces):
        context.heartbeat()
        vector = embed(runtime.settings, [piece["content"]]) if runtime.settings.embedding_model else None
        with runtime.db.session.begin() as session:
            job = context.guard(session)
            existing = session.scalar(
                select(KnowledgeChunk).where(
                    KnowledgeChunk.version_id == version_id, KnowledgeChunk.position == piece["position"]
                )
            )
            if existing:
                existing.embedding = vector[0] if vector else None
            else:
                session.add(
                    KnowledgeChunk(
                        site_id=site_id,
                        version_id=version_id,
                        embedding=vector[0] if vector else None,
                        **piece,
                    )
                )
            job.progress = int((index + 1) * 100 / len(pieces))
    with runtime.db.session.begin() as session:
        context.guard(session)
        version = session.get(DocumentVersion, version_id)
        version.embedding_model = runtime.settings.embedding_model or None
        version.retrieval_mode = "hybrid" if runtime.settings.embedding_model else "keyword"
    return "succeeded"
