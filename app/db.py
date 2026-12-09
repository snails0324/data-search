from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import DB_PATH, ensure_dirs


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect() -> sqlite3.Connection:
    ensure_dirs()
    connection = sqlite3.connect(DB_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    return connection


def init_db() -> None:
    with connect() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                query TEXT NOT NULL,
                mode TEXT NOT NULL,
                intent_type TEXT NOT NULL DEFAULT 'general',
                plan_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'planned',
                progress_json TEXT NOT NULL DEFAULT '{}',
                summary_json TEXT NOT NULL DEFAULT '{}',
                export_path TEXT,
                error TEXT,
                created_at TEXT NOT NULL,
                started_at TEXT,
                finished_at TEXT
            );

            CREATE TABLE IF NOT EXISTS sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                media_type TEXT NOT NULL,
                domain TEXT NOT NULL,
                result_url TEXT NOT NULL,
                asset_url TEXT,
                title TEXT,
                snippet TEXT,
                policy_status TEXT NOT NULL DEFAULT 'review',
                selected INTEGER NOT NULL DEFAULT 0,
                discovered_at TEXT NOT NULL,
                FOREIGN KEY(task_id) REFERENCES tasks(id)
            );

            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                source_url TEXT NOT NULL,
                title TEXT,
                content TEXT NOT NULL,
                content_path TEXT NOT NULL,
                html_path TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                language TEXT,
                relevance_reason TEXT,
                crawled_at TEXT NOT NULL,
                FOREIGN KEY(task_id) REFERENCES tasks(id)
            );

            CREATE TABLE IF NOT EXISTS images (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                source_url TEXT NOT NULL,
                page_url TEXT,
                image_path TEXT NOT NULL,
                title TEXT,
                alt_text TEXT,
                width INTEGER,
                height INTEGER,
                mime_type TEXT,
                crawled_at TEXT NOT NULL,
                FOREIGN KEY(task_id) REFERENCES tasks(id)
            );

            CREATE TABLE IF NOT EXISTS extractions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                document_id INTEGER NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(task_id) REFERENCES tasks(id),
                FOREIGN KEY(document_id) REFERENCES documents(id)
            );

            CREATE INDEX IF NOT EXISTS idx_sources_task_media ON sources(task_id, media_type);
            CREATE INDEX IF NOT EXISTS idx_documents_task ON documents(task_id);
            CREATE INDEX IF NOT EXISTS idx_images_task ON images(task_id);
            """
        )


def create_task(task_id: str, query: str, mode: str, plan: dict[str, Any]) -> None:
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO tasks (id, query, mode, intent_type, plan_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                task_id,
                query,
                mode,
                plan.get("intent_type", "general"),
                json.dumps(plan, ensure_ascii=False),
                now_iso(),
            ),
        )


def get_task(task_id: str) -> dict[str, Any] | None:
    with connect() as connection:
        row = connection.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        return None
    result = dict(row)
    for field in ("plan_json", "progress_json", "summary_json"):
        result[field[:-5] if field.endswith("_json") else field] = json.loads(result.pop(field) or "{}")
    return result


def update_task(task_id: str, **values: Any) -> None:
    if not values:
        return
    encoded: dict[str, Any] = {}
    for key, value in values.items():
        if key.endswith("_json") and not isinstance(value, str):
            encoded[key] = json.dumps(value, ensure_ascii=False)
        else:
            encoded[key] = value
    assignments = ", ".join(f"{key} = ?" for key in encoded)
    with connect() as connection:
        connection.execute(
            f"UPDATE tasks SET {assignments} WHERE id = ?",
            (*encoded.values(), task_id),
        )


def mark_interrupted_tasks() -> int:
    """Mark background tasks left active after a service restart.

    The executor is in-memory, so a process restart cannot continue its old
    worker. Preserve all collected rows/files, but expose the interruption to
    the Web UI instead of leaving a permanently misleading ``crawling`` state.
    """
    active_statuses = ("queued", "crawling", "cleaning", "discovering")
    message = "服務重新啟動，上一輪背景工作已中斷；原始資料仍保留，請重新搜尋或重新確認來源。"
    changed = 0
    with connect() as connection:
        rows = connection.execute(
            "SELECT id, progress_json FROM tasks WHERE status IN (?, ?, ?, ?)",
            active_statuses,
        ).fetchall()
        for row in rows:
            progress = json.loads(row["progress_json"] or "{}")
            progress.update({"stage": "interrupted", "last_updated": now_iso(), "error": message})
            connection.execute(
                "UPDATE tasks SET status = ?, error = ?, progress_json = ? WHERE id = ?",
                ("interrupted", message, json.dumps(progress, ensure_ascii=False), row["id"]),
            )
            changed += 1
    return changed


def add_sources(task_id: str, sources: list[dict[str, Any]]) -> None:
    with connect() as connection:
        # Source discovery is repeatable. Replace the previous candidate set
        # so retrying a search cannot inflate result counts with duplicates.
        connection.execute("DELETE FROM sources WHERE task_id = ?", (task_id,))
        connection.executemany(
            """
            INSERT INTO sources
                (task_id, media_type, domain, result_url, asset_url, title, snippet, policy_status, discovered_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    task_id,
                    source.get("media_type", "text"),
                    source.get("domain", ""),
                    source.get("result_url", ""),
                    source.get("asset_url"),
                    source.get("title", ""),
                    source.get("snippet", ""),
                    source.get("policy_status", "review"),
                    now_iso(),
                )
                for source in sources
            ],
        )


