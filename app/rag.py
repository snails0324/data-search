"""Small local retrieval layer for adaptive collection planning.

The first version deliberately uses the existing SQLite database instead of
requiring another vector database or a second model download.  It retrieves
similar historical tasks and local documents, then formats them as planning
context for Ollama.  The stored material is guidance only; the planner must
not copy old extracted values into a new task.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any
from urllib.parse import urlparse

from . import db


_STOP_WORDS = {
    "資料", "數據", "資料集", "數據集", "查詢", "搜尋", "種類", "名稱", "清單", "列表",
    "有哪些", "一般", "文字", "圖片", "圖片資料", "的", "與", "及", "和", "或", "to", "for",
    "the", "data", "dataset", "list", "types", "names", "images", "image",
}


def _tokens(value: str) -> Counter[str]:
    text = str(value or "").casefold()
    tokens: list[str] = re.findall(r"[a-z0-9][a-z0-9_+.-]*", text)
    cjk = "".join(char for char in text if "\u4e00" <= char <= "\u9fff")
    tokens.extend(cjk[index : index + 2] for index in range(max(0, len(cjk) - 1)))
    tokens.extend(cjk[index : index + 3] for index in range(max(0, len(cjk) - 2)))
    return Counter(token for token in tokens if len(token) >= 2 and token not in _STOP_WORDS)


def _similarity(query: str, text: str) -> float:
    query_tokens = _tokens(query)
    if not query_tokens:
        return 0.0
    text_tokens = _tokens(text)
    overlap = sum(min(count, text_tokens[token]) for token, count in query_tokens.items())
    if not overlap:
        return 0.0
    return overlap / max(1, sum(query_tokens.values()))


def _json(value: str | None) -> dict[str, Any]:
    try:
        parsed = json.loads(value or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, json.JSONDecodeError):
        return {}


def _lesson(summary: dict[str, Any], plan: dict[str, Any]) -> str:
    accepted = int(summary.get("list_count") or summary.get("numeric_count") or summary.get("text_count") or 0)
    filtered = int(summary.get("filtered_out_of_scope") or 0)
    if filtered and filtered >= max(accepted, 1) * 0.5:
        return "離題頁面比例偏高；下一次要縮小來源主題，並在抽取後做更嚴格的項目驗證。"
    if summary.get("target_reached") is False:
        return "沒有達到目標數量；下一次需要擴大來源類型、同義詞與分頁探索。"
    if plan.get("intent_type") == "list":
        return "清單任務已達標；可沿用有效來源類型，但仍要保留來源證據並去除跨主題項目。"
    return "這筆任務可作為一般來源與欄位規劃參考。"


def retrieve_context(query: str, limit: int = 6) -> dict[str, Any]:
    """Retrieve local planning evidence from prior tasks and saved documents."""
    query = str(query or "").strip()
    if not query:
        return {"text": "", "matches": 0, "task_ids": []}

    with db.connect() as connection:
        task_rows = connection.execute(
            """
            SELECT id, query, mode, intent_type, plan_json, summary_json, status, created_at
            FROM tasks
            WHERE query IS NOT NULL AND query <> ''
            ORDER BY created_at DESC
            LIMIT 300
            """
        ).fetchall()
        ranked_tasks: list[tuple[float, Any]] = []
        for row in task_rows:
            plan = _json(row["plan_json"])
            searchable = " ".join(
                [
                    row["query"] or "",
                    plan.get("collection_subject", ""),
                    " ".join(str(item) for item in plan.get("text_queries", [])[:8]),
                    " ".join(str(item) for item in plan.get("image_queries", [])[:4]),
                ]
            )
            score = _similarity(query, searchable)
            if score:
                ranked_tasks.append((score, row))
        ranked_tasks.sort(key=lambda item: (item[0], item[1]["created_at"] or ""), reverse=True)
        ranked_tasks = ranked_tasks[:limit]

        parts: list[str] = []
        task_ids: list[str] = []
        for score, row in ranked_tasks:
            plan = _json(row["plan_json"])
            summary = _json(row["summary_json"])
            task_id = str(row["id"])
            task_ids.append(task_id)
            document_urls = [
                item[0]
                for item in connection.execute(
                    "SELECT source_url FROM documents WHERE task_id = ?",
                    (task_id,),
                ).fetchall()
            ]
            domain_counts = Counter(urlparse(url).netloc for url in document_urls if url)
            domains = [domain for domain, _ in domain_counts.most_common(6)]
            fields = [str(item.get("name", "")) for item in plan.get("field_proposal", []) if isinstance(item, dict)]
            subject = plan.get("collection_subject") or plan.get("entity_label") or "未記錄"
            parts.append(
                "\n".join(
                    [
                        f"[相似歷史任務，檢索分數 {score:.2f}]",
                        f"查詢：{row['query']}",
                        f"模式／意圖：{row['mode']}／{row['intent_type']}；狀態：{row['status']}",
                        f"蒐集主體：{subject}",
                        f"欄位：{', '.join(fields[:8]) or '無'}",
                        f"實際保存來源網域：{', '.join(domains[:6]) or '無'}",
                        f"清洗統計：文章 {summary.get('text_count', 0)}、清單 {summary.get('list_count', 0)}、有效數值 {summary.get('numeric_count', 0)}、離題 {summary.get('filtered_out_of_scope', 0)}",
                        f"可學習的策略：{_lesson(summary, plan)}",
                    ]
                )
            )

        # Use titles and URLs as a lightweight local evidence lane.  This is
        # intentionally capped so a large old crawl cannot flood the planner.
        doc_candidates = connection.execute(
            """
            SELECT task_id, source_url, title, content
            FROM documents
            ORDER BY id DESC
            LIMIT 500
            """
        ).fetchall()
        ranked_docs: list[tuple[float, Any]] = []
        for row in doc_candidates:
            score = _similarity(query, f"{row['title'] or ''}\n{row['source_url'] or ''}\n{(row['content'] or '')[:2500]}")
            if score:
                ranked_docs.append((score, row))
        ranked_docs.sort(key=lambda item: item[0], reverse=True)
        if ranked_docs:
            parts.append("[本地文章證據，只用於判斷來源與主題，不可直接當新資料]")
            for score, row in ranked_docs[: min(6, limit)]:
                parts.append(
                    f"- 分數 {score:.2f}；標題：{row['title'] or '無標題'}；網址：{row['source_url']}"
                )

    if not parts:
        return {"text": "", "matches": 0, "task_ids": []}
    return {
        "text": "\n\n".join(parts)[:14000],
        "matches": len(ranked_tasks),
        "task_ids": task_ids,
    }
