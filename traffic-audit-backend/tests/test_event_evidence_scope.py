from datetime import timedelta

import pytest
from conftest import audit_input, imported, record, run_all
from sqlalchemy import select

from audit_backend import agent
from audit_backend.analytics import stable_hash
from audit_backend.db import now
from audit_backend.models import AuditRun, AuditStep, Job


@pytest.fixture
def traffic(env):
    imported(
        env,
        [record()]
        + [record(client_ip="192.0.2.20", path="/health", status_code=503) for _ in range(6)]
        + [record(client_ip="192.0.2.30", path="/other", status_code=503) for _ in range(5)]
        + [record(client_ip="2001:db8::15", path="/", status_code=503) for _ in range(5)],
    )
    return env


def event_steps(runtime, audit_id):
    with runtime.db.session() as session:
        return list(
            session.scalars(
                select(AuditStep).where(
                    AuditStep.audit_id == audit_id, AuditStep.tool == "get_event_evidence"
                )
            )
        )


@pytest.mark.parametrize(
    ("question", "ip", "path", "types"),
    [
        ("核查 192.0.2.10", "192.0.2.10", None, []),
        ("核查 192.0.2.20", "192.0.2.20", None, ["high_frequency"]),
        ("核查 /health", None, "/health", ["interface_errors"]),
        ("核查 192.0.2.20 的 /health", "192.0.2.20", "/health", []),
        ("核查 2001:0DB8:0:0:0:0:0:15 的访问", "2001:db8::15", None, ["high_frequency"]),
        ("核查根路径 / 的访问", None, "/", ["interface_errors"]),
    ],
)
def test_free_audit_scopes_both_event_snapshot_and_report(traffic, question, ip, path, types):
    client, runtime, site = traffic
    audit = client.post("/api/v1/audits", json=audit_input(site, question=question)).json()
    run_all(runtime)
    report = client.get(f"/api/v1/audits/{audit['id']}").json()["report"]
    (step,) = event_steps(runtime, audit["id"])
    result = client.get(f"/api/v1/evidence/{step.evidence_id}").json()["payload"]
    assert (result["scope"]["client_ip"], result["scope"]["path"]) == (ip, path)
    assert [row["event_type"] for row in result["items"]] == types
    assert all((row["client_ip"], row["path"]) == (ip, path) for row in result["items"])
    assert [f["id"] for f in report["findings"][1:]] == [row["id"] for row in result["items"]]


@pytest.mark.parametrize("from_event", [True, False])
def test_event_lookup_inherits_audit_focus_in_react(traffic, monkeypatch, from_event):
    client, runtime, site = traffic
    events = client.get(f"/api/v1/sites/{site}/events").json()["items"]
    target = next(row for row in events if row["path"] == "/health")
    runtime.settings.model_provider = "ollama"

    def model(settings, audit, state, timeout):
        if len(state["observations"]) == 1:
            return {"action": "tool", "tool": "get_event_evidence", "arguments": {}}
        raise ValueError("Switch to rules")

    monkeypatch.setattr(agent, "model_decision", model)
    payload = (
        audit_input(site, event_id=target["id"]) if from_event else audit_input(site, question="核查 /health")
    )
    audit = client.post("/api/v1/audits", json=payload).json()
    run_all(runtime)
    (step,) = event_steps(runtime, audit["id"])
    assert step.arguments["path"] == "/health"
    assert step.result["scope"].get("event_id") == (target["id"] if from_event else None)
    assert [row["id"] for row in step.result["items"]] == [target["id"]]


def test_model_comparison_does_not_replace_primary_events_on_fallback(traffic, monkeypatch):
    client, runtime, site = traffic
    runtime.settings.model_provider = "ollama"

    def model(settings, audit, state, timeout):
        if len(state["observations"]) == 1:
            return {"action": "tool", "tool": "get_event_evidence", "arguments": {"client_ip": "192.0.2.20"}}
        raise ValueError("Switch to rules")

    monkeypatch.setattr(agent, "model_decision", model)
    audit = client.post("/api/v1/audits", json=audit_input(site, question="核查 192.0.2.10")).json()
    run_all(runtime)
    report = client.get(f"/api/v1/audits/{audit['id']}").json()["report"]
    by_ip = {step.result["scope"]["client_ip"]: step.result for step in event_steps(runtime, audit["id"])}
    assert len(by_ip["192.0.2.20"]["items"]) == 1
    assert by_ip["192.0.2.10"]["items"] == []
    assert [f["id"] for f in report["findings"]] == ["traffic_summary"]


def test_recovery_discards_event_observations_from_older_code(traffic, monkeypatch):
    client, runtime, site = traffic
    runtime.settings.model_provider = "ollama"
    audit = client.post("/api/v1/audits", json=audit_input(site, question="核查 192.0.2.10")).json()
    prepare = agent.prepare_tool_call
    execute = agent.execute_tool
    perform = agent.perform_tool

    def old_prepare(tool, arguments, focus):
        args, _ = prepare(tool, arguments, focus)
        return args, stable_hash({"tool": tool, "arguments": args})

    def old_perform(session, runtime, audit, name, arguments):
        if name == "get_event_evidence":
            kind, result = perform(session, runtime, audit, name, {**arguments, "client_ip": None})
            result["scope"]["client_ip"] = arguments["client_ip"]
            return kind, result
        return perform(session, runtime, audit, name, arguments)

    def model(settings, audit, state, timeout):
        tool = "get_event_evidence" if len(state["observations"]) == 1 else "query_logs"
        return {"action": "tool", "tool": tool, "arguments": {}}

    def interrupt(context, audit_id, tool, arguments, focus):
        if tool == "query_logs":
            raise SystemExit("Simulated upgrade after event observation checkpoint")
        return execute(context, audit_id, tool, arguments, focus)

    with monkeypatch.context() as m:
        m.setattr(agent, "prepare_tool_call", old_prepare)
        m.setattr(agent, "perform_tool", old_perform)
        m.setattr(agent, "execute_tool", interrupt)
        m.setattr(agent, "model_decision", model)
        with pytest.raises(SystemExit):
            runtime.jobs.run_once()
    (old,) = event_steps(runtime, audit["id"])
    assert old.result["items"]
    with runtime.db.session.begin() as session:
        session.get(Job, session.get(AuditRun, audit["id"]).job_id).lease_until = now() - timedelta(seconds=1)
    monkeypatch.setattr(agent, "model_decision", lambda *args: pytest.fail("Must not resend model requests"))
    run_all(runtime)
    result = client.get(f"/api/v1/audits/{audit['id']}").json()
    assert result["status"] == "partial"
    assert result["analysis_mode"] == "react_fallback"
    assert [f["id"] for f in result["report"]["findings"]] == ["traffic_summary"]
    assert len(event_steps(runtime, audit["id"])) == 1
