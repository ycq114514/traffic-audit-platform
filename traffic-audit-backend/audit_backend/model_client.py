"""Ollama and compatible Chat Completions transport; credentials stay outside agent state."""

import json
import re

import httpx


class ModelAPIError(RuntimeError):
    def __init__(self, code: str, message: str, status: int | None = None):
        self.code, self.message, self.status = code, message, status
        # Only fixed, sanitized messages. Never include upstream bodies, headers or credentials.
        super().__init__(f"{code}: {message}")


def request_model_json(settings, messages: list[dict], schema: dict, timeout: float) -> dict:
    headers = {"Content-Type": "application/json"}
    if settings.model_provider == "ollama":
        url = settings.ollama_url.rstrip("/") + "/api/chat"
        body = {
            "model": settings.chat_model,
            "messages": messages,
            "format": schema,
            "stream": False,
            "options": {"temperature": 0},
        }
    elif settings.model_provider == "chat_completions":
        key = settings.model_api_key.get_secret_value()
        if not key:
            raise ModelAPIError("MODEL_CONFIGURATION", "尚未填写本地 API 密钥")
        url = settings.model_api_base_url.rstrip("/") + "/chat/completions"
        headers["Authorization"] = "Bearer " + key
        # The provider's documented minimum request only guarantees model/messages.
        # Keep optional format and token-limit fields opt-in; never guess model capabilities.
        body = {"model": settings.chat_model, "messages": messages, "stream": False}
        if settings.model_api_response_format == "json_object":
            body["response_format"] = {"type": "json_object"}
        elif settings.model_api_response_format == "json_schema":
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "audit_decision", "strict": False, "schema": schema},
            }
        if settings.model_api_max_tokens is not None:
            body[settings.model_api_token_field] = settings.model_api_max_tokens
    else:
        raise ModelAPIError("MODEL_DISABLED", "尚未启用模型")

    try:
        with httpx.Client(timeout=timeout, trust_env=False, follow_redirects=False) as client:
            with client.stream("POST", url, headers=headers, json=body) as response:
                status = response.status_code
                if status in {401, 403}:
                    raise ModelAPIError(
                        "MODEL_AUTH_FAILED", "模型认证或权限失败，请检查密钥及分组授权", status
                    )
                if status == 429:
                    raise ModelAPIError("MODEL_RATE_LIMIT", "模型服务限流或额度不足", status)
                if status == 404:
                    raise ModelAPIError("MODEL_NOT_FOUND", "请核对接口地址与完整模型 ID", status)
                if status >= 500:
                    raise ModelAPIError("MODEL_UNAVAILABLE", "模型上游服务暂不可用", status)
                if status < 200 or status >= 300:
                    raise ModelAPIError("MODEL_REQUEST_REJECTED", "服务商拒绝了模型或请求参数", status)
                content = bytearray()
                for part in response.iter_bytes():
                    content.extend(part)
                    if len(content) > 1024 * 1024:
                        raise ModelAPIError("MODEL_RESPONSE_TOO_LARGE", "模型响应超过大小限制")
        envelope = json.loads(content)
        if settings.model_provider == "ollama":
            answer = envelope["message"]["content"]
        else:
            choice = envelope["choices"][0]
            if choice.get("finish_reason") == "length":
                raise ModelAPIError("MODEL_OUTPUT_TRUNCATED", "模型输出达到长度限制，未形成完整结果")
            message = choice["message"]
            if message.get("refusal"):
                raise ModelAPIError("MODEL_REFUSAL", "模型未能提供本次审计结果")
            answer = message["content"]
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError("No text answer")
        answer = answer.strip()
        fence = re.fullmatch(r"```(?:json)?\s*([\s\S]*?)\s*```", answer, flags=re.IGNORECASE)
        if fence:
            answer = fence[1]
        data = json.loads(answer)
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object")
        return data
    except ModelAPIError:
        raise
    except httpx.TimeoutException:
        raise ModelAPIError("MODEL_TIMEOUT", "模型请求超时，未自动重复计费重试") from None
    except httpx.HTTPError:
        raise ModelAPIError("MODEL_CONNECTION_FAILED", "无法连接模型服务") from None
    except (ValueError, KeyError, TypeError, IndexError):
        raise ModelAPIError("MODEL_INVALID_RESPONSE", "模型响应不是约定的有效 JSON 对象") from None
