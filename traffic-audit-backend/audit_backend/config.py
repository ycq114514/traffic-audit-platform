from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AUDIT_", env_file=".env", extra="ignore", hide_input_in_errors=True
    )

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "sqlite:///./data/audit.db"
    data_dir: Path = Path("data")
    task_mode: Literal["local", "manual", "celery"] = "local"
    redis_url: str = "redis://localhost:6379/0"
    admin_username: str = "admin"
    admin_password: str = "local-dev-only"
    cookie_secure: bool = False
    allowed_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]
    session_hours: int = Field(24, ge=1, le=168)
    upload_limit_mb: int = Field(30, ge=1, le=500)
    max_line_chars: int = 65536
    max_tool_calls: int = Field(8, ge=1, le=20)
    audit_timeout_seconds: int = Field(180, ge=5, le=900)
    model_request_timeout: int = Field(30, ge=1, le=120)
    model_provider: Literal["disabled", "ollama", "chat_completions"] = "disabled"
    ollama_url: str = "http://127.0.0.1:11434"
    chat_model: str = ""
    model_api_base_url: str = ""
    model_api_key: SecretStr = SecretStr("")
    model_api_response_format: Literal["prompt", "json_object", "json_schema"] = "prompt"
    model_api_max_tokens: int | None = Field(default=None, ge=64, le=16384)
    model_api_token_field: Literal["max_completion_tokens", "max_tokens"] = "max_completion_tokens"
    embedding_model: str = ""
    embedding_dimensions: int = Field(1024, ge=1, le=4096)
    high_frequency_threshold: int = Field(120, ge=2)
    scan_path_threshold: int = Field(20, ge=2)
    interface_min_requests: int = Field(20, ge=2)
    interface_error_ratio: float = Field(0.5, gt=0, le=1)
    lease_seconds: int = Field(600, ge=120)

    @field_validator("model_api_key")
    @classmethod
    def validate_api_key(cls, value: SecretStr):
        key = value.get_secret_value().strip()
        if key and (not key.isascii() or any(char.isspace() for char in key) or len(key) > 4096):
            raise ValueError("API Key must be a single ASCII token without internal whitespace")
        return SecretStr(key)

    @model_validator(mode="after")
    def validate_deployment(self):
        if self.environment == "production":
            if len(self.admin_password) < 16 or self.admin_password == "local-dev-only":
                raise ValueError("Production requires a unique admin password of at least 16 characters")
            if not self.cookie_secure:
                raise ValueError("Production requires AUDIT_COOKIE_SECURE=true")
            if self.task_mode != "celery" or not self.database_url.startswith("postgresql"):
                raise ValueError("Production requires PostgreSQL and Celery")
        if self.model_provider == "ollama" and not self.chat_model:
            raise ValueError("AUDIT_CHAT_MODEL is required for Ollama mode")
        if self.model_provider == "chat_completions":
            if not self.chat_model.strip() or not self.model_api_key.get_secret_value():
                raise ValueError("API mode requires AUDIT_CHAT_MODEL and AUDIT_MODEL_API_KEY")
            url = urlsplit(self.model_api_base_url)
            local = url.hostname in {"localhost", "127.0.0.1", "::1"}
            if not url.hostname or (url.scheme != "https" and not (local and url.scheme == "http")):
                raise ValueError("API base URL requires HTTPS (HTTP is permitted only for localhost)")
            if url.username or url.password or url.query or url.fragment:
                raise ValueError("API base URL must not contain credentials, query parameters or fragments")
            if url.path.rstrip("/").endswith(("/chat/completions", "/responses")):
                raise ValueError("Use the API base URL, without /chat/completions or /responses")
            self.model_api_base_url = self.model_api_base_url.rstrip("/")
        if self.lease_seconds <= self.audit_timeout_seconds:
            raise ValueError("lease_seconds must exceed the audit time budget")
        return self
