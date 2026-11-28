from datetime import timedelta

from conftest import audit_input, imported, record, run_all, upload
from sqlalchemy import select

from audit_backend.db import now
from audit_backend.models import AuditRun, AuditStep, DocumentVersion, ImportBatch, Job


def create_audit(env, **changes):
    client, _, site = env
    response = client.post(
        "/api/v1/audits", json=audit_input(site, **changes), headers={"Idempotency-Key": "audit-test"}
    )
    assert response.status_code == 202, response.text
    return response.json()


def test_end_to_end_audit_report_citations_sse_and_baseline(env):
    client, runtime, site = env
    imported(env, [record(path=f"/probe/{i}", status_code=404) for i in range(6)])
    doc = client.post(
        f"/api/v1/sites/{site}/documents",
        files={
            "file": (
                "rule.md",
                "# 路径扫描\n短时间请求多个不同路径且404比例高，需要核对授权扫描任务。".encode(),
            )
        },
    ).json()
    run_all(runtime)
    assert client.get(f"/api/v1/documents/{doc['id']}").json()["versions"][0]["status"] == "succeeded"
    audit = create_audit(env)
    assert audit["status"] == "queued"
    run_all(runtime)
    result = client.get(f"/api/v1/audits/{audit['id']}").json()
    assert result["status"] == "succeeded", result
    assert result["analysis_mode"] == "rules"
    assert result["report"]["findings"]
    assert any("未完成大模型" in text for text in result["report"]["limitations"])
    for finding in result["report"]["findings"]:
        for evidence_id in finding["evidence_ids"]:
            evidence = client.get(f"/api/v1/evidence/{evidence_id}")
            assert evidence.status_code == 200
            assert evidence.json()["audit_id"] == audit["id"]
    with runtime.db.session() as session:
        baseline = session.scalar(
            select(AuditStep).where(AuditStep.audit_id == audit["id"], AuditStep.tool == "compare_baseline")
        )
        assert baseline.result["growth_ratio"] is None
        knowledge = session.scalar(
            select(AuditStep).where(AuditStep.audit_id == audit["id"], AuditStep.tool == "search_knowledge")
        )
        assert knowledge.result["items"]
    stream = client.get(f"/api/v1/audits/{audit['id']}/stream")
    assert "event: report_ready" in stream.text
    assert "event: status" in stream.text
    assert '"status": "succeeded"' in stream.text
    cursor = result["last_event_id"]
    assert client.get(f"/api/v1/audits/{audit['id']}/stream", params={"after": cursor}).text == ""
    earlier = client.get(f"/api/v1/audits/{audit['id']}/stream", headers={"Last-Event-ID": str(cursor - 1)})
    assert earlier.text.count("id: ") == 1
    export = client.get(f"/api/v1/audits/{audit['id']}/report")
    assert export.status_code == 200
    assert "网站流量审计报告" in export.text


def test_idempotency_and_conflicting_payload(env):
    client, _, site = env
    imported(env, [record()])
    audit = create_audit(env)
    duplicate = client.post(
        "/api/v1/audits", json=audit_input(site), headers={"Idempotency-Key": "audit-test"}
    )
    assert duplicate.json()["id"] == audit["id"]
    conflict = client.post(
        "/api/v1/audits",
        json=audit_input(site, question="different"),
        headers={"Idempotency-Key": "audit-test"},
    )
    assert conflict.status_code == 409


def test_fixed_batch_snapshot_excludes_later_import(env):
    client, runtime, _ = env
    initial = imported(env, [record()])
    audit = create_audit(env)
    later = upload(env, [record(path="/later"), record(path="/later2")])
    client.post(f"/api/v1/imports/{later['id']}/confirm")
    with runtime.db.session() as session:
        later_job = session.get(ImportBatch, later["id"]).job_id
    runtime.jobs.run_once(later_job)
    run_all(runtime)
    result = client.get(f"/api/v1/audits/{audit['id']}").json()
    assert result["batch_ids"] == [initial["id"]]
    assert "匹配请求 1 次" in result["report"]["findings"][0]["facts"][0]


