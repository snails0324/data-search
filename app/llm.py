from __future__ import annotations

import json
import re
from typing import Any

import httpx

from .config import DEFAULT_TARGET_ITEMS, LIST_TARGET_ITEMS, OLLAMA_HOST, OLLAMA_MODEL


class OllamaError(RuntimeError):
    pass


SENSOR_QUERY_MARKERS = (
    "感測器", "感測", "電子鼻", "嗅覺", "氣味", "氣體", "sensor", "electronic nose",
    "e-nose", "odor", "odour", "gas", "voc", "volatile",
)
SENSOR_MEASUREMENT_MARKERS = (
    "數值", "數據", "資料", "濃度", "輸出", "讀值", "反應", "靈敏度", "response",
    "reading", "signal", "concentration", "sensitivity", "data",
)


def is_sensor_numeric_query(query: str) -> bool:
    """Recognize sensor/odor queries that need measurements, not a name list."""
    lowered = query.casefold()
    return any(marker.casefold() in lowered for marker in SENSOR_QUERY_MARKERS) and any(
        marker.casefold() in lowered for marker in SENSOR_MEASUREMENT_MARKERS
    )


def numeric_query_reason(query: str) -> str:
    lowered = query.casefold()
    if is_sensor_numeric_query(query):
        return "查詢包含氣味／氣體、感測器與數值或濃度關鍵字，已判定為感測器數值資料需求。"
    if any(marker in lowered for marker in ("馬達", "電動機", "直流", "motor", "dc motor")):
        return "查詢包含馬達與數值／規格關鍵字，已判定為馬達數值資料需求。"
    return "查詢包含數值、資料或規格關鍵字，已判定為一般數值資料需求。"


def _json_from_text(value: str) -> dict[str, Any]:
    value = value.strip()
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", value, flags=re.DOTALL)
        if not match:
            return {}
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}


