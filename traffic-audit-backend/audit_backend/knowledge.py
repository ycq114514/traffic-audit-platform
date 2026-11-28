import math
import re
from collections import Counter

import httpx
from sqlalchemy import func, or_, select

from .models import Document, DocumentVersion, Job, KnowledgeChunk


def chunks(content, max_chars=1200):
    title, buffer, first_line, position = "正文", [], 1, 0
    for number, line in enumerate(content.splitlines(), 1):
        if line.startswith("#") or sum(len(item) + 1 for item in buffer) + len(line) > max_chars:
            if buffer and "\n".join(buffer).strip():
                yield {
                    "position": position,
                    "title": title[:300],
                    "content": "\n".join(buffer),
                    "line_start": first_line,
                    "line_end": number - 1,
                }
                position += 1
            buffer, first_line = [], number
            if line.startswith("#"):
                title = line.lstrip("# ") or "正文"
        # Split oversized single lines instead of creating unbounded model inputs.
        if len(line) > max_chars:
            if buffer:
                yield {
                    "position": position,
                    "title": title[:300],
                    "content": "\n".join(buffer),
                    "line_start": first_line,
                    "line_end": number - 1,
                }
                position += 1
                buffer = []
            for start in range(0, len(line), max_chars):
                yield {
                    "position": position,
                    "title": title[:300],
                    "content": line[start : start + max_chars],
                    "line_start": number,
                    "line_end": number,
                }
                position += 1
            first_line = number + 1
        else:
            buffer.append(line)
    if buffer and "\n".join(buffer).strip():
        yield {
            "position": position,
            "title": title[:300],
            "content": "\n".join(buffer),
            "line_start": first_line,
            "line_end": len(content.splitlines()),
        }


def tokens(text):
    text = text.lower()
    result = re.findall(r"[a-z0-9_/.-]+", text)
    for part in re.findall(r"[\u4e00-\u9fff]+", text):
        result.extend(part[i : i + 2] for i in range(max(1, len(part) - 1)))
    return result


def embed(settings, texts):
    if not settings.embedding_model:
        return None
    with httpx.Client(timeout=settings.model_request_timeout, trust_env=False) as client:
        response = client.post(
            settings.ollama_url.rstrip("/") + "/api/embed",
            json={"model": settings.embedding_model, "input": texts, "truncate": False},
        )
        response.raise_for_status()
        vectors = response.json()["embeddings"]
    if len(vectors) != len(texts):
        raise ValueError("Embedding response count mismatch")
    if any(
        len(vector) != settings.embedding_dimensions
        or not all(math.isfinite(float(x)) for x in vector)
        or not any(float(x) != 0 for x in vector)
        for vector in vectors
    ):
        raise ValueError("Embedding dimensions or values are invalid")
    return vectors


def active_versions(session, site_id):
    versions = session.execute(
        select(DocumentVersion, Document)
        .join(Document)
        .join(Job)
        .where(Document.site_id == site_id, Job.status == "succeeded")
        .order_by(DocumentVersion.version.desc())
    ).all()
    latest = {}
    for version, document in versions:
        latest.setdefault(document.id, version.id)
    return list(latest.values())


def search(session, settings, site_id, version_ids, query, limit=5):
    if not version_ids:
        return {
            "items": [],
            "retrieval_mode": "keyword",
            "truncated": False,
            "limitations": ["调查创建时没有已完成索引的知识文档。"],
        }
    terms = list(dict.fromkeys(tokens(query)))[:40]
    filters = [KnowledgeChunk.site_id == site_id, KnowledgeChunk.version_id.in_(version_ids)]
    keyword_filters = filters + (
        [or_(*[KnowledgeChunk.content.icontains(term, autoescape=True) for term in terms])] if terms else []
    )
    count = session.scalar(select(func.count()).select_from(KnowledgeChunk).where(*keyword_filters))
    rows = list(
        session.scalars(
            select(KnowledgeChunk).where(*keyword_filters).order_by(KnowledgeChunk.id).limit(5000)
        )
    )
    counters = [Counter(tokens(row.title + " " + row.content)) for row in rows]
    average = sum(sum(c.values()) for c in counters) / max(1, len(counters))
    frequencies = {term: sum(term in c for c in counters) for term in terms}
    scores = {}
    for row, counter in zip(rows, counters):
        score, length = 0.0, sum(counter.values())
        for term in terms:
            frequency = counter[term]
            inverse = math.log(1 + (len(rows) - frequencies[term] + 0.5) / (frequencies[term] + 0.5))
            score += inverse * frequency * 2.2 / (frequency + 1.2 * (0.25 + 0.75 * length / max(1, average)))
        if score > 0:
            scores[row.id] = score
    lexical = sorted(scores, key=lambda key: (-scores[key], key))[:50]
    by_id = {row.id: row for row in rows}
    ranks, limitations, mode = [lexical], [], "keyword"
    truncated = count > 5000
    if settings.embedding_model:
        eligible = list(
            session.scalars(
                select(DocumentVersion.id).where(
                    DocumentVersion.id.in_(version_ids),
                    DocumentVersion.embedding_model == settings.embedding_model,
                )
            )
        )
        if eligible:
            try:
                vector = embed(settings, [query])[0]
                semantic_filters = [
                    KnowledgeChunk.site_id == site_id,
                    KnowledgeChunk.version_id.in_(eligible),
                    KnowledgeChunk.embedding.is_not(None),
                ]
                if session.bind.dialect.name == "postgresql":
                    distance = KnowledgeChunk.embedding.cosine_distance(vector)
                    semantic = list(
                        session.scalars(
                            select(KnowledgeChunk).where(*semantic_filters).order_by(distance).limit(50)
                        )
                    )
                else:
                    all_rows = list(
                        session.scalars(
                            select(KnowledgeChunk)
                            .where(*semantic_filters)
                            .order_by(KnowledgeChunk.id)
                            .limit(5001)
                        )
                    )
                    truncated |= len(all_rows) > 5000

                    def similarity(row):
                        if len(row.embedding) != len(vector):
                            return -1
                        norm = math.sqrt(sum(x * x for x in row.embedding) * sum(x * x for x in vector))
                        return sum(a * b for a, b in zip(row.embedding, vector)) / norm if norm else -1

                    semantic = sorted(all_rows[:5000], key=similarity, reverse=True)[:50]
                ranks.append([row.id for row in semantic])
                by_id.update({row.id: row for row in semantic})
                mode = "hybrid"
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                limitations.append("向量检索暂不可用，当前使用关键词检索。")
        else:
            limitations.append("快照中的文档未使用当前向量模型索引，当前使用关键词检索。")
    else:
        limitations.append("未配置向量模型，当前使用关键词检索。")
    fused = {}
    for ranking in ranks:
        for index, key in enumerate(ranking, 1):
            fused[key] = fused.get(key, 0) + 1 / (60 + index)
    items = []
    for key in sorted(fused, key=lambda key: (-fused[key], key))[:limit]:
        row = by_id[key]
        version = session.get(DocumentVersion, row.version_id)
        document = session.get(Document, version.document_id)
        items.append(
            {
                "chunk_id": row.id,
                "document_id": document.id,
                "version_id": version.id,
                "version": version.version,
                "document_name": document.name,
                "title": row.title,
                "content": row.content,
                "line_start": row.line_start,
                "line_end": row.line_end,
                "score": fused[key],
            }
        )
    return {"items": items, "retrieval_mode": mode, "limitations": limitations, "truncated": truncated}
