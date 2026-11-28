import pytest
from conftest import imported, record, upload

from audit_backend.parsing import parse_line


def test_preview_does_not_insert_and_identical_requests_are_preserved(env):
    client, runtime, site = env
    batch = upload(env, [record(), record()])
    assert batch["success_count"] == 2
    assert client.get(f"/api/v1/sites/{site}/logs").json()["total"] == 0
    client.post(f"/api/v1/imports/{batch['id']}/confirm")
    assert runtime.jobs.run_once()
    assert client.get(f"/api/v1/sites/{site}/logs").json()["total"] == 2
    duplicate = upload(env, [record(), record()])
    assert duplicate["id"] == batch["id"]
    client.post(f"/api/v1/imports/{batch['id']}/confirm")
    assert not runtime.jobs.run_once()
    assert client.get(f"/api/v1/sites/{site}/logs").json()["total"] == 2


def test_bad_lines_partial_retry_and_redaction(env):
    client, runtime, site = env
    batch = imported(
        env,
        [record(path="/home?password=VERY_SECRET", user_agent="Bearer PRIVATE_TOKEN")],
        ["broken line", '{"missing":"fields"}'],
    )
    assert batch["status"] == "partial"
    assert (batch["success_count"], batch["failed_count"], batch["total_lines"]) == (1, 2, 3)
    assert "VERY_SECRET" not in str(batch)
    logs = client.get(f"/api/v1/sites/{site}/logs").json()
    assert logs["items"][0]["path"] == "/home"
    assert "PRIVATE_TOKEN" not in str(logs)
    assert client.post(f"/api/v1/imports/{batch['id']}/retry").status_code == 202
    assert runtime.jobs.run_once()
    assert client.get(f"/api/v1/sites/{site}/logs").json()["total"] == 1


def test_full_range_metrics_half_open_time_and_pagination(env):
    client, _, site = env
    imported(
        env,
        [
            record(),
            record(status_code=404),
            record(status_code=503),
            record(timestamp="2026-11-10T00:02:00Z", path="/excluded"),
        ],
    )
    params = {"start": "2026-11-10T00:00:00Z", "end": "2026-11-10T00:02:00Z"}
    metrics = client.get(f"/api/v1/sites/{site}/metrics", params=params).json()
    assert metrics["request_count"] == 3
    assert metrics["http_4xx_ratio"] == pytest.approx(1 / 3)
    assert metrics["http_5xx_ratio"] == pytest.approx(1 / 3)
    assert sum(row["request_count"] for row in metrics["trend"]) == 3
    response = client.get(f"/api/v1/sites/{site}/logs", params={**params, "page_size": 2, "page": 2})
    assert response.json()["total"] == 3
    assert len(response.json()["items"]) == 1


def test_missing_duration_is_not_reported_as_zero(env):
    client, _, site = env
    imported(env, [record(duration_ms=None)])
    response = client.get(
        f"/api/v1/sites/{site}/metrics",
        params={"start": "2026-11-10T00:00:00Z", "end": "2026-11-10T00:02:00Z"},
    ).json()
    assert response["average_duration_ms"] is None
    assert response["duration_sample_count"] == 0
    assert response["unavailable_metrics"]


def test_empty_metrics_do_not_invent_error_ratios(env):
    client, _, site = env
    data = client.get(
        f"/api/v1/sites/{site}/metrics",
        params={"start": "2026-11-10T00:00:00Z", "end": "2026-11-10T00:02:00Z"},
    ).json()
    assert data["request_count"] == 0
    assert data["http_5xx_ratio"] is None


def test_three_rule_types_and_review(env):
    client, _, site = env
    imported(
        env,
        [record(path=f"/probe/{i}", status_code=404) for i in range(6)]
        + [record(client_ip="198.51.100.2", path="/api/error", status_code=503) for _ in range(4)],
    )
    events = client.get(f"/api/v1/sites/{site}/events").json()["items"]
    assert {row["event_type"] for row in events} == {"high_frequency", "path_scan", "interface_errors"}
    event = events[0]
    assert event["rule"]["version"] == "1"
    assert client.get(f"/api/v1/evidence/{event['evidence_ids'][0]}").status_code == 200
    response = client.patch(
        f"/api/v1/events/{event['id']}/review", json={"status": "false_positive", "note": "授权测试"}
    )
    assert response.status_code == 200
    assert response.json()["review_status"] == "false_positive"


@pytest.mark.parametrize(
    "params",
    [
        {"start": "2026-11-10T00:00:00Z"},
        {"start": "2026-11-10T00:02:00Z", "end": "2026-11-10T00:00:00Z"},
        {"start": "2026-11-10T00:00:00", "end": "2026-11-10T00:02:00"},
        {"sort": "timestamp; DROP TABLE sites"},
        {"page_size": 10001},
    ],
)
def test_invalid_queries_rejected(env, params):
    client, _, site = env
    assert client.get(f"/api/v1/sites/{site}/logs", params=params).status_code == 422


def test_upload_limits_and_all_bad_file(env):
    client, _, site = env
    response = client.post(
        f"/api/v1/sites/{site}/imports/preview", files={"file": ("big.log", b"x" * 1048577)}
    )
    assert response.status_code == 413
    batch = upload(env, [], ["all bad"])
    assert client.post(f"/api/v1/imports/{batch['id']}/confirm").status_code == 422


def test_nginx_parser_and_optional_request_time():
    line = '192.0.2.1 - - [10/Nov/2026:08:00:00 +0800] "GET /login?token=secret HTTP/1.1" 200 123 "-" "Agent" rt=0.125'
    value = parse_line(line, "nginx_combined", "Asia/Hong_Kong", 1)
    assert value["timestamp"].isoformat() == "2026-11-10T00:00:00+00:00"
    assert value["duration_ms"] == 125
    assert value["path"] == "/login"


@pytest.mark.parametrize(
    "changes",
    [
        {"duration_ms": float("nan")},
        {"duration_ms": -1},
        {"client_ip": "bad-ip"},
        {"status_code": 999},
        {"method": "get"},
    ],
)
def test_invalid_json_log_fields(changes):
    import json

    with pytest.raises(ValueError):
        parse_line(json.dumps(record(**changes)), "jsonl", "Asia/Hong_Kong", 1)