class OllamaClient:
    def __init__(self, host: str = OLLAMA_HOST, model: str = OLLAMA_MODEL) -> None:
        self.host = host.rstrip("/")
        self.model = model

    def chat(self, messages: list[dict[str, str]], response_schema: dict[str, Any] | None = None) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": False,
            "options": {"temperature": 0},
        }
        if response_schema:
            payload["format"] = response_schema
        try:
            response = httpx.post(f"{self.host}/api/chat", json=payload, timeout=180)
            response.raise_for_status()
            return str(response.json().get("message", {}).get("content", ""))
        except Exception as exc:  # noqa: BLE001 - surfaced as a user-facing local runtime error
            raise OllamaError(f"Ollama request failed: {exc}") from exc

    def plan(self, query: str, mode: str, rag_context: str = "") -> dict[str, Any]:
        schema = {
            "type": "object",
            "properties": {
                "intent_type": {"type": "string", "enum": ["general", "numeric", "list"]},
                "data_type": {"type": "string", "enum": ["documents", "numeric_table", "list", "images", "mixed_records"]},
                "reason": {"type": "string"},
                "collection_subject": {"type": "string"},
                "include_rules": {"type": "array", "items": {"type": "string"}},
                "exclude_rules": {"type": "array", "items": {"type": "string"}},
                "source_strategy": {"type": "array", "items": {"type": "string"}},
                "target_count": {"type": "integer", "minimum": 1},
                "deduplicate_by": {"type": "array", "items": {"type": "string"}},
                "save_full_text": {"type": "boolean"},
                "need_images": {"type": "boolean"},
                "text_queries": {"type": "array", "items": {"type": "string"}},
                "image_queries": {"type": "array", "items": {"type": "string"}},
                "field_proposal": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "description": {"type": "string"},
                            "unit": {"type": "string"},
                        },
                        "required": ["name", "description", "unit"],
                    },
                },
            },
            "required": [
                "intent_type", "data_type", "reason", "collection_subject", "include_rules",
                "exclude_rules", "source_strategy", "target_count", "deduplicate_by",
                "save_full_text", "need_images", "text_queries", "image_queries", "field_proposal",
            ],
        }
        prompt = f"""
你是資料蒐集 Agent 的規劃器。請用繁體中文理解使用者查詢，不要自己開始上網。
資料模式是：{mode}
使用者查詢是：{query}

請判斷這是一般文件、數值表格、名稱清單、圖片或混合結構資料。
intent_type 使用 general、numeric 或 list；data_type 使用 documents、numeric_table、list、images 或 mixed_records。
搜尋詞是用來做第一階段來源探索，不是最後的答案。一般文字請產生 8 到 12 個不同角度的文字搜尋詞；numeric 請產生 12 到 20 個；list 請產生 16 到 24 個。image 搜尋詞請產生 8 到 12 個。
每組搜尋詞都要保留原始語意，並涵蓋：中文同義詞、英文術語、常見縮寫、dataset/data/CSV、研究論文或報告、規格書／產品頁（適用時）以及不同資料來源類型。圖片查詢必須至少包含 3 個英文翻譯、羅馬拼音、正式名稱或常見別名變體；若是人物、歌曲、迷因、品牌或作品，請加入可用的英文名稱與相關關鍵詞，不要只回傳「原詞 圖片」。不要只重複同一句，也不要擴大成無關主題。
如果是 numeric，提出可能需要的欄位；不確定的欄位也只能列為建議，之後要讓使用者確認。
如果是 general 或 list，field_proposal 必須是空陣列。像「植物種類」「常見植物名稱」「有哪些植物」「病症種類」「疾病名稱清單」應判斷為 list，並讓後續流程只輸出名稱清單。
collection_subject 要用一句話定義「最後每一筆資料到底是什麼」，例如「單一植物名稱」「單一疾病名稱」「具體顏色名稱」或「直流馬達的一組量測紀錄」。
include_rules 請列出判斷一筆資料可以保留的規則；exclude_rules 請列出容易混入但不屬於目標的內容。這兩組規則要針對本次查詢，不要使用空泛的「相關即可」。
source_strategy 請列出本次應優先探索的來源類型，例如官方資料庫、學術論文、一般網站、產品規格頁、社群或公開資料集；不要限定單一網站。
target_count 是清洗、驗證、去重後的有效資料目標，不是搜尋頁數。deduplicate_by 請列出適合本任務的穩定去重鍵。
need_images 只有使用者要求圖片或選擇圖文混合時才為 true；save_full_text 只有需要保存文章內容時才為 true。
只回傳符合 JSON Schema 的 JSON。

以下是從本機歷史任務與文章檢索到的參考資料。它只能用來學習來源策略與避免已知錯誤，不能把舊任務的清單或數值直接複製到新任務：
{rag_context[:14000] if rag_context else "（沒有相似的本機歷史資料，請依本次查詢自行建立規則。）"}
"""
        try:
            result = _json_from_text(
                self.chat(
                    [
                        {"role": "system", "content": "你是嚴謹的資料規劃器，不能捏造資料。"},
                        {"role": "user", "content": prompt},
                    ],
                    response_schema=schema,
                )
            )
            return self._normalize_plan(result, query, mode)
        except OllamaError:
            return fallback_plan(query, mode)

    def extract_records(self, content: str, fields: list[dict[str, Any]]) -> dict[str, Any]:
        field_names = [str(field.get("name", "")).strip() for field in fields if field.get("name")]
        properties: dict[str, Any] = {
            name: {"type": ["string", "number", "null"]} for name in field_names
        }
        properties["原文片段"] = {"type": ["string", "null"]}
        schema = {
            "type": "object",
            "properties": {
                "records": {
                    "type": "array",
                    "items": {"type": "object", "properties": properties},
                }
            },
            "required": ["records"],
        }
        prompt = f"""
請從下方文章中擷取與欄位有關的所有數值或規格資料，輸出 JSON。
欄位：{json.dumps(fields, ensure_ascii=False)}
規則：
1. 找不到就使用 null，不要猜測。
2. 同一篇文章有不同條件或不同數值時全部保留。
3. 保留原文片段，並保留單位與條件。
4. 只處理文章內容，不加入外部知識。

文章：
{content[:30000]}
"""
        try:
            result = _json_from_text(
                self.chat(
                    [
                        {"role": "system", "content": "你是資料抽取器，只能根據輸入文章回答。"},
                        {"role": "user", "content": prompt},
                    ],
                    response_schema=schema,
                )
            )
            return {"records": result.get("records", []) if isinstance(result.get("records", []), list) else []}
        except OllamaError:
            return {"records": []}

    def extract_list(
        self,
        content: str,
        entity_label: str = "項目名稱",
        query: str = "",
        collection_subject: str = "",
        include_rules: list[str] | None = None,
        exclude_rules: list[str] | None = None,
    ) -> dict[str, Any]:
        schema = {
            "type": "object",
            "properties": {
                "items": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["items"],
        }
        if "病症" in entity_label or "疾病" in entity_label:
            extraction_rules = """
3. 只輸出單一疾病、醫學病症、症候群或明確疾病名稱；排除單純症狀、身體部位、病因、風險因子、治療方式、藥物、檢查、預防措施、醫療科別、患者描述、行政文字、網址與資料庫編號。
4. 不要輸出文章標題、網站名稱、醫院或公司名稱、地點、分類標籤或「疾病、病症、症狀」等泛稱，除非它本身就是明確的疾病名稱。
"""
            system_prompt = "你是保守的疾病名稱清單抽取器，只能根據輸入文章回答。"
        elif "植物" in entity_label:
            extraction_rules = """
3. 只輸出單一植物的中文俗名或完整學名；排除科、屬、目、分類群、病害、昆蟲、動物、材料、化學品、量測欄位、活動名稱、行政文字、網址與資料庫編號。
4. 不要輸出文章標題、網站名稱、商品名稱、公司名稱或地點，除非它本身就是植物名稱。
"""
            system_prompt = "你是保守的植物名稱清單抽取器，只能根據輸入文章回答。"
        else:
            extraction_rules = """
3. 只輸出可獨立辨識的具體項目名稱；排除分類標籤、描述句、量測欄位、行政文字、網址與資料庫編號。
4. 不要輸出文章標題、網站名稱、商品名稱、公司名稱或地點，除非它本身就是要查詢的項目。
"""
            system_prompt = "你是保守的名稱清單抽取器，只能根據輸入文章回答。"
        include_text = "；".join(str(item).strip() for item in (include_rules or []) if str(item).strip())
        exclude_text = "；".join(str(item).strip() for item in (exclude_rules or []) if str(item).strip())
        prompt = f"""
請從下方文章擷取所有明確提到的{entity_label}，輸出 JSON。
這次使用者查詢：{query or entity_label}
這次真正要收集的資料：{collection_subject or entity_label}
保留判斷規則：{include_text or '只保留能獨立辨識且直接符合查詢主題的項目。'}
排除判斷規則：{exclude_text or '排除只是在文章中被提到、但本身不是查詢目標的產品、公司、網站、屬性、分類或描述。'}
規則：
1. 只保留文章中明確出現的名稱，不要使用外部知識或自行推測。
2. 一個名稱一個項目，去除重複、標點與泛稱分類詞。
{extraction_rules.strip()}
5. 找不到就回傳空陣列。

文章：
{content[:24000]}
"""
        try:
            result = _json_from_text(
                self.chat(
                    [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": prompt},
                    ],
                    response_schema=schema,
                )
            )
            items = result.get("items", [])
            return {"items": [str(item).strip() for item in items if str(item).strip()] if isinstance(items, list) else []}
        except OllamaError:
            return {"items": []}

    def validate_list_items(
        self,
        items: list[str],
        entity_label: str = "項目名稱",
        query: str = "",
        collection_subject: str = "",
        include_rules: list[str] | None = None,
        exclude_rules: list[str] | None = None,
    ) -> list[str]:
        """Use the local model as a second conservative gate for list candidates."""
        candidates = [str(item).strip() for item in items if str(item).strip()]
        if not candidates:
            return []
        schema = {
            "type": "object",
            "properties": {
                "keep_indices": {"type": "array", "items": {"type": "integer"}},
            },
            "required": ["keep_indices"],
        }
        if "病症" in entity_label or "疾病" in entity_label:
            subject = "單一疾病、醫學病症或症候群名稱"
            exclusions = "單純症狀、身體部位、病因、風險因子、治療方式、藥物、檢查、預防措施、醫療科別、病媒昆蟲、動物、單獨的病原體學名、患者描述、地名、人名、醫院或公司、行政文字、活動、用途、描述句、網址、編號"
            system_prompt = "你是極度保守的疾病名稱驗證器。"
        elif "植物" in entity_label:
            subject = "單一植物的中文俗名、栽培種名或完整學名"
            exclusions = "植物的科、屬、目、分類群、植物部位、材料、肥料、農藥、化學物質、營養成分、食品、飲品、藥品、昆蟲、動物、病害、地名、人名、歷史文化、行政文字、活動、用途、描述句、網址、編號"
            system_prompt = "你是極度保守的植物名稱驗證器。"
        else:
            subject = "可獨立辨識的具體項目名稱"
            exclusions = "分類標籤、描述句、量測欄位、地名、人名、公司或網站、行政文字、網址、編號"
            system_prompt = "你是極度保守的項目名稱驗證器。"
        include_text = "；".join(str(item).strip() for item in (include_rules or []) if str(item).strip())
        exclude_text = "；".join(str(item).strip() for item in (exclude_rules or []) if str(item).strip())
        prompt = f"""
你是資料清洗器。下列是模型從文章抽出的候選字串，請只保留「{subject}」。
使用者原始查詢：{query or entity_label}
本次蒐集主體：{collection_subject or entity_label}
額外保留規則：{include_text or '候選必須直接符合查詢主題。'}
額外排除規則：{exclude_text or '排除只是同頁出現但不屬於目標的跨主題項目。'}
必須排除：{exclusions}。
不要用外部知識補名字；只在候選本身明確符合查詢主題時保留。請回傳保留項目的 0-based index，不要回傳名稱文字。
候選：{json.dumps([{"index": i, "candidate": value} for i, value in enumerate(candidates)], ensure_ascii=False)}
"""
        try:
            result = _json_from_text(
                self.chat(
                    [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": prompt},
                    ],
                    response_schema=schema,
                )
            )
            indices = result.get("keep_indices", [])
            if not isinstance(indices, list):
                return []
            return [candidates[index] for index in indices if isinstance(index, int) and 0 <= index < len(candidates)]
        except OllamaError:
            return candidates

    def validate_plant_items(self, items: list[str]) -> list[str]:
        """Backward-compatible wrapper for older callers."""
        return self.validate_list_items(items, "植物名稱")

    def answer(self, question: str, documents: list[dict[str, Any]]) -> str:
        context = "\n\n".join(
            f"來源：{doc.get('source_url')}\n標題：{doc.get('title')}\n內容：{doc.get('content', '')[:5000]}"
            for doc in documents
        )
        if not context:
            return "本機資料庫中目前找不到足夠相關內容。"
        try:
            return self.chat(
                [
                    {"role": "system", "content": "你只能根據提供的本機資料回答，找不到就明確說明。回答後列出使用的來源網址。"},
                    {"role": "user", "content": f"問題：{question}\n\n本機資料：\n{context}"},
                ]
            )
        except OllamaError as exc:
            return str(exc)

    def score_sources(self, query: str, media_type: str, sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not sources:
            return []
        schema = {
            "type": "object",
            "properties": {
                "reviews": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "index": {"type": "integer"},
                            "keep": {"type": "boolean"},
                            "score": {"type": "number"},
                            "reason": {"type": "string"},
                        },
                        "required": ["index", "keep", "score", "reason"],
                    },
                }
            },
            "required": ["reviews"],
        }
        compact = [
            {
                "index": index,
                "domain": item.get("domain", ""),
                "title": item.get("title", "")[:160],
                "snippet": item.get("snippet", "")[:300],
                "url": item.get("result_url", "")[:220],
            }
            for index, item in enumerate(sources)
        ]
        prompt = f"""
你是來源初篩器。使用者查詢：{query}
資料類型：{media_type}
請逐筆判斷搜尋結果是否明顯與查詢主題相關。只根據標題、摘要、網域和網址判斷，不要猜測頁面內容。
keep=false 用於明顯不相關、搜尋引擎頁面、廣告導向、或與查詢只有偶然字串重疊的結果。
score 是 0 到 1 的相關性估計。只回傳 JSON。
候選：{json.dumps(compact, ensure_ascii=False)}
"""
        try:
            result = _json_from_text(
                self.chat(
                    [
                        {"role": "system", "content": "你是保守的網路資料來源審核器。"},
                        {"role": "user", "content": prompt},
                    ],
                    response_schema=schema,
                )
            )
            raw_reviews = result.get("reviews", [])
            if not isinstance(raw_reviews, list) or not raw_reviews:
                # Candidate discovery must remain usable when the local model
                # returns an empty or malformed review payload. The UI still
                # requires explicit user selection before crawling.
                return sources
            reviews = {int(item.get("index")): item for item in raw_reviews if isinstance(item, dict)}
            filtered: list[dict[str, Any]] = []
            for index, source in enumerate(sources):
                review = reviews.get(index, {})
                if bool(review.get("keep")) and float(review.get("score", 0)) >= 0.45:
                    filtered.append({**source, "relevance_score": float(review.get("score", 0)), "relevance_reason": review.get("reason", "")})
            return filtered
        except (OllamaError, TypeError, ValueError):
            return sources

    @staticmethod
    def _normalize_plan(result: dict[str, Any], query: str, mode: str) -> dict[str, Any]:
        plan = fallback_plan(query, mode)
        fallback_numeric = plan["intent_type"] == "numeric" and not is_list_query(query)
        if result.get("intent_type") in {"general", "numeric", "list"}:
            plan["intent_type"] = result["intent_type"]
        if result.get("data_type") in {"documents", "numeric_table", "list", "images", "mixed_records"}:
            plan["data_type"] = result["data_type"]
        if isinstance(result.get("target_count"), int) and result["target_count"] > 0:
            plan["target_count"] = min(result["target_count"], 10000)
        if isinstance(result.get("deduplicate_by"), list):
            plan["deduplicate_by"] = [str(value).strip() for value in result["deduplicate_by"] if str(value).strip()][:8]
        if isinstance(result.get("save_full_text"), bool):
            plan["save_full_text"] = result["save_full_text"]
        if isinstance(result.get("need_images"), bool):
            plan["need_images"] = result["need_images"]
        if isinstance(result.get("reason"), str) and result["reason"].strip():
            plan["reason"] = result["reason"].strip()
        if isinstance(result.get("collection_subject"), str) and result["collection_subject"].strip():
            plan["collection_subject"] = result["collection_subject"].strip()
        for key in ("include_rules", "exclude_rules", "source_strategy"):
            if isinstance(result.get(key), list):
                plan[key] = [str(value).strip() for value in result[key] if str(value).strip()][:12]
        for key in ("text_queries", "image_queries"):
            values = [str(value).strip() for value in result.get(key, []) if str(value).strip()]
            if values:
                if key == "text_queries":
                    limit = 24 if plan["intent_type"] == "list" or is_list_query(query) else 20 if plan["intent_type"] == "numeric" else 12
                else:
                    limit = 12
                plan[key] = values[:limit]
        if mode == "text":
            plan["image_queries"] = []
            plan["need_images"] = False
            if plan.get("data_type") == "images":
                plan["data_type"] = (
                    "numeric_table" if plan["intent_type"] == "numeric"
                    else "list" if plan["intent_type"] == "list"
                    else "documents"
                )
        elif mode == "image":
            plan["text_queries"] = []
            plan["need_images"] = True
            plan["save_full_text"] = False
            plan["data_type"] = "images"
        elif mode == "mixed":
            plan["need_images"] = True
        if plan["intent_type"] == "numeric" and isinstance(result.get("field_proposal"), list):
            plan["field_proposal"] = [
                {
                    "name": str(item.get("name", "")).strip(),
                    "description": str(item.get("description", "")).strip(),
                    "unit": str(item.get("unit", "")).strip(),
                }
                for item in result["field_proposal"]
                if isinstance(item, dict) and str(item.get("name", "")).strip()
            ]
        if fallback_numeric and plan["intent_type"] != "numeric":
            plan["intent_type"] = "numeric"
            plan["reason"] = numeric_query_reason(query)
            plan["list_target"] = None
            plan["data_type"] = "numeric_table"
            plan["target_count"] = DEFAULT_TARGET_ITEMS
            if not plan.get("field_proposal"):
                plan["field_proposal"] = fallback_plan(query, mode)["field_proposal"]
        if plan["intent_type"] != "numeric" and is_list_query(query):
            plan["intent_type"] = "list"
            plan["reason"] = "這是清單型需求，會從文章中抽取名稱並整理成 Excel。"
            plan["field_proposal"] = []
            plan["list_target"] = _requested_count(query)
            plan["data_type"] = "list" if mode != "image" else "images"
            plan["target_count"] = _requested_count(query)
            if mode in {"text", "mixed"}:
                expanded = list(dict.fromkeys([*list_search_terms(query), *plan.get("text_queries", [])]))
                plan["text_queries"] = expanded[:24]
        # The model may invent a convenient sample size such as 50. Only an
        # explicit user count is authoritative; otherwise keep the configured
        # default target (500 by default).
        normalized_target = _requested_count(query)
        plan["target_count"] = normalized_target
        if plan["intent_type"] == "list":
            plan["list_target"] = normalized_target
        if plan["intent_type"] == "numeric":
            plan["data_type"] = "numeric_table"
            plan["reason"] = numeric_query_reason(query)
            plan["text_queries"] = numeric_search_terms(query, plan.get("text_queries", []))
            if is_sensor_numeric_query(query):
                plan["field_proposal"] = fallback_plan(query, mode)["field_proposal"]
        elif plan["intent_type"] == "list" and mode != "image":
            plan["data_type"] = "list"
            plan["text_queries"] = list_search_terms(query, plan.get("text_queries", []))
        elif mode in {"text", "mixed"}:
            plan["text_queries"] = general_search_terms(query, plan.get("text_queries", []))
        if mode in {"image", "mixed"}:
            plan["image_queries"] = image_search_terms(query, plan.get("image_queries", []))
        if mode == "image":
            plan["data_type"] = "images"
        # Deterministic high-signal profiles are safety rails, not replacements
        # for the model.  Let Ollama add useful variants, but never let it
        # remove the exclusions that keep a list topic-bound.
        profile = collection_profile(query)
        if plan["intent_type"] == "list" or is_list_query(query):
            for key in ("include_rules", "exclude_rules", "source_strategy"):
                plan[key] = list(dict.fromkeys([*profile.get(key, []), *plan.get(key, [])]))[:12]
            if any(marker in query for marker in ("顏色", "色彩", "色名", "色號", "色碼")):
                plan["collection_subject"] = profile["collection_subject"]
        plan["target_count"] = max(1, int(plan.get("target_count") or (LIST_TARGET_ITEMS if plan["intent_type"] == "list" else DEFAULT_TARGET_ITEMS)))
        return plan


