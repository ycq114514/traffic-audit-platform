"""Render observed facts from the frozen evidence attached to each finding."""

import re


def query_scope(payload):
    scope = payload.get("scope", {})
    filters = [
        f"{label} {scope[key]}" for key, label in (("client_ip", "IP"), ("path", "路径")) if scope.get(key)
    ]
    return "、".join(filters) if filters else "本次查询范围"


def traffic_count(payload):
    return f"{query_scope(payload)}内匹配请求 {payload['request_count']} 次，独立来源 IP {payload['unique_ip_count']} 个。"


def evidence_fact(tool, payload):
    if tool == "aggregate_traffic":
        facts = [traffic_count(payload)]
        if payload["request_count"]:
            facts.append(
                f"4xx 占比 {payload['http_4xx_ratio']:.2%}，5xx 占比 {payload['http_5xx_ratio']:.2%}。"
            )
            top = payload["status_distribution"][0]
            facts.append(f"最常见的状态码为 HTTP {top['value']}（{top['request_count']} 次）。")
        else:
            facts.append("该范围没有请求，状态码占比无定义。")
        if payload["duration_sample_count"]:
            facts.append(
                f"在有耗时的 {payload['duration_sample_count']} 条记录中，"
                f"平均响应耗时为 {payload['average_duration_ms']:.2f} 毫秒。"
            )
        return "".join(facts)
    if tool == "query_logs":
        return (
            f"{query_scope(payload)}内匹配 {payload['matched_total']} 条日志，"
            f"本次快照保存了其中 {len(payload['items'])} 条样本。"
        )
    if tool == "get_event_evidence":
        events = payload["items"]
        fact = f"{query_scope(payload)}内，证据快照列出 {len(events)} 项规则事件。"
        if len(events) == 1:
            event = events[0]
            fact += f"事件为“{event['title']}”，关联对象为 {event['client_ip'] or event['path']}。"
            actual = event["rule"]["actual"]
            for key, label, fmt in (
                ("request_count", "窗口请求数", "d"),
                ("distinct_paths", "不同路径数", "d"),
                ("http_404_ratio", "HTTP 404 占比", ".2%"),
                ("http_5xx_ratio", "5xx 占比", ".2%"),
            ):
                if key in actual:
                    fact += f"{label} {actual[key]:{fmt}}。"
        if payload["truncated"]:
            fact += "结果已截断。"
        return fact
    if tool == "compare_baseline":
        return (
            f"{query_scope(payload)}内当前时段匹配 {payload['current_request_count']} 次请求。"
            + payload["limitation"]
        )
    if tool == "search_knowledge":
        hits = payload["items"]
        if not hits:
            return "本次知识检索未返回相关片段。"
        sources = "；".join(
            f"《{hit['document_name']}》v{hit['version']} 第 {hit['line_start']}–{hit['line_end']} 行"
            for hit in hits
        )
        return f"本次知识检索返回 {len(hits)} 个片段，来源为{sources}。"
    raise ValueError(f"Unknown evidence tool: {tool}")


# In narrative fields keep technical identifiers such as HTTP 404 or /v2/cart.
# Numerical observations have a dedicated, snapshot-rendered field.
_IDENTIFIER = re.compile(
    r"(?i)HTTP\s*[1-5]\d{2}(?!\d)|[1-5]xx|IPv[46]|(?:\d{1,3}\.){3}\d{1,3}(?![\d.])|/[\w./%-]+",
    re.ASCII,
)
_MEASUREMENT = re.compile(
    r"\d|百分之|千分之|[零〇一二两三四五六七八九十百千万亿半]+\s*(?:次|条|个|种|成|倍|毫秒|秒|分钟|小时|天|字节|%)"
    r"|(?:数量|总数|占比|请求数|错误率|共计|合计)\s*[约为达是有：:]*\s*[零〇一二两三四五六七八九十百千万亿]"
)


def qualitative_text(text):
    sentences = re.split(r"(?<=[。！？!?])", text)
    return "".join(s for s in sentences if not _MEASUREMENT.search(_IDENTIFIER.sub("", s))).strip()


def ground_model_report(report, snapshots, primary_id, limitations):
    """Use only each finding's own citations. Do not merge counts across scopes."""
    cited = set()
    for finding in report["findings"]:
        ids = list(dict.fromkeys(finding["evidence_ids"]))
        finding["evidence_ids"] = ids
        finding["facts"] = [evidence_fact(*snapshots[key]) for key in ids]
        cited.update(ids)
        finding["title"] = qualitative_text(finding["title"]) or "审计发现"
        finding["assessment"] = (
            qualitative_text(finding["assessment"]) or "请结合上列事实与业务记录复核异常原因。"
        )
    report["summary"] = (
        traffic_count(snapshots[primary_id][1]) if primary_id in cited else "审计发现及其引用的证据见下文。"
    )
    model_limits = [qualitative_text(s) for s in report["limitations"]]
    report["limitations"] = list(
        dict.fromkeys(
            [
                "统计事实由引用的证据快照生成，模型给出的评估和建议仍需人工复核。",
                "访问日志不能证明业务登录结果或攻击成功。",
                *limitations,
                *filter(None, model_limits),
            ]
        )
    )[:30]
    report["recommendations"] = list(filter(None, (qualitative_text(s) for s in report["recommendations"])))
    return report