def source_summary(task_id: str) -> dict[str, list[dict[str, Any]]]:
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT media_type, domain, COUNT(*) AS result_count,
                   MAX(selected) AS selected,
                   GROUP_CONCAT(title, ' || ') AS titles
            FROM sources
            WHERE task_id = ?
            GROUP BY media_type, domain
            ORDER BY media_type, result_count DESC, domain
            """,
            (task_id,),
        ).fetchall()
    output = {"text": [], "image": []}
    for row in rows:
        item = dict(row)
        item["selected"] = bool(item["selected"])
        item["titles"] = (item.get("titles") or "").split(" || ")[:3]
        output.setdefault(item["media_type"], []).append(item)
    return output


def mark_selected(task_id: str, media_type: str, domains: list[str]) -> None:
    with connect() as connection:
        connection.execute(
            "UPDATE sources SET selected = 0 WHERE task_id = ? AND media_type = ?",
            (task_id, media_type),
        )
        if domains:
            placeholders = ",".join("?" for _ in domains)
            connection.execute(
                f"UPDATE sources SET selected = 1 WHERE task_id = ? AND media_type = ? AND domain IN ({placeholders})",
                (task_id, media_type, *domains),
            )


def selected_sources(task_id: str, media_type: str) -> list[dict[str, Any]]:
    with connect() as connection:
        rows = connection.execute(
            "SELECT * FROM sources WHERE task_id = ? AND media_type = ? AND selected = 1",
            (task_id, media_type),
        ).fetchall()
    return [dict(row) for row in rows]


def insert_document(values: dict[str, Any]) -> int:
    with connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO documents
                (task_id, source_url, title, content, content_path, html_path, content_hash,
                 language, relevance_reason, crawled_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                values["task_id"], values["source_url"], values.get("title", ""), values["content"],
                values["content_path"], values["html_path"], values["content_hash"],
                values.get("language", ""), values.get("relevance_reason", ""), now_iso(),
            ),
        )
        return int(cursor.lastrowid)


def document_hash_exists(task_id: str, content_hash: str) -> bool:
    with connect() as connection:
        row = connection.execute(
            "SELECT 1 FROM documents WHERE task_id = ? AND content_hash = ? LIMIT 1",
            (task_id, content_hash),
        ).fetchone()
    return row is not None


def insert_image(values: dict[str, Any]) -> int:
    with connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO images
                (task_id, source_url, page_url, image_path, title, alt_text, width, height, mime_type, crawled_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                values["task_id"], values["source_url"], values.get("page_url", ""), values["image_path"],
                values.get("title", ""), values.get("alt_text", ""), values.get("width"), values.get("height"),
                values.get("mime_type", ""), now_iso(),
            ),
        )
        return int(cursor.lastrowid)


def insert_extraction(task_id: str, document_id: int, payload: dict[str, Any]) -> None:
    with connect() as connection:
        connection.execute(
            "INSERT INTO extractions (task_id, document_id, payload_json, created_at) VALUES (?, ?, ?, ?)",
            (task_id, document_id, json.dumps(payload, ensure_ascii=False), now_iso()),
        )


def list_extractions(task_id: str) -> list[dict[str, Any]]:
    with connect() as connection:
        rows = connection.execute(
            "SELECT document_id, payload_json FROM extractions WHERE task_id = ? ORDER BY id",
            (task_id,),
        ).fetchall()
    return [
        {"document_id": int(row["document_id"]), "payload": json.loads(row["payload_json"] or "{}")}
        for row in rows
    ]


def list_documents(task_id: str, limit: int = 100) -> list[dict[str, Any]]:
    with connect() as connection:
        rows = connection.execute(
            "SELECT id, source_url, title, content_path, html_path, language, crawled_at FROM documents WHERE task_id = ? ORDER BY id DESC LIMIT ?",
            (task_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def list_images(task_id: str, limit: int = 100) -> list[dict[str, Any]]:
    with connect() as connection:
        rows = connection.execute(
            "SELECT id, source_url, page_url, image_path, title, alt_text, width, height, mime_type, crawled_at FROM images WHERE task_id = ? ORDER BY id DESC LIMIT ?",
            (task_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def search_documents(query: str, task_id: str | None = None, limit: int = 6) -> list[dict[str, Any]]:
    terms = [term.strip().lower() for term in query.replace("，", " ").replace(",", " ").split() if term.strip()]
    with connect() as connection:
        if terms:
            clauses = "(" + " OR ".join("LOWER(content) LIKE ?" for _ in terms) + ")"
            params: list[Any] = [f"%{term}%" for term in terms]
        else:
            clauses, params = "1 = 1", []
        if task_id:
            clauses += " AND task_id = ?"
            params.append(task_id)
        params.append(limit)
        rows = connection.execute(
            f"SELECT id, task_id, source_url, title, content, content_path, html_path, content_hash, language, relevance_reason, crawled_at FROM documents WHERE {clauses} ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()
    return [dict(row) for row in rows]