def collection_profile(query: str) -> dict[str, Any]:
    """Return a small deterministic guardrail for the planner and extractor.

    The local model remains responsible for unfamiliar topics.  These few
    high-signal profiles prevent a known ambiguity such as "顏色種類" from
    being interpreted as every noun appearing on a page.
    """
    text = str(query or "").strip()
    lowered = text.casefold()
    if any(marker in text for marker in ("顏色", "色彩", "色名", "色號", "色碼")):
        return {
            "collection_subject": "單一顏色名稱、標準色名或明確的色彩名稱",
            "include_rules": [
                "每筆必須是可以獨立使用的顏色名稱或色彩名稱",
                "可以保留中文、英文、常見別名與標準色名",
                "若查詢指定色碼，才把 HEX、RGB 或 HSL 當成欄位；本次未指定時不要把技術屬性當名稱",
            ],
            "exclude_rules": [
                "排除產品、品牌、公司、網站、作業系統、程式語言、CSS 屬性與 API 名稱",
                "排除文章標題、分類標籤、色彩模型欄位、數值、代碼與描述句",
                "排除只是在產品規格或教學頁面中提到顏色、但本身不是顏色名稱的詞",
            ],
            "source_strategy": [
                "優先色彩名稱表、設計／色彩資料庫與公開標準資料",
                "其次一般網站、教學頁與公開資料集，但必須逐筆驗證",
                "降低產品頁、軟體文件與只描述 CSS 屬性的頁面權重",
            ],
        }
    if any(marker in text for marker in ("植物", "花卉", "樹木", "草本", "木本")):
        return {
            "collection_subject": "單一植物中文俗名、栽培種名或完整學名",
            "include_rules": ["每筆是可獨立辨識的植物名稱", "保留俗名與完整學名"],
            "exclude_rules": ["排除科、屬、目、植物部位、病害、材料、產品、地名與描述句"],
            "source_strategy": ["植物資料庫、官方植物名錄、學術與一般園藝網站"],
        }
    if any(marker in text for marker in ("病症", "疾病", "病名", "症狀", "病理")):
        return {
            "collection_subject": "單一疾病、醫學病症或症候群名稱",
            "include_rules": ["每筆是可獨立辨識的疾病或病症名稱"],
            "exclude_rules": ["排除症狀、病因、藥物、治療、檢查、醫院、科別與描述句"],
            "source_strategy": ["官方衛生資料、醫學資料庫、學術論文與醫療網站"],
        }
    if any(marker in lowered for marker in ("rpm", "current", "speed", "電流", "轉速", "電壓", "規格", "數據", "資料")):
        return {
            "collection_subject": "符合查詢主題的一組可追溯量測或規格紀錄",
            "include_rules": ["每筆保留原始數值、單位、條件與來源文章"],
            "exclude_rules": ["排除沒有數值或沒有適用條件的泛泛描述"],
            "source_strategy": ["官方規格書、公開資料集、學術論文、研究報告與一般技術網站"],
        }
    if is_list_query(text):
        return {
            "collection_subject": f"查詢主題「{text}」下可獨立辨識的具體項目名稱",
            "include_rules": ["每筆必須直接符合查詢主題，且可單獨作為一筆資料"],
            "exclude_rules": ["排除分類標籤、文章標題、公司、網站、產品、地點、屬性與描述句"],
            "source_strategy": ["官方名錄、專業資料庫、學術與一般網站，依主題自動調整"],
        }
    return {
        "collection_subject": "與查詢直接相關、可追溯到來源文章的資料",
        "include_rules": ["保留與查詢直接相關且可由原文支持的內容"],
        "exclude_rules": ["排除只因關鍵字偶然重疊的內容"],
        "source_strategy": ["依查詢自動探索官方、學術、資料集與一般網站"],
    }


