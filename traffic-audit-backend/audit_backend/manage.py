import argparse
import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select

from .config import Settings
from .models import Document, DocumentVersion, ImportBatch, Job, Site, SiteMember, User, uid
from .runtime import Runtime
from .security import bootstrap_admin


def seed_demo(runtime):
    with runtime.db.session.begin() as session:
        existing = session.scalar(select(Site).where(Site.domain == "demo.local"))
        if existing:
            return existing.id
        user = session.scalar(select(User).where(User.username == runtime.settings.admin_username))
        site = Site(name="演示网站", domain="demo.local", timezone="Asia/Hong_Kong", log_format="jsonl")
        session.add(site)
        session.flush()
        session.add(SiteMember(site_id=site.id, user_id=user.id))
        timestamp = datetime(2026, 11, 10, tzinfo=UTC)
        lines = []
        for index in range(160):
            lines.append(
                json.dumps(
                    {
                        "timestamp": (timestamp + timedelta(seconds=index % 50)).isoformat(),
                        "client_ip": "192.0.2.10",
                        "method": "GET",
                        "path": f"/probe/{index}?token=do-not-store",
                        "status_code": 404,
                        "response_bytes": 120,
                        "duration_ms": 8,
                        "user_agent": "audit-demo",
                    }
                )
            )
        for index in range(25):
            lines.append(
                json.dumps(
                    {
                        "timestamp": (timestamp + timedelta(seconds=index)).isoformat(),
                        "client_ip": "198.51.100.8",
                        "method": "GET",
                        "path": "/api/report",
                        "status_code": 503,
                        "duration_ms": 420,
                    }
                )
            )
        lines.append("deliberately invalid demo line")
        content = ("\n".join(lines) + "\n").encode()
        key, batch_id = uid() + ".log", uid()
        (runtime.settings.data_dir / "uploads" / key).write_bytes(content)
        job = Job(kind="import", target_id=batch_id)
        session.add(job)
        session.flush()
        session.add(
            ImportBatch(
                id=batch_id,
                site_id=site.id,
                filename="demo.jsonl",
                file_key=key,
                sha256=hashlib.sha256(content).hexdigest(),
                timezone=site.timezone,
                log_format="jsonl",
                confirmed=True,
                job_id=job.id,
                total_lines=len(lines),
            )
        )
        doc = Document(site_id=site.id, name="路径扫描审计规则.md", category="rule")
        session.add(doc)
        session.flush()
        version_id = uid()
        index_job = Job(kind="index", target_id=version_id)
        session.add(index_job)
        session.flush()
        session.add(
            DocumentVersion(
                id=version_id,
                document_id=doc.id,
                version=1,
                job_id=index_job.id,
                content="# 路径扫描\n短时间探测大量不同路径且 404 比例较高时，记录为疑似路径扫描。\n"
                "先核对授权测试任务，不能仅凭规则判定攻击成功。\n"
                "# 接口异常\n接口 5xx 比例上升可能源于后端故障，需要检查应用日志。",
            )
        )
    if runtime.settings.task_mode != "celery":
        while runtime.jobs.run_once():
            pass
    return site.id


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init-db", "seed-demo", "worker", "export-openapi"])
    parser.add_argument("--output", default="openapi.json")
    args = parser.parse_args()
    settings = Settings()
    runtime = Runtime(settings)
    if args.command == "export-openapi":
        from .main import create_app

        app = create_app(settings)
        Path(args.output).write_text(
            json.dumps(app.openapi(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"OpenAPI written to {args.output}")
    elif args.command == "init-db":
        from alembic import command
        from alembic.config import Config

        root = Path(__file__).resolve().parent.parent
        config = Config(str(root / "alembic.ini"))
        config.set_main_option("script_location", str(root / "migrations"))
        command.upgrade(config, "head")
        bootstrap_admin(runtime)
        print("Database initialized. Existing user passwords are preserved.")
    elif args.command == "seed-demo":
        runtime.db.initialize()
        bootstrap_admin(runtime)
        print(f"Demo site: {seed_demo(runtime)}")
    else:
        runtime.jobs.start()
        print("Local database worker started. Press Ctrl+C to stop.")
        try:
            runtime.jobs.stop_event.wait()
        except KeyboardInterrupt:
            runtime.jobs.stop()


if __name__ == "__main__":
    main()
