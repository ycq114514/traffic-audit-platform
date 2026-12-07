import hashlib
import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import Integer, case, cast, func, select

from .models import AccessLog, Evidence, ImportBatch, Job, SecurityEvent
from .schemas import iso

COMPLETE = ("succeeded", "partial")


def ready_batches(session, site_id):
    return list(
        session.scalars(
            select(ImportBatch.id)
            .join(Job, Job.id == ImportBatch.job_id)
            .where(ImportBatch.site_id == site_id, ImportBatch.confirmed.is_(True), Job.status.in_(COMPLETE))
        )
    )


def log_conditions(
    site_id, start=None, end=None, batch_ids=None, client_ip=None, path=None, method=None, status_code=None
):
    conditions = [AccessLog.site_id == site_id]
    if batch_ids is not None:
        conditions.append(AccessLog.batch_id.in_(batch_ids))
    if start is not None:
        conditions.append(AccessLog.timestamp >= start)
    if end is not None:
        conditions.append(AccessLog.timestamp < end)
    for field, value in (
        ("client_ip", client_ip),
        ("path", path),
        ("method", method),
        ("status_code", status_code),
    ):
        if value is not None:
            conditions.append(getattr(AccessLog, field) == value)
    return conditions


def serialize_log(row):
    return {
        "id": row.id,
        "site_id": row.site_id,
        "batch_id": row.batch_id,
        "timestamp": iso(row.timestamp),
        "original_time": row.original_time,
        "client_ip": row.client_ip,
        "method": row.method,
        "path": row.path,
        "status_code": row.status_code,
        "response_bytes": row.response_bytes,
        "duration_ms": row.duration_ms,
        "user_agent": row.user_agent,
        "source_line": row.source_line,
    }


def epoch_bucket(session, seconds):
    if session.bind.dialect.name == "sqlite":
        epoch = cast(func.strftime("%s", AccessLog.timestamp), Integer)
    else:
        epoch = func.extract("epoch", AccessLog.timestamp)
    return cast(func.floor(epoch / seconds), Integer) * seconds


