import json
import re

from conftest import audit_input, imported, record, run_all


def run_model_audit(env, monkeypatch, question, reply):
    client, runtime, site = env
    runtime.settings.model_provider = "chat_completions"

    def model_reply(settings, messages, schema, timeout):
        return reply(json.loads(messages[1]["content"])["observations"])

    monkeypatch.setattr("audit_backend.agent.request_model_json", model_reply)
    queued = client.post("/api/v1/audits", json=audit_input(site, question=question))
    assert queued.status_code == 202
    audit_id = queued.json()["id"]
    run_all(runtime)
    result = client.get(f"/api/v1/audits/{audit_id}").json()
    assert result["status"] in {"succeeded", "partial"}, result
    exported = client.get(f"/api/v1/audits/{audit_id}/report")
    assert exported.status_code == 200
    return result["report"], exported.text


def finish(summary, evidence_claims):
    return {
        "action": "finish",
        "report": {
            "summary": summary,
            "risk_level": "unknown",
            "findings": [
                {
                    "id": f"finding-{index}",
                    "title": "访问情况",
                    "facts": [claim],
                    "assessment": "建议结合应用日志复核。",
                    "evidence_ids": [observation["evidence_id"]],
                }
                for index, (observation, claim) in enumerate(evidence_claims)
            ],
        },
    }


def reports_count(text, number):
    return re.search(rf"(?<![\d.]){number}\s*(?:次|条)|请求数(?:量)?\s*[:：为=]?\s*{number}(?!\d)", text)


def test_report_and_export_take_counts_from_the_cited_snapshot(env, monkeypatch):
    client, _, _ = env
    imported(env, [record()])

    def reply(observations):
        decision = finish("本次有 9 次请求。", [(observations[0], "匹配请求 9 次。")])
        decision["report"]["findings"][0]["assessment"] = "请求达 9 次。建议核对 /v2/cart 的应用日志。"
        return decision

    report, markdown = run_model_audit(env, monkeypatch, "访问数量是多少？", reply)
    assert not reports_count(report["summary"], 9)
    assert not reports_count(markdown, 9)
    findings = report["findings"]
    assert findings
    finding = findings[0]
    facts = " ".join(finding["facts"])
    assert reports_count(facts, 1) and not reports_count(facts, 9)
    assert reports_count(markdown, 1)
    assert finding["assessment"] == "建议核对 /v2/cart 的应用日志。"
    evidence = client.get("/api/v1/evidence/" + finding["evidence_ids"][0]).json()
    assert evidence["audit_id"] == report["audit_id"]
    assert evidence["payload"]["request_count"] == 1


def test_findings_use_their_own_aggregate_in_a_multi_scope_investigation(env, monkeypatch):
    client, _, _ = env
    imported(env, [record(path="/home")] * 3 + [record(path="/about")] * 10)

    def reply(observations):
        if len(observations) == 1:
            return {"action": "tool", "tool": "aggregate_traffic", "arguments": {"path": "/home"}}
        all_traffic, home = observations
        # Both counts exist, but each claim has been attached to the other snapshot.
        return finish("核查访问量。", [(all_traffic, "匹配请求 3 次。"), (home, "匹配请求 13 次。")])

    report, _ = run_model_audit(env, monkeypatch, "比较网站整体与首页的访问量", reply)
    by_path = {}
    for finding in report["findings"]:
        for key in finding["evidence_ids"]:
            evidence = client.get("/api/v1/evidence/" + key).json()
            payload = evidence["payload"]
            if "request_count" in payload:
                by_path[payload["scope"]["path"]] = " ".join(finding["facts"])
    assert set(by_path) == {None, "/home"}
    assert reports_count(by_path[None], 13) and not reports_count(by_path[None], 3)
    assert reports_count(by_path["/home"], 3) and not reports_count(by_path["/home"], 13)


def test_empty_scope_does_not_get_a_zero_percent_error_rate(env, monkeypatch):
    client, _, _ = env
    imported(env, [record(path="/home")])

    def reply(observations):
        assert observations[0]["result"]["request_count"] == 0
        return finish("空范围内错误率为 0%。", [(observations[0], "错误率为 0%。")])

    report, markdown = run_model_audit(env, monkeypatch, "检查 /empty 的访问情况", reply)
    assert not re.search(r"(?<![\d.])0(?:\.0+)?\s*[%％]", markdown)
    evidence = client.get("/api/v1/evidence/" + report["findings"][0]["evidence_ids"][0]).json()
    assert evidence["payload"]["http_4xx_ratio"] is None
    assert evidence["payload"]["http_5xx_ratio"] is None


def test_log_finding_distinguishes_the_sample_from_the_total(env, monkeypatch):
    client, _, _ = env
    imported(env, [record()] * 7)

    def reply(observations):
        if len(observations) == 1:
            return {"action": "tool", "tool": "query_logs", "arguments": {"limit": 2}}
        return finish("抽查日志。", [(observations[-1], "一共只有 2 条访问记录。")])

    report, _ = run_model_audit(env, monkeypatch, "抽查日志明细", reply)
    finding = report["findings"][0]
    payload = client.get("/api/v1/evidence/" + finding["evidence_ids"][0]).json()["payload"]
    assert payload["matched_total"] == 7
    assert len(payload["items"]) == 2 and payload["truncated"]
    facts = " ".join(finding["facts"])
    assert reports_count(facts, 7) and reports_count(facts, 2)
    assert "一共只有" not in facts
