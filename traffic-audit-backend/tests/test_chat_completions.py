import json

import httpx
import pytest
from conftest import audit_input, imported, record, run_all
from pydantic import SecretStr, ValidationError

from audit_backend.config import Settings
from audit_backend.model_client import ModelAPIError, request_model_json

FIXTURE_KEY = "fixture-not-a-real-api-key"


def api_settings(**changes):
    return Settings(
        _env_file=None,
        environment="test",
        task_mode="manual",
        model_provider="chat_completions",
        model_api_base_url="https://transcendapi.xyz/v1/",
        chat_model="gpt-5.6-sol",
        model_api_key=FIXTURE_KEY,
        **changes,
    )


def mock_transport(monkeypatch, handler):
    original = httpx.Client
    monkeypatch.setattr(
        "audit_backend.model_client.httpx.Client",
        lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs),
    )


def test_exact_model_endpoint_key_and_minimum_request(monkeypatch):
    def handler(request):
        assert str(request.url) == "https://transcendapi.xyz/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer " + FIXTURE_KEY
        body = json.loads(request.content)
        assert body["model"] == "gpt-5.6-sol"
        assert set(body) == {"model", "messages", "stream"}
        assert body["stream"] is False
        assert FIXTURE_KEY not in json.dumps(body)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"status":"ok"}'}}]})

    mock_transport(monkeypatch, handler)
    settings = api_settings()
    assert FIXTURE_KEY not in repr(settings)
    assert request_model_json(settings, [{"role": "user", "content": "JSON connection test"}], {}, 5) == {
        "status": "ok"
    }


@pytest.mark.parametrize("format_name", ["json_object", "json_schema"])
def test_optional_response_format_is_only_sent_when_enabled(monkeypatch, format_name):
    def handler(request):
        body = json.loads(request.content)
        assert body["response_format"]["type"] == format_name
        assert body["max_tokens"] == 512
        assert "max_completion_tokens" not in body
        return httpx.Response(200, json={"choices": [{"message": {"content": '```json\n{"ok":true}\n```'}}]})

    mock_transport(monkeypatch, handler)
    result = request_model_json(
        api_settings(
            model_api_response_format=format_name,
            model_api_max_tokens=512,
            model_api_token_field="max_tokens",
        ),
        [],
        {"type": "object"},
        5,
    )
    assert result == {"ok": True}


@pytest.mark.parametrize(
    "status,expected",
    [
        (401, "MODEL_AUTH_FAILED"),
        (403, "MODEL_AUTH_FAILED"),
        (404, "MODEL_NOT_FOUND"),
        (429, "MODEL_RATE_LIMIT"),
        (500, "MODEL_UNAVAILABLE"),
        (400, "MODEL_REQUEST_REJECTED"),
        (302, "MODEL_REQUEST_REJECTED"),
    ],
)
def test_http_errors_are_safe_and_not_retried(monkeypatch, status, expected):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(status, json={"error": {"message": FIXTURE_KEY}})

    mock_transport(monkeypatch, handler)
    with pytest.raises(ModelAPIError) as result:
        request_model_json(api_settings(), [], {}, 5)
    assert result.value.code == expected
    assert FIXTURE_KEY not in str(result.value)
    assert len(requests) == 1


def test_timeout_does_not_expose_headers_or_retry(monkeypatch):
    def handler(request):
        raise httpx.ReadTimeout(FIXTURE_KEY, request=request)

    mock_transport(monkeypatch, handler)
    with pytest.raises(ModelAPIError) as result:
        request_model_json(api_settings(), [], {}, 5)
    assert result.value.code == "MODEL_TIMEOUT"
    assert FIXTURE_KEY not in str(result.value)