def fallback_plan(query: str, mode: str) -> dict[str, Any]:
    numeric_terms = (
        "數值", "轉速", "速度", "功率", "電壓", "電流", "容量", "價格", "尺寸", "重量",
        "溫度", "比例", "規格", "年份", "頻率", "rpm", "current", "speed", "voltage", "torque",
        "data", "specification", "specifications", "specs", "kw", "v", "hz", "mm", "kg",
    )
    numeric = any(term.lower() in query.lower() for term in numeric_terms)
    fields: list[dict[str, str]] = []
    if numeric:
        motor_query = any(marker in query.lower() for marker in ("馬達", "電動機", "直流", "motor", "dc motor"))
        current_speed_query = any(marker in query.lower() for marker in ("電流", "current")) and any(
            marker in query.lower() for marker in ("轉速", "speed", "rpm")
        )
        if motor_query and current_speed_query:
            fields = [
                {"name": "電流 (A)", "description": "直流馬達運行時的電流值，單位為安培。", "unit": "A"},
                {"name": "轉速 (RPM)", "description": "直流馬達的旋轉速度，單位為轉每分鐘。", "unit": "RPM"},
                {"name": "電壓 (V)", "description": "施加於直流馬達的電壓值，單位為伏特。", "unit": "V"},
                {"name": "負載扭矩 (Nm)", "description": "馬達軸端承受的負載扭矩，單位為牛頓米。", "unit": "Nm"},
            ]
        elif is_sensor_numeric_query(query):
            fields = [
                {"name": "感測器型號", "description": "使用的氣味、氣體或電子鼻感測器型號。", "unit": ""},
                {"name": "氣體／氣味種類", "description": "被測氣體、揮發性物質或氣味樣本。", "unit": ""},
                {"name": "濃度", "description": "暴露於感測器的氣體或氣味濃度。", "unit": ""},
                {"name": "濃度單位", "description": "濃度使用的單位，例如 ppm、ppb 或百分比。", "unit": ""},
                {"name": "感測器輸出值", "description": "感測器量測到的電阻、電壓、電流或其他輸出值。", "unit": ""},
                {"name": "輸出單位", "description": "感測器輸出值的單位。", "unit": ""},
                {"name": "反應時間", "description": "感測器達到指定反應程度所需的時間。", "unit": ""},
                {"name": "溫度／濕度條件", "description": "量測時的環境溫度與相對濕度。", "unit": ""},
            ]
        else:
            fields = [
                {"name": "項目名稱", "description": "資料所屬的產品、物件或項目", "unit": ""},
                {"name": "數值", "description": "文章中找到的原始數值或數值範圍", "unit": ""},
                {"name": "單位", "description": "數值使用的單位", "unit": ""},
                {"name": "條件或類型", "description": "數值適用的條件、規格類型或測量情境", "unit": ""},
            ]
    intent_type = "numeric" if numeric else "list" if is_list_query(query) else "general"
    requested_count = _requested_count(query)
    profile = collection_profile(query)
    reason = (
        "這是清單型需求，會從文章中抽取名稱並整理成 Excel。"
        if intent_type == "list"
        else numeric_query_reason(query)
        if intent_type == "numeric"
        else "依關鍵字做的保守初步判斷；請在 Web 介面確認。"
    )
    return {
        "query": query,
        "mode": mode,
        "intent_type": intent_type,
        "data_type": "numeric_table" if intent_type == "numeric" else "list" if intent_type == "list" and mode != "image" else "images" if mode == "image" else "documents",
        "reason": reason,
        "collection_subject": profile["collection_subject"],
        "include_rules": profile["include_rules"],
        "exclude_rules": profile["exclude_rules"],
        "source_strategy": profile["source_strategy"],
        "list_target": requested_count if intent_type == "list" else None,
        "target_count": requested_count if intent_type == "list" else requested_count,
        "deduplicate_by": ["normalized_name"] if intent_type == "list" else ["content_hash"] if intent_type == "general" else ["source_url"],
        "save_full_text": mode in {"text", "mixed"},
        "need_images": mode in {"image", "mixed"},
        "text_queries": list_search_terms(query) if intent_type == "list" else numeric_search_terms(query, [query]) if intent_type == "numeric" else general_search_terms(query, [query]),
        "image_queries": image_search_terms(query),
        "field_proposal": fields,
    }


