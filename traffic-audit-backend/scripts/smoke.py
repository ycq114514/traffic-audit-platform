"""Check a running local API using seeded demo data (real HTTP, no model required)."""

import argparse
import json
import os
import time
from uuid import uuid4

import httpx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    with httpx.Client(base_url=args.base_url, timeout=30, trust_env=False) as client:
        health = client.get("/health")
        health.raise_for_status()
        login = client.post(
            "/api/v1/auth/login",
            json={
                "username": os.getenv("AUDIT_ADMIN_USERNAME", "admin"),
                "password": os.getenv("AUDIT_ADMIN_PASSWORD", "local-dev-only"),
            },
        )
        login.raise_for_status()
        client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        sites = client.get("/api/v1/sites").json()["items"]
        site = next(item for item in sites if item["domain"] == "demo.local")
        period = {"start": "2026-11-10T00:00:00Z", "end": "2026-11-10T00:02:00Z"}
        metrics = client.get(f"/api/v1/sites/{site['id']}/metrics", params=period)
        metrics.raise_for_status()
        assert metrics.json()["request_count"] == 185
        audit = client.post(
            "/api/v1/audits",
            headers={"Idempotency-Key": uuid4().hex},
            json={"site_id": site["id"], "question": "分析路径扫描和接口异常", "time_range": period},
        )
        audit.raise_for_status()
        audit_id = audit.json()["id"]
        deadline = time.monotonic() + 30
        while True:
            detail = client.get(f"/api/v1/audits/{audit_id}")
            detail.raise_for_status()
            result = detail.json()
            if result["status"] in {"succeeded", "partial", "failed", "cancelled"}:
                break
            assert time.monotonic() < deadline, "Audit did not finish in 30 seconds"
            time.sleep(0.1)
        assert result["status"] == "succeeded", result
        citations = set(key for finding in result["report"]["findings"] for key in finding["evidence_ids"])
        for evidence_id in citations:
            response = client.get(f"/api/v1/evidence/{evidence_id}")
            response.raise_for_status()
        stream = client.get(f"/api/v1/audits/{audit_id}/stream")
        stream.raise_for_status()
        assert "event: report_ready" in stream.text
        report = client.get(f"/api/v1/audits/{audit_id}/report")
        report.raise_for_status()
        events = client.get(f"/api/v1/sites/{site['id']}/events").json()["items"]
        summary = {
            "health": health.json(),
            "requests": metrics.json()["request_count"],
            "event_types": sorted({item["event_type"] for item in events}),
            "audit_id": audit_id,
            "audit_status": result["status"],
            "analysis_mode": result["analysis_mode"],
            "citations_checked": len(citations),
            "sse_replay": "passed",
            "markdown_report": "passed",
        }
        logout = client.post("/api/v1/auth/logout")
        assert logout.status_code == 204
        print(json.dumps(summary, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