def test_document_version_snapshot_and_old_evidence_remain(env):
    client, runtime, site = env
    imported(env, [record()])
    doc = client.post(
        f"/api/v1/sites/{site}/documents",
        files={"file": ("rule.md", "# 路径扫描\n旧版本路径扫描规则".encode())},
    ).json()
    run_all(runtime)
    old_version = doc["versions"][0]["id"]
    audit = create_audit(env)
    changed = client.post(
        f"/api/v1/documents/{doc['id']}/versions",
        files={"file": ("rule.md", "# 路径扫描\n新版本完全不同的规则".encode())},
    ).json()
    new_version = changed["versions"][0]["id"]
    with runtime.db.session() as session:
        job_id = session.get(DocumentVersion, new_version).job_id
    runtime.jobs.run_once(job_id)
    run_all(runtime)
    with runtime.db.session() as session:
        current = session.get(AuditRun, audit["id"])
        assert current.version_ids == [old_version]
        step = session.scalar(
            select(AuditStep).where(AuditStep.audit_id == audit["id"], AuditStep.tool == "search_knowledge")
        )
        assert all(item["version_id"] == old_version for item in step.result["items"])


def test_queued_cancellation_acknowledged_by_worker(env):
    client, runtime, _ = env
    imported(env, [record()])
    audit = create_audit(env)
    response = client.post(f"/api/v1/audits/{audit['id']}/cancel")
    assert response.json()["cancel_requested"] is True
    assert response.json()["status"] == "queued"
    run_all(runtime)
    assert client.get(f"/api/v1/audits/{audit['id']}").json()["status"] == "cancelled"


def test_abandoned_worker_lease_is_recovered(env):
    client, runtime, _ = env
    imported(env, [record()])
    audit = create_audit(env)
    with runtime.db.session.begin() as session:
        job = session.get(Job, session.get(AuditRun, audit["id"]).job_id)
        job.status, job.lease_token, job.lease_until = "running", "old-worker", now() - timedelta(seconds=1)
    run_all(runtime)
    result = client.get(f"/api/v1/audits/{audit['id']}").json()
    assert result["status"] == "succeeded", result


def test_model_driven_loop_and_invalid_citation_fallback(env, monkeypatch):
    client, runtime, _ = env
    imported(env, [record()])
    runtime.settings.model_provider = "ollama"
    runtime.settings.chat_model = "test-model"

    def decide(settings, audit, state, timeout):
        return {
            "action": "finish",
            "report": {
                "summary": "模型审计样例",
                "risk_level": "unknown",
                "findings": [
                    {
                        "id": "f1",
                        "title": "范围统计",
                        "facts": ["已查询匹配请求。"],
                        "assessment": "需要核查",
                        "evidence_ids": [state["observations"][0]["evidence_id"]],
                    }
                ],
                "limitations": [],
                "recommendations": [],
            },
        }

    monkeypatch.setattr("audit_backend.agent.model_decision", decide)
    audit = create_audit(env)
    run_all(runtime)
    result = client.get(f"/api/v1/audits/{audit['id']}").json()
    assert result["analysis_mode"] == "react"
    assert result["status"] == "succeeded"


def test_nonexistent_model_citation_causes_explicit_partial_fallback(env, monkeypatch):
    client, runtime, _ = env
    imported(env, [record()])
    runtime.settings.model_provider = "ollama"
    runtime.settings.chat_model = "test-model"

    def invalid(settings, audit, state, timeout):
        return {
            "action": "finish",
            "report": {
                "summary": "invalid",
                "risk_level": "high",
                "findings": [
                    {
                        "id": "f",
                        "title": "invalid",
                        "facts": [],
                        "assessment": "invalid",
                        "evidence_ids": ["made-up-evidence"],
                    }
                ],
                "limitations": [],
                "recommendations": [],
            },
        }

    monkeypatch.setattr("audit_backend.agent.model_decision", invalid)
    audit = create_audit(env)
    run_all(runtime)
    result = client.get(f"/api/v1/audits/{audit['id']}").json()
    assert result["analysis_mode"] == "react_fallback"
    assert result["status"] == "partial"
    assert "made-up-evidence" not in str(result["report"])


def test_budget_exhaustion_returns_partial_report(env):
    client, runtime, _ = env
    imported(env, [record()])
    runtime.settings.max_tool_calls = 1
    audit = create_audit(env)
    run_all(runtime)
    response = client.get(f"/api/v1/audits/{audit['id']}").json()
    assert response["status"] == "partial"
    assert response["report"]["findings"]


def test_event_scope_mismatch_rejected(env):
    client, _, site = env
    imported(env, [record(path=f"/probe/{i}", status_code=404) for i in range(6)])
    event = client.get(f"/api/v1/sites/{site}/events").json()["items"][0]
    response = client.post(
        "/api/v1/audits",
        json=audit_input(
            site,
            event_id=event["id"],
            time_range={"start": "2026-11-10T02:00:00Z", "end": "2026-11-10T03:00:00Z"},
        ),
    )
    assert response.status_code == 422
