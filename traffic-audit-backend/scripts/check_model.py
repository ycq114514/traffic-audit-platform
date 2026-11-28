"""Explicitly send ONE small API request after the user configures their local key."""

from audit_backend.config import Settings
from audit_backend.model_client import ModelAPIError, request_model_json


def main():
    settings = Settings()
    schema = {
        "type": "object",
        "properties": {"status": {"type": "string", "enum": ["ok"]}},
        "required": ["status"],
        "additionalProperties": False,
    }
    print("Sending one small model request; the provider may charge for it.")
    try:
        result = request_model_json(
            settings,
            [
                {"role": "system", "content": 'Return exactly one JSON object: {"status":"ok"}.'},
                {"role": "user", "content": "Connection check. Do not include any explanation."},
            ],
            schema,
            settings.model_request_timeout,
        )
        if result != {"status": "ok"}:
            raise ModelAPIError("MODEL_INVALID_RESPONSE", "连接成功，但响应未符合检查格式")
    except ModelAPIError as exc:
        print(str(exc))  # Only sanitized error codes/messages; never upstream text or credentials.
        raise SystemExit(1) from None
    print(f"Model connection check passed: {settings.chat_model}")


if __name__ == "__main__":
    main()
