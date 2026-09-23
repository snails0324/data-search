from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db
from .config import DATA_DIR, EXPORT_DIR, ensure_dirs
from .crawler import run_task
from .llm import OllamaClient
from .rag import retrieve_context
from .search import discover_sources


ensure_dirs()
db.init_db()
db.mark_interrupted_tasks()

app = FastAPI(title="Data Search", version="0.1.0")
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
app.mount("/data", StaticFiles(directory=DATA_DIR), name="data")

executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="data-search")
llm = OllamaClient()


class PlanRequest(BaseModel):
    mode: Literal["text", "image", "mixed"]
    query: str = Field(min_length=1, max_length=300)


class DiscoverRequest(BaseModel):
    task_id: str
    plan: dict


class CollectRequest(BaseModel):
    task_id: str
    plan: dict
    text_domains: list[str] = Field(default_factory=list)
    image_domains: list[str] = Field(default_factory=list)
    confirm: bool = False


class QueryRequest(BaseModel):
    task_id: str | None = None
    question: str = Field(min_length=1, max_length=1000)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "model": llm.model}


@app.post("/api/plan")
def create_plan(request: PlanRequest) -> dict:
    rag = retrieve_context(request.query.strip())
    plan = llm.plan(request.query.strip(), request.mode, rag.get("text", ""))
    plan["rag"] = {
        "used": bool(rag.get("matches")),
        "matches": int(rag.get("matches", 0)),
        "task_ids": list(rag.get("task_ids", []))[:6],
    }
    task_id = uuid.uuid4().hex[:12]
    plan["mode"] = request.mode
    plan["query"] = request.query.strip()
    db.create_task(task_id, request.query.strip(), request.mode, plan)
    return {"task_id": task_id, "plan": plan}


@app.post("/api/discover")
def discover(request: DiscoverRequest) -> dict:
    task = db.get_task(request.task_id)
    if not task:
        raise HTTPException(status_code=404, detail="找不到任務")
    plan = {**task["plan"], **request.plan}
    db.update_task(
        request.task_id,
        plan_json=plan,
        intent_type=plan.get("intent_type", "general"),
        status="discovering",
        error=None,
        progress_json={
            "stage": "source_search",
            "media_type": plan.get("mode", "mixed"),
            "completed_queries": 0,
            "total_queries": 0,
            "candidate_count": 0,
            "domain_count": 0,
        },
    )

    def update_discovery_progress(progress: dict) -> None:
        db.update_task(request.task_id, progress_json=progress)

    candidates = discover_sources(plan, progress_callback=update_discovery_progress)
    mode = plan.get("mode", "mixed")
    required_media = {"image"} if mode == "image" else {"text"} if mode == "text" else {"text", "image"}
    available_media = {item.get("media_type") for item in candidates}
    if not required_media.issubset(available_media):
        message = "來源搜尋服務暫時沒有回傳可驗證結果，系統已完成自動重試；請稍後按一次重新搜尋，不會開始爬蟲。"
        db.update_task(
            request.task_id,
            status="source_search_failed",
            error=message,
            progress_json={
                "stage": "source_search_failed",
                "candidate_count": len(candidates),
                "domain_count": len({item.get("domain") for item in candidates if item.get("domain")}),
            },
        )
        raise HTTPException(
            status_code=503,
            detail=message,
        )
    db.add_sources(request.task_id, candidates)
    db.update_task(
        request.task_id,
        status="awaiting_source_confirmation",
        progress_json={
            "stage": "awaiting_source_confirmation",
            "candidate_count": len(candidates),
            "domain_count": len({item.get("domain") for item in candidates if item.get("domain")}),
            "text_count": sum(1 for item in candidates if item.get("media_type") == "text"),
            "image_count": sum(1 for item in candidates if item.get("media_type") == "image"),
        },
    )
    return {"task_id": request.task_id, "sources": db.source_summary(request.task_id)}


@app.get("/api/tasks/{task_id}")
def get_task(task_id: str) -> dict:
    task = db.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="找不到任務")
    return task


@app.get("/api/tasks/{task_id}/sources")
def get_sources(task_id: str) -> dict:
    if not db.get_task(task_id):
        raise HTTPException(status_code=404, detail="找不到任務")
    return db.source_summary(task_id)


@app.post("/api/collect")
def collect(request: CollectRequest) -> dict:
    if not request.confirm:
        raise HTTPException(status_code=400, detail="需要使用者確認後才能開始爬取")
    task = db.get_task(request.task_id)
    if not task:
        raise HTTPException(status_code=404, detail="找不到任務")
    plan = {**task["plan"], **request.plan}
    if plan.get("mode") in {"text", "mixed"} and not request.text_domains:
        raise HTTPException(status_code=400, detail="請至少選擇一個文字來源網域")
    if plan.get("mode") in {"image", "mixed"} and not request.image_domains:
        raise HTTPException(status_code=400, detail="請至少選擇一個圖片來源網域")
    db.update_task(
        request.task_id,
        plan_json=plan,
        status="queued",
        progress_json={
            "stage": "queued",
            "selected_text_domains": len(request.text_domains),
            "selected_image_domains": len(request.image_domains),
            "text_count": 0,
            "image_count": 0,
        },
    )
    db.mark_selected(request.task_id, "text", request.text_domains)
    db.mark_selected(request.task_id, "image", request.image_domains)
    executor.submit(run_task, request.task_id, request.text_domains, request.image_domains)
    return {"task_id": request.task_id, "status": "queued"}


@app.get("/api/tasks/{task_id}/data")
def get_data(task_id: str) -> dict:
    if not db.get_task(task_id):
        raise HTTPException(status_code=404, detail="找不到任務")
    documents = db.list_documents(task_id)
    images = db.list_images(task_id)
    for image in images:
        image["preview_url"] = "/data/" + image["image_path"]
    return {"documents": documents, "images": images}


@app.get("/api/tasks/{task_id}/export")
def export_file(task_id: str) -> FileResponse:
    task = db.get_task(task_id)
    if not task or not task.get("export_path"):
        raise HTTPException(status_code=404, detail="此任務沒有 Excel 匯出檔")
    path = Path(task["export_path"])
    if not path.is_absolute():
        path = EXPORT_DIR / path
    if not path.exists():
        raise HTTPException(status_code=404, detail="Excel 檔案尚未建立")
    return FileResponse(path, filename=path.name, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.post("/api/query")
def query_local(request: QueryRequest) -> dict:
    documents = db.search_documents(request.question, request.task_id, limit=6)
    answer = llm.answer(request.question, documents)
    return {
        "answer": answer,
        "sources": [{"title": doc.get("title"), "url": doc.get("source_url")} for doc in documents],
    }