@pytest.mark.parametrize(
    "envelope,expected",
    [
        ({"choices": []}, "MODEL_INVALID_RESPONSE"),
        (
            {"choices": [{"finish_reason": "length", "message": {"content": '{"partial"'}}]},
            "MODEL_OUTPUT_TRUNCATED",
        ),
        ({"choices": [{"message": {"refusal": "unavailable", "content": None}}]}, "MODEL_REFUSAL"),
        ({"choices": [{"message": {"content": "[]"}}]}, "MODEL_INVALID_RESPONSE"),
        ({"choices": [{"message": {"content": "not JSON " + FIXTURE_KEY}}]}, "MODEL_INVALID_RESPONSE"),
    ],
)
def test_invalid_provider_responses_are_sanitized(monkeypatch, envelope, expected):
    mock_transport(monkeypatch, lambda request: httpx.Response(200, json=envelope))
    with pytest.raises(ModelAPIError) as result:
        request_model_json(api_settings(), [], {}, 5)
    assert result.value.code == expected
    assert FIXTURE_KEY not in str(result.value)


@pytest.mark.parametrize(
    "base",
    [
        "http://external.example/v1",
        "https://example.test/v1?key=secret",
        "https://user:password@example.test/v1",
        "https://example.test/v1/chat/completions",
    ],
)
def test_invalid_config_never_echoes_key(base):
    with pytest.raises(ValidationError) as result:
        Settings(
            _env_file=None,
            model_provider="chat_completions",
            chat_model="gpt-5.6-sol",
            model_api_key=FIXTURE_KEY,
            model_api_base_url=base,
        )
    assert FIXTURE_KEY not in str(result.value)


def configure_runtime(runtime):
    runtime.settings.model_provider = "chat_completions"
    runtime.settings.chat_model = "gpt-5.6-sol"
    runtime.settings.model_api_base_url = "https://transcendapi.xyz/v1"
    runtime.settings.model_api_key = SecretStr(FIXTURE_KEY)


def test_chat_completions_drives_real_audit_state_and_citations(env, monkeypatch):
    client, runtime, site = env
    imported(env, [record()])
    configure_runtime(runtime)
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        assert body["model"] == "gpt-5.6-sol"
        assert "JSON Schema" in body["messages"][0]["content"]
        observations = json.loads(body["messages"][1]["content"])["observations"]
        if len(observations) == 1:
            decision = {"action": "tool", "tool": "search_knowledge", "arguments": {"query": "审计规则"}}
        else:
            decision = {
                "action": "finish",
                "report": {
                    "summary": "已根据统计与知识检索结果核查。",
                    "risk_level": "unknown",
                    "findings": [
                        {
                            "id": "traffic",
                            "title": "流量统计",
                            "facts": ["已取得调查范围统计。"],
                            "assessment": "仍需业务复核。",
                            "evidence_ids": [observations[0]["evidence_id"]],
                        }
                    ],
                    "limitations": ["知识可能不足。"],
                    "recommendations": [],
                },
            }
        return httpx.Response(
            200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(decision)}}]}
        )

    mock_transport(monkeypatch, handler)
    audit = client.post("/api/v1/audits", json=audit_input(site)).json()
    assert audit["analysis_mode"] == "react"
    run_all(runtime)
    result = client.get(f"/api/v1/audits/{audit['id']}").json()
    assert result["status"] == "succeeded", result
    assert result["analysis_mode"] == "react"
    assert len(calls) == 2
    assert FIXTURE_KEY not in str(result)
    for evidence_id in result["report"]["findings"][0]["evidence_ids"]:
        assert client.get(f"/api/v1/evidence/{evidence_id}").status_code == 200


def test_provider_auth_error_is_explicit_partial_report(env, monkeypatch):
    client, runtime, site = env
    imported(env, [record()])
    configure_runtime(runtime)
    mock_transport(monkeypatch, lambda request: httpx.Response(401, json={"error": {"message": FIXTURE_KEY}}))
    audit = client.post("/api/v1/audits", json=audit_input(site)).json()
    run_all(runtime)
    result = client.get(f"/api/v1/audits/{audit['id']}").json()
    assert result["status"] == "partial"
    assert result["analysis_mode"] == "react_fallback"
    assert "MODEL_AUTH_FAILED" in str(result["report"]["limitations"])
    assert FIXTURE_KEY not in str(result)