def traffic_metrics(session, site_id, start, end, batch_ids, client_ip=None, path=None, bucket_seconds=300):
    # Keep chart responses bounded even for a year-long investigation.
    bucket_seconds = max(bucket_seconds, int(((end - start).total_seconds() / 1000 + 59) // 60) * 60)
    conditions = log_conditions(site_id, start, end, batch_ids, client_ip, path)
    total, unique, errors4, errors5, avg_ms, duration_count = session.execute(
        select(
            func.count(),
            func.count(func.distinct(AccessLog.client_ip)),
            func.sum(case((AccessLog.status_code.between(400, 499), 1), else_=0)),
            func.sum(case((AccessLog.status_code >= 500, 1), else_=0)),
            func.avg(AccessLog.duration_ms),
            func.count(AccessLog.duration_ms),
        )
        .select_from(AccessLog)
        .where(*conditions)
    ).one()
    bucket = epoch_bucket(session, bucket_seconds)
    trend = [
        {"timestamp": datetime.fromtimestamp(timestamp, UTC).isoformat(), "request_count": count}
        for timestamp, count in session.execute(
            select(bucket, func.count()).where(*conditions).group_by(bucket).order_by(bucket)
        )
    ]

    def ranking(column, limit=10):
        return [
            {"value": value, "request_count": count}
            for value, count in session.execute(
                select(column, func.count())
                .where(*conditions)
                .group_by(column)
                .order_by(func.count().desc(), column)
                .limit(limit)
            )
        ]

    return {
        "request_count": total,
        "unique_ip_count": unique,
        "http_4xx_ratio": (errors4 or 0) / total if total else None,
        "http_5xx_ratio": (errors5 or 0) / total if total else None,
        "average_duration_ms": avg_ms,
        "duration_sample_count": duration_count,
        "unavailable_metrics": [] if duration_count else ["日志没有响应耗时样本"],
        "trend": trend,
        "bucket_seconds": bucket_seconds,
        "status_distribution": ranking(AccessLog.status_code, None),
        "top_paths": ranking(AccessLog.path),
        "top_ips": ranking(AccessLog.client_ip),
        "scope": {
            "site_id": site_id,
            "start": iso(start),
            "end": iso(end),
            "batch_ids": batch_ids,
            "client_ip": client_ip,
            "path": path,
        },
        "truncated": False,
    }


def compare_baseline(session, audit, client_ip=None, path=None):
    # Use the same frozen batch set; never include imports completed after the audit was created.
    current_conditions = log_conditions(
        audit.site_id, audit.time_start, audit.time_end, audit.batch_ids, client_ip, path
    )
    current = session.scalar(select(func.count()).select_from(AccessLog).where(*current_conditions))
    windows = []
    for days in range(1, 8):
        start = audit.time_start - timedelta(days=days)
        end = audit.time_end - timedelta(days=days)
        conditions = log_conditions(audit.site_id, start, end, audit.batch_ids, client_ip, path)
        count = session.scalar(select(func.count()).select_from(AccessLog).where(*conditions))
        windows.append({"start": iso(start), "end": iso(end), "observed_request_count": count})
    return {
        "current_request_count": current,
        "historical_windows": windows,
        "baseline_request_count": None,
        "growth_ratio": None,
        "limitation": "离线日志无法证明历史窗口采集完整性；仅展示观测值，不计算可靠增长率。",
        "scope": {
            "site_id": audit.site_id,
            "batch_ids": audit.batch_ids,
            "start": iso(audit.time_start),
            "end": iso(audit.time_end),
            "client_ip": client_ip,
            "path": path,
        },
        "truncated": False,
    }


def detect_events(session, batch, settings):
    """Deterministic per-batch, UTC one-minute windows; retries do not duplicate events."""
    window = epoch_bucket(session, 60)
    base = [AccessLog.batch_id == batch.id, AccessLog.site_id == batch.site_id]
    grouped = list(
        session.execute(
            select(
                window,
                AccessLog.client_ip,
                func.count(),
                func.count(func.distinct(AccessLog.path)),
                func.sum(case((AccessLog.status_code == 404, 1), else_=0)),
            )
            .where(*base)
            .group_by(window, AccessLog.client_ip)
        )
    )

    def create(event_type, title, timestamp, subject, actual, threshold, dimension, risk="medium"):
        rule = {
            "name": event_type,
            "version": "1",
            "window_seconds": 60,
            "dimension": dimension,
            "actual": actual,
            "threshold": threshold,
            "scope": "single_import_batch",
            "batch_id": batch.id,
        }
        fingerprint = hashlib.sha256(f"{batch.id}:{event_type}:{timestamp}:{subject}".encode()).hexdigest()
        if session.scalar(
            select(SecurityEvent.id).where(
                SecurityEvent.site_id == batch.site_id, SecurityEvent.fingerprint == fingerprint
            )
        ):
            return
        start = datetime.fromtimestamp(timestamp, UTC)
        filters = {dimension: subject}
        evidence = Evidence(
            site_id=batch.site_id,
            kind="statistics",
            payload={
                "rule": rule,
                "scope": {
                    "start": iso(start),
                    "end": iso(start + timedelta(minutes=1)),
                    "batch_ids": [batch.id],
                    **filters,
                },
                "truncated": False,
            },
        )
        session.add(evidence)
        session.flush()
        session.add(
            SecurityEvent(
                site_id=batch.site_id,
                batch_id=batch.id,
                fingerprint=fingerprint,
                event_type=event_type,
                title=title,
                risk_level=risk,
                time_start=start,
                time_end=start + timedelta(minutes=1),
                client_ip=subject if dimension == "client_ip" else None,
                path=subject if dimension == "path" else None,
                rule=rule,
                evidence_ids=[evidence.id],
            )
        )

    for timestamp, ip, count, paths, missing in grouped:
        if count >= settings.high_frequency_threshold:
            create(
                "high_frequency",
                "来源 IP 高频访问",
                timestamp,
                ip,
                {"request_count": count},
                {"request_count": settings.high_frequency_threshold},
                "client_ip",
            )
        if paths >= settings.scan_path_threshold and missing / count >= 0.6:
            create(
                "path_scan",
                "疑似自动化路径扫描",
                timestamp,
                ip,
                {"distinct_paths": paths, "http_404_ratio": missing / count},
                {"distinct_paths": settings.scan_path_threshold, "http_404_ratio": 0.6},
                "client_ip",
            )
    for timestamp, path, count, errors in session.execute(
        select(
            window, AccessLog.path, func.count(), func.sum(case((AccessLog.status_code >= 500, 1), else_=0))
        )
        .where(*base)
        .group_by(window, AccessLog.path)
    ):
        if count >= settings.interface_min_requests and errors / count >= settings.interface_error_ratio:
            create(
                "interface_errors",
                "接口服务端错误率异常",
                timestamp,
                path,
                {"request_count": count, "http_5xx_ratio": errors / count},
                {
                    "request_count": settings.interface_min_requests,
                    "http_5xx_ratio": settings.interface_error_ratio,
                },
                "path",
            )


def stable_hash(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()
