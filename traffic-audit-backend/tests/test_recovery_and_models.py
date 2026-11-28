import json
from datetime import timedelta

import httpx
import pytest
from conftest import audit_input, imported, record, run_all, upload
from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql

from audit_backend import agent
from audit_backend.analytics import traffic_metrics
from audit_backend.db import now
from audit_backend.models import AuditRun, AuditStep, Evidence, ImportBatch, Job, KnowledgeChunk
from audit_backend.runtime import Runtime


def test_checkpoint_and_tool_cache_survive_interruption_after_tool_commit(env, monkeypatch):
    client, runtime, site = env
    imported(env, [record()])
    audit = client.post("/api/v1/audits", json=audit_input(site)).json()
    original = agent.execute_tool

    def crash_after_commit(*args, **kwargs):
        original(*args, **kwargs)
        raise SystemExit("Simulated process exit")

    monkeypatch.setattr(agent, "execute_tool", crash_after_commit)
    with pytest.raises(SystemExit):
        runtime.jobs.run_once()
    with runtime.db.session.begin() as session:
        run = session.get(AuditRun, audit["id"])
        job = session.get(Job, run.job_id)
        assert job.status == "running"
        job.lease_until = now() - timedelta(seconds=1)
    monkeypatch.setattr(agent, "execute_tool", original)
    restarted = Runtime(runtime.settings)
    assert restarted.jobs.run_once()
    result = client.get(f"/api/v1/audits/{audit['id']}").json()
    assert result["status"] == "succeeded", result
    with runtime.db.session() as session:
        assert (
            session.scalar(
                select(func.count()).select_from(AuditStep).where(AuditStep.audit_id == audit["id"])
            )
            == 5
        )
        assert (
            session.scalar(select(func.count()).select_from(Evidence).where(Evidence.audit_id == audit["id"]))
            == 5
        )
    restarted.db.engine.dispose()


def test_running_cancellation_stops_before_next_step(env, monkeypatch):
    client, runtime, site = env
    imported(env, [record()])
    audit = client.post("/api/v1/audits", json=audit_input(site)).json()
    original = agent.execute_tool

    def cancel_after_tool(*args, **kwargs):
        result = original(*args, **kwargs)
        with runtime.db.session.begin() as session:
            run = session.get(AuditRun, audit["id"])
            session.get(Job, run.job_id).cancel_requested = True
        return result

    monkeypatch.setattr(agent, "execute_tool", cancel_after_tool)
    run_all(runtime)
    result = client.get(f"/api/v1/audits/{audit['id']}").json()
    assert result["status"] == "cancelled"
    assert result["report"] is None
    with runtime.db.session() as session:
        assert (
            session.scalar(
                select(func.count()).select_from(AuditStep).where(AuditStep.audit_id == audit["id"])
            )
            == 1
        )


def test_mocked_ollama_transport_drives_multiple_actions(env, monkeypatch):
    client, runtime, site = env
    imported(env, [record()])
    runtime.settings.model_provider = "ollama"
    runtime.settings.chat_model = "fixture-model"
    requests = []

    def handler(request):
        assert request.url.path == "/api/chat"
        body = json.loads(request.content)
        requests.append(body)
        assert body["model"] == "fixture-model"
        assert body["stream"] is False
        assert "properties" in body["format"]
        observations = json.loads(body["messages"][1]["content"])["observations"]
        if len(observations) == 1:
            decision = {"action": "tool", "tool": "query_logs", "arguments": {"limit": 3}}
        else:
            decision = {
                "action": "finish",
                "report": {
                    "summary": "已核查日志样本与完整统计。",
                    "risk_level": "unknown",
                    "findings": [
                        {
                            "id": "f",
                            "title": "流量核查",
                            "facts": ["调查已取得统计和日志样本。"],
                            "assessment": "仍需业务复核。",
                            "evidence_ids": [o["evidence_id"] for o in observations],
                        }
                    ],
                    "limitations": [],
                    "recommendations": [],
                },
            }
        return httpx.Response(200, json={"message": {"content": json.dumps(decision)}})

    original_client = httpx.Client
    monkeypatch.setattr(
        agent.httpx,
        "Client",
        lambda **kwargs: original_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    audit = client.post("/api/v1/audits", json=audit_input(site)).json()
    run_all(runtime)
    result = client.get(f"/api/v1/audits/{audit['id']}").json()
    assert result["status"] == "succeeded", result
    assert result["analysis_mode"] == "react"
    assert len(requests) == 2


def test_hybrid_retrieval_branch_with_explicit_embedding_fixture(env, monkeypatch):
    from audit_backend import jobs, knowledge

    client, runtime, site = env
    imported(env, [record()])
    runtime.settings.embedding_model = "fixture-embedding"
    runtime.settings.embedding_dimensions = 3

    def vectors(settings, texts):
        return [[1.0, 0.1, 0.0] for _ in texts]

    monkeypatch.setattr(jobs, "embed", vectors)
    monkeypatch.setattr(knowledge, "embed", vectors)
    response = client.post(
        f"/api/v1/sites/{site}/documents",
        files={"file": ("rule.md", "# 路径扫描\n批量探测不同路径，需要核查。".encode())},
    )
    assert response.status_code == 202
    run_all(runtime)
    audit = client.post("/api/v1/audits", json=audit_input(site)).json()
    run_all(runtime)
    with runtime.db.session() as session:
        step = session.scalar(
            select(AuditStep).where(AuditStep.audit_id == audit["id"], AuditStep.tool == "search_knowledge")
        )
        assert step.result["retrieval_mode"] == "hybrid"
        assert step.result["items"]


def test_postgres_vector_comparator_compiles():
    statement = select(KnowledgeChunk.id).order_by(KnowledgeChunk.embedding.cosine_distance([1.0, 0.0, 0.0]))
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "<=>" in sql


def test_parser_errors_do_not_echo_invalid_sensitive_values(env):
    batch = upload(env, [record(timestamp="password=NEVER_RETURN_THIS")])
    assert batch["failed_count"] == 1
    assert "NEVER_RETURN_THIS" not in str(batch)


def test_chart_points_are_bounded_for_large_time_range(env):
    client, runtime, site = env
    imported(env, [record()])
    with runtime.db.session() as session:
        from datetime import UTC, datetime

        result = traffic_metrics(
            session,
            site,
            datetime(2026, 1, 1, tzinfo=UTC),
            datetime(2026, 12, 31, tzinfo=UTC),
            [],
            bucket_seconds=60,
        )
    assert result["bucket_seconds"] > 60


def test_duplicate_rules_not_created_after_partial_import_retry(env):
    client, runtime, site = env
    batch = imported(env, [record(path=f"/probe/{index}", status_code=404) for index in range(6)], ["broken"])
    before = client.get(f"/api/v1/sites/{site}/events").json()["total"]
    assert before == 2
    client.post(f"/api/v1/imports/{batch['id']}/retry")
    run_all(runtime)
    assert client.get(f"/api/v1/sites/{site}/events").json()["total"] == before


def test_nonexpired_job_cannot_be_claimed_by_second_worker(env):
    client, runtime, site = env
    batch = upload(env, [record()])
    client.post(f"/api/v1/imports/{batch['id']}/confirm")
    with runtime.db.session.begin() as session:
        job = session.get(Job, session.get(ImportBatch, batch["id"]).job_id)
        job.status, job.lease_token, job.lease_until = "running", "first-worker", now() + timedelta(minutes=5)
        job_id = job.id
    assert runtime.jobs.run_once(job_id) is False
