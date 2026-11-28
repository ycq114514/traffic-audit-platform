import json

import pytest
from fastapi.testclient import TestClient

from audit_backend.config import Settings
from audit_backend.main import create_app


@pytest.fixture
def env(tmp_path):
    settings = Settings(
        _env_file=None,
        environment="test",
        data_dir=tmp_path,
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        task_mode="manual",
        admin_password="test-admin-secret",
        high_frequency_threshold=5,
        scan_path_threshold=3,
        interface_min_requests=3,
        interface_error_ratio=0.5,
        upload_limit_mb=1,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        login = client.post("/api/v1/auth/login", json={"username": "admin", "password": "test-admin-secret"})
        assert login.status_code == 200
        client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        site_response = client.post(
            "/api/v1/sites", json={"name": "测试网站", "domain": "test.local", "log_format": "jsonl"}
        )
        assert site_response.status_code == 201, site_response.text
        yield client, app.state.runtime, site_response.json()["id"]


def record(**changes):
    data = {
        "timestamp": "2026-11-10T00:00:01+00:00",
        "client_ip": "192.0.2.10",
        "method": "GET",
        "path": "/home",
        "status_code": 200,
        "duration_ms": 12.5,
        "response_bytes": 100,
        "user_agent": "test",
    }
    return {**data, **changes}


def upload(env, records, extra_lines=None):
    client, _, site_id = env
    content = "\n".join([json.dumps(value, ensure_ascii=False) for value in records] + (extra_lines or []))
    response = client.post(
        f"/api/v1/sites/{site_id}/imports/preview",
        files={"file": ("test.jsonl", content.encode(), "text/plain")},
    )
    assert response.status_code == 200, response.text
    return response.json()


def run_all(runtime):
    for _ in range(30):
        if not runtime.jobs.run_once():
            return
    raise AssertionError("Jobs did not settle")


def imported(env, records, extra_lines=None):
    client, runtime, _ = env
    batch = upload(env, records, extra_lines)
    response = client.post(f"/api/v1/imports/{batch['id']}/confirm")
    assert response.status_code == 202, response.text
    run_all(runtime)
    return client.get(f"/api/v1/imports/{batch['id']}").json()


def audit_input(site_id, **changes):
    return {
        "site_id": site_id,
        "question": "分析当前流量异常与路径扫描",
        "time_range": {"start": "2026-11-10T00:00:00Z", "end": "2026-11-10T00:02:00Z"},
        **changes,
    }
