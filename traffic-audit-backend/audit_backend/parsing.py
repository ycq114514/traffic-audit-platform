import ipaddress
import json
import math
import re
from datetime import UTC, datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

NGINX = re.compile(
    r"^(?P<ip>\S+) \S+ \S+ \[(?P<time>[^\]]+)\] "
    r'"(?P<request>[^"\r\n]*)" (?P<status>\d{3}) (?P<bytes>\d+|-) '
    r'"[^"\r\n]*" "(?P<agent>[^"\r\n]*)"(?: (?:rt=)?(?P<duration>\d+(?:\.\d+)?))?\s*$'
)
SECRET = re.compile(r"(?i)(bearer\s+)[^\s\"']+|((?:token|password|secret|api_key)=)[^\s&]+")
MONTHS = {
    name: i
    for i, name in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1
    )
}


def redact(text: str) -> str:
    return SECRET.sub(lambda match: (match.group(1) or match.group(2)) + "[REDACTED]", text)


def parse_nginx_time(value):
    # Avoid dependence on the host's language/locale for English month names.
    match = re.fullmatch(r"(\d{2})/([A-Za-z]{3})/(\d{4}):(\d{2}):(\d{2}):(\d{2}) ([+-]\d{4})", value)
    if not match or match[2] not in MONTHS:
        raise ValueError("无效的 Nginx 时间")
    numeric = f"{match[3]}-{MONTHS[match[2]]:02d}-{match[1]}T{match[4]}:{match[5]}:{match[6]}{match[7]}"
    return datetime.strptime(numeric, "%Y-%m-%dT%H:%M:%S%z")


def parse_line(line: str, log_format: str, timezone: str, line_number: int, max_chars=65536):
    if len(line) > max_chars:
        raise ValueError("单行超过长度限制")
    if log_format == "nginx_combined":
        match = NGINX.fullmatch(line.strip())
        if not match:
            raise ValueError("不符合约定的 Nginx combined 格式")
        parts = match["request"].split()
        if len(parts) != 3 or not parts[2].startswith("HTTP/"):
            raise ValueError("无效的 HTTP 请求行")
        original = match["time"]
        value = {
            "client_ip": match["ip"],
            "method": parts[0],
            "path": parts[1],
            "timestamp": parse_nginx_time(original),
            "status_code": int(match["status"]),
            "response_bytes": None if match["bytes"] == "-" else int(match["bytes"]),
            "duration_ms": float(match["duration"]) * 1000 if match["duration"] else None,
            "user_agent": match["agent"],
        }
    else:
        try:
            raw = json.loads(line)
            original = str(raw["timestamp"])
            timestamp = datetime.fromisoformat(original.replace("Z", "+00:00"))
            if timestamp.tzinfo is None:
                # Ambiguous/nonexistent local times must include their explicit offset.
                zone = ZoneInfo(timezone)
                first, second = timestamp.replace(tzinfo=zone, fold=0), timestamp.replace(tzinfo=zone, fold=1)
                if first.utcoffset() != second.utcoffset():
                    raise ValueError("夏令时切换附近的本地时间必须包含偏移")
                timestamp = first
            value = {
                "timestamp": timestamp,
                "client_ip": str(raw["client_ip"]),
                "method": str(raw["method"]),
                "path": str(raw["path"]),
                "status_code": int(raw["status_code"]),
                "response_bytes": raw.get("response_bytes"),
                "duration_ms": raw.get("duration_ms"),
                "user_agent": str(raw.get("user_agent", "")),
            }
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("JSONL 缺少必要字段或类型无效") from exc
    try:
        value["client_ip"] = str(ipaddress.ip_address(value["client_ip"]))
    except ValueError as exc:
        raise ValueError("无效的来源 IP") from exc
    if not re.fullmatch(r"[A-Z]{1,20}", value["method"]) or not 100 <= value["status_code"] <= 599:
        raise ValueError("无效的请求方法或状态码")
    path = value["path"]
    if not path or len(path) > 8192 or any(ord(c) < 32 for c in path):
        raise ValueError("无效的请求路径")
    # Query strings are intentionally not retained in normalized data or AI context.
    value["path"] = (
        urlsplit(path).path
        if path.startswith(("http://", "https://"))
        else path.split("?", 1)[0].split("#", 1)[0]
    )
    value["path"] = redact(value["path"] or "/")
    value["user_agent"] = redact(value["user_agent"][:2000])
    value["timestamp"] = value["timestamp"].astimezone(UTC)
    value["original_time"] = original[:100]
    value["source_line"] = line_number
    if value["duration_ms"] is not None:
        try:
            duration = float(value["duration_ms"])
            if not math.isfinite(duration) or duration < 0:
                raise ValueError()
            value["duration_ms"] = duration
        except (ValueError, TypeError) as exc:
            raise ValueError("无效的响应耗时") from exc
    if value["response_bytes"] is not None:
        try:
            value["response_bytes"] = int(value["response_bytes"])
            if value["response_bytes"] < 0:
                raise ValueError()
        except (ValueError, TypeError) as exc:
            raise ValueError("无效的响应大小") from exc
    return value


def read_records(path, log_format, timezone, max_chars=65536):
    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                if "\ufffd" in line:
                    raise ValueError("日志必须使用 UTF-8 编码")
                yield number, parse_line(line, log_format, timezone, number, max_chars), None
            except (ValueError, OverflowError) as exc:
                # Error messages describe format; never include the original sensitive line.
                yield number, None, {"line": number, "message": str(exc)[:160]}
