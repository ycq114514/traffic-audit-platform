from datetime import datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LoginInput(StrictModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=500)


class SiteInput(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    domain: str = Field(min_length=1, max_length=255)
    timezone: str = "Asia/Hong_Kong"
    log_format: Literal["nginx_combined", "jsonl"] = "nginx_combined"

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Unknown IANA timezone") from exc
        return value


class TimeRange(StrictModel):
    start: AwareDatetime
    end: AwareDatetime

    @model_validator(mode="after")
    def valid_range(self):
        if self.end <= self.start:
            raise ValueError("结束时间必须晚于开始时间")
        if self.end - self.start > timedelta(days=366):
            raise ValueError("单次调查范围不得超过 366 天")
        return self


class AuditInput(StrictModel):
    site_id: str
    event_id: str | None = None
    parent_audit_id: str | None = None
    question: str = Field(min_length=1, max_length=4000)
    time_range: TimeRange
    batch_ids: list[str] | None = Field(default=None, max_length=1000)


class ReviewInput(StrictModel):
    status: Literal["pending", "confirmed", "false_positive"]
    note: str = Field(default="", max_length=4000)


class MemberInput(StrictModel):
    user_id: str


class UserInput(LoginInput):
    password: str = Field(min_length=12, max_length=500)


class RuleSettings(StrictModel):
    high_frequency_threshold: int = Field(ge=2)
    scan_path_threshold: int = Field(ge=2)
    interface_min_requests: int = Field(ge=2)
    interface_error_ratio: float = Field(gt=0, le=1)


class ToolArguments(StrictModel):
    client_ip: str | None = Field(default=None, max_length=50)
    path: str | None = Field(default=None, max_length=2048)
    limit: int = Field(default=20, ge=1, le=100)
    query: str = Field(default="", max_length=2000)


Risk = Literal["unknown", "info", "low", "medium", "high", "critical"]


class Finding(StrictModel):
    id: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=200)
    facts: list[str] = Field(max_length=20)
    assessment: str = Field(max_length=3000)
    evidence_ids: list[str] = Field(min_length=1, max_length=30)


class ReportDraft(StrictModel):
    summary: str = Field(min_length=1, max_length=4000)
    risk_level: Risk
    findings: list[Finding] = Field(max_length=20)
    limitations: list[str] = Field(default_factory=list, max_length=30)
    recommendations: list[str] = Field(default_factory=list, max_length=20)


class AuditDecision(StrictModel):
    action: Literal["tool", "finish"]
    tool: (
        Literal[
            "query_logs", "aggregate_traffic", "compare_baseline", "get_event_evidence", "search_knowledge"
        ]
        | None
    ) = None
    arguments: ToolArguments = Field(default_factory=ToolArguments)
    report: ReportDraft | None = None

    @model_validator(mode="after")
    def valid_decision(self):
        if self.action == "tool" and not self.tool:
            raise ValueError("Tool action requires a tool")
        if self.action == "finish" and not self.report:
            raise ValueError("Finish action requires a report")
        return self


def iso(value: datetime | None):
    return value.isoformat() if value else None
