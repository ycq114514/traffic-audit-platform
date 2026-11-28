"""Run locally in a terminal. Never paste the key into chat or command-line arguments."""

import getpass
import sys
from pathlib import Path

from dotenv import dotenv_values, set_key

from audit_backend.config import Settings


def main():
    env_path = Path.cwd() / ".env"
    existing = dotenv_values(env_path) if env_path.exists() else {}
    values = {
        "AUDIT_MODEL_PROVIDER": "chat_completions",
        "AUDIT_MODEL_API_BASE_URL": "https://transcendapi.xyz/v1",
        "AUDIT_CHAT_MODEL": "gpt-5.6-sol",
        "AUDIT_MODEL_API_RESPONSE_FORMAT": "prompt",
        "AUDIT_MODEL_REQUEST_TIMEOUT": "60",
        "AUDIT_AUDIT_TIMEOUT_SECONDS": "300",
    }
    print("请在下一行粘贴 API Key，然后按回车。输入不会显示字符，这是正常的。")
    print("密钥只会保存在本机，不需要发送到聊天。")
    key = getpass.getpass("Transcend API Key (hidden input): ").strip()
    # Validate before writing, including the exact provider model ID.
    Settings(
        _env_file=env_path if env_path.exists() else None,
        model_provider="chat_completions",
        chat_model="gpt-5.6-sol",
        model_api_base_url=values["AUDIT_MODEL_API_BASE_URL"],
        model_api_key=key,
    )
    # Preserve this workspace's already verified demo database when no database is configured.
    demo_data = Path.cwd().parent.parent / "work" / "backend-running"
    if not existing.get("AUDIT_DATABASE_URL") and (demo_data / "audit.db").is_file():
        values["AUDIT_DATABASE_URL"] = "sqlite:///" + (demo_data / "audit.db").resolve().as_posix()
        values["AUDIT_DATA_DIR"] = demo_data.resolve().as_posix()
    for name, value in values.items():
        set_key(str(env_path), name, value, quote_mode="always")
    set_key(str(env_path), "AUDIT_MODEL_API_KEY", key, quote_mode="always")
    print("配置已保存。密钥没有显示在输出中，本步骤没有发送 API 请求。")
    print("请回到聊天告诉我：密钥已填写。随后重启后端并进行实际调用验收。")
    print("Model: gpt-5.6-sol; endpoint: https://transcendapi.xyz/v1/chat/completions")


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        print("Python environment and configuration module are ready.")
        print("No key was requested. No API request was sent.")
    elif sys.argv[1:]:
        raise SystemExit("Usage: python -m scripts.configure_transcend [--check]")
    else:
        main()