def image_search_terms(query: str, existing: list[str] | None = None) -> list[str]:
    """Keep model terms and add generic multilingual image-search variants."""
    base = query.strip()
    terms = list(existing or [])
    terms.extend(
        [
            base,
            f"{base} 圖片",
            f"{base} image",
            f"{base} photo",
            f"{base} pictures",
            f"{base} visual reference",
            f"{base} English name image",
            f"{base} common alias image",
        ]
    )
    return list(dict.fromkeys(str(term).strip() for term in terms if str(term).strip()))[:16]


def is_list_query(query: str) -> bool:
    terms = ("種類", "名稱", "清單", "列表", "列出", "有哪些", "名單", "list", "lists", "types", "names", "categories")
    return any(term in query for term in terms)


def _requested_count(query: str) -> int:
    """Read an explicit user target such as 100 筆、50 種 or 200 張圖片."""
    match = re.search(r"(?<!\d)(\d{1,5})\s*(?:筆|個|種|張|篇|項|筆資料|筆名稱|records?|items?|images?|圖片)", query, re.IGNORECASE)
    if not match:
        return LIST_TARGET_ITEMS if is_list_query(query) else DEFAULT_TARGET_ITEMS
    return max(1, min(int(match.group(1)), 10000))


def numeric_search_terms(query: str, existing: list[str] | None = None) -> list[str]:
    """Expand measurement queries into shorter Chinese and English discovery terms."""
    terms = list(existing or [])
    lowered = query.casefold()
    motor_query = any(marker in lowered for marker in ("馬達", "電動機", "直流", "motor", "dc motor"))
    if is_sensor_numeric_query(query):
        terms.extend(
            [
                "氣味感測器 濃度 反應 數據",
                "電子鼻 氣體感測器 資料集",
                "氣體感測器 輸出 濃度 關係",
                "氣味 感測器 量測 CSV",
                "氣體 感測器 反應時間 溫度 濕度",
                "電子鼻 氣味辨識 感測器陣列 數據",
                "electronic nose gas sensor dataset concentration response",
                "gas sensor array concentration response time series",
                "odor sensor output concentration dataset",
                "electronic nose sensor array CSV data",
                "volatile organic compounds sensor response dataset",
                "氣味感測器 研究論文 資料",
                "電子鼻 氣體感測器 學術論文",
                "site:arxiv.org electronic nose gas sensor dataset",
                "site:pmc.ncbi.nlm.nih.gov gas sensor array",
                "site:sciencedirect.com gas sensor array dataset",
            ]
        )
    if motor_query:
        terms.extend(
            [
                "直流馬達 電流 轉速 性能曲線",
                "直流馬達 電流 轉速 扭矩 數據",
                "直流電動機 額定電流 空載轉速 規格",
                "DC motor current speed torque performance curve",
                "DC motor datasheet rated current no load speed",
                "DC motor current RPM measurement dataset",
                "brushed DC motor current speed test data",
                "DC motor electrical characteristics CSV",
            ]
        )
    if any(marker in lowered for marker in ("電流", "電壓", "電阻", "功率", "current", "voltage", "resistance", "power", "ampere")) and not is_sensor_numeric_query(query):
        terms.extend(
            [
                "電流 量測 數據 資料集",
                "電流 感測器 時間序列 CSV",
                "電流 電壓 測量資料下載",
                "電氣設備 current measurement dataset",
                "current intensity time series dataset",
                "electrical current measurement CSV data",
                "current sensor data download",
                "voltage current power measurement dataset",
                "電流 電壓 研究論文 量測資料",
                "current voltage measurement research paper dataset",
                "site:arxiv.org current sensor dataset",
                "site:nature.com electrical current voltage dataset",
                "site:mdpi.com electrical measurement dataset",
            ]
        )
    terms.extend(
        [
            f"{query} 資料集",
            f"{query} 數據 CSV",
            f"{query} 量測資料",
            f"{query} dataset data",
            f"{query} measurement data",
            f"{query} specification datasheet",
        ]
    )
    return list(dict.fromkeys(str(term).strip() for term in terms if str(term).strip()))[:20]


def general_search_terms(query: str, existing: list[str] | None = None) -> list[str]:
    """Expand a general topic without changing the topic itself."""
    base = query.strip()
    terms = list(existing or [])
    terms.extend(
        [
            base,
            f"{base} 資料",
            f"{base} 研究",
            f"{base} 報告",
            f"{base} 資料庫",
            f"{base} 資料集",
            f"{base} dataset",
            f"{base} data CSV",
            f"{base} academic paper",
            f"{base} review report",
            f"{base} scientific article",
            f"site:arxiv.org {base}",
            f"site:pmc.ncbi.nlm.nih.gov {base}",
            f"site:sciencedirect.com {base}",
            f"{base} technical documentation",
            f"{base} specification",
        ]
    )
    return list(dict.fromkeys(str(term).strip() for term in terms if str(term).strip()))[:12]


def list_search_terms(query: str, existing: list[str] | None = None) -> list[str]:
    """Build broad but topic-preserving searches for a large name list."""
    base = query.strip()
    terms = list(existing or [])
    if "植物" in base:
        terms.extend([
            "植物種類名錄",
            "臺灣維管束植物名錄",
            "臺灣植物資訊整合平台",
            "植物物種資料庫",
            "台灣原生植物資料庫",
            "台灣野生植物資料庫",
            "樹木種類名錄",
            "花卉種類名錄",
            "觀葉植物種類名錄",
            "藥用植物名錄",
            "水生植物名錄",
            "蕨類植物名錄",
            "植物物種名錄 資料庫",
            "植物名稱 資料集 CSV",
            "plant species list database",
            "plant species dataset CSV",
        ])
    elif any(marker in base for marker in ("病症", "疾病", "病名", "症狀", "病種", "病理")):
        terms.extend([
            "疾病種類名錄",
            "常見疾病列表",
            "病症名稱清單",
            "疾病分類",
            "人體疾病資料庫",
            "傳染病列表",
            "慢性病列表",
            "呼吸道疾病列表",
            "消化系統疾病列表",
            "皮膚疾病列表",
            "神經系統疾病列表",
            "心血管疾病列表",
            "疾病名稱 資料庫 清單",
            "疾病名稱 資料集 CSV",
            "disease names database list",
            "disease classification dataset",
        ])
    else:
        terms.extend([
            base,
            f"{base} 名錄",
            f"常見{base}",
            f"{base} 清單",
            f"{base} 分類名單",
            f"{base} 品種名稱",
            f"{base} 名稱資料庫",
            f"{base} 名稱資料集",
            f"{base} 清單 CSV",
            f"{base} database list",
            f"{base} names dataset",
            f"{base} categories list",
        ])
    return list(dict.fromkeys(str(term).strip() for term in terms if str(term).strip()))[:24]
