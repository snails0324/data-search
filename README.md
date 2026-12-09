# Data Search

**English** | [中文](#中文)

A local-first web agent that collects public text and image data from the web **after the user confirms the sources**. It keeps the raw content, sources, and metadata, then builds a dataset that can be queried locally.

## Features

- Choose text, images, or both.
- Chat-style question-and-answer flow; a source picker appears only when sources need to be selected.
- Local LLM (Ollama) interprets the request and suggests numeric fields.
- Editable search terms for text and images.
- Text and image sources are listed separately and can be multi-selected by domain.
- The crawler does not start until the user confirms.
- Requests are turned into a task spec first: data type, target count after cleaning, suggested fields, deduplication key, whether to keep full text, and whether images are needed.
- Supports articles, name lists, numeric tables, images, and mixed text + images; the crawler picks list extraction, numeric extraction, or the image pipeline by data type.
- Detects common pagination (next page, page / offset / cursor links). Progress is measured by **valid records after cleaning, validation, and deduplication**, not by pages crawled.
- Default target is 500 cleaned records (500 texts and 500 images per task); an explicit number in the request ("50 kinds", "20 images") overrides it. Shortfalls are reported instead of padded.
- Only crawls search results from the domains the user selected; list tasks can explore related internal pages (depth set by `LIST_CRAWL_DEPTH`).
- Saves raw HTML, full text, original images, and source metadata; indexes everything in SQLite.
- Cleans text, removes duplicates, drops short or off-topic pages, and writes a cleaning report.
- Retries failed requests automatically.
- Every task exports an Excel file; numeric requests also get a sheet built from the confirmed fields.
- Follow-up questions are answered from the local data first.

## Local models

- `qwen3.5:9b`: request planning, list extraction, field suggestion, numeric extraction
- `nomic-embed-text:latest`: reserved for future local semantic search

## Tech stack

FastAPI · Uvicorn · httpx · BeautifulSoup · trafilatura · Pillow · openpyxl · SQLite · Ollama

## Run locally (Windows PowerShell)

```powershell
Copy-Item .env.example .env
.\run_web.ps1                 # or: .\run_web.ps1 -Port 8010
```

Then open <http://127.0.0.1:8000>.

## Search API

Without an API, the first version uses a public HTML search adapter. To use an API, set `SEARCH_API_URL` and `SEARCH_API_KEY` in `.env`. The API is expected to return:

```json
{"results": [{"page_url": "https://example.com", "image_url": "https://example.com/a.jpg", "title": "...", "snippet": "..."}]}
```

Source discovery also tries Google Web Search and Google Images in parallel. Google may ask automated HTML requests for a CAPTCHA; the system **does not bypass CAPTCHAs** and keeps working with the other sources. `GOOGLE_SEARCH_API_KEY` and `GOOGLE_SEARCH_ENGINE_ID` are only for accounts that already have the Google Custom Search JSON API, which Google no longer offers to new customers and plans to shut down on 2027-01-01. New users do not need it.

## Responsible use

Use only public sources that require no login and allow automated access. Do not bypass authentication, CAPTCHAs, paywalls, or access controls. When a source's license is unclear, the user must confirm it.

---

## 中文

[English](#data-search) | **中文**

在本機執行的 Web Agent：**使用者確認來源後**才蒐集公開網路上的文字與圖片資料，保留原始內容、來源和 metadata，再建立可在本機查詢的資料集。

## 功能

- 選擇文字、圖片或圖文混合。
- 聊天室式的一問一答流程；只有需要挑選來源時才跳出勾選視窗。
- 用本機 LLM（Ollama）判斷需求並建議數值欄位。
- 文字與圖片的搜尋詞都可以編輯。
- 文字與圖片來源分開列出，可依網域複選。
- 使用者確認前不啟動爬蟲。
- 需求先轉成任務規格：資料類型、清洗後目標數量、建議欄位、去重鍵、是否保存全文、是否需要圖片。
- 支援文章、名稱清單、數值表格、圖片與圖文混合；爬蟲依資料類型選擇清單抽取、數值抽取或圖片流程。
- 辨識常見分頁（下一頁、page／offset／cursor 連結）。以**清洗、驗證、去重後的有效筆數**判斷是否達標，而不是爬了幾頁。
- 預設目標是清洗後 500 筆（每個任務最多 500 篇文字、500 張圖片）；需求中寫明數量（例如「50 種」「20 張圖片」）時改用該數量。不足時回報短缺，不會用無效資料湊數。
- 只抓使用者選取網域中的搜尋結果；清單任務可探索相關內部頁面（深度由 `LIST_CRAWL_DEPTH` 控制）。
- 保存原始 HTML、完整正文、原始圖片與來源 metadata，並用 SQLite 建立索引。
- 清洗文字、移除重複、排除過短或離題的頁面，並輸出清洗報告。
- 失敗的請求自動重試。
- 每個任務都輸出 Excel；數值型需求另外依確認後的欄位產生數值工作表。
- 後續問題優先查詢本機資料。

## 本機模型

- `qwen3.5:9b`：需求規劃、名稱清單抽取、欄位建議、數值抽取
- `nomic-embed-text:latest`：預留給之後的本機語意搜尋

## 技術

FastAPI · Uvicorn · httpx · BeautifulSoup · trafilatura · Pillow · openpyxl · SQLite · Ollama

## 本機執行（Windows PowerShell）

```powershell
Copy-Item .env.example .env
.\run_web.ps1                 # 或指定埠：.\run_web.ps1 -Port 8010
```

啟動後開啟 <http://127.0.0.1:8000>。

## 搜尋 API

沒有設定 API 時，第一版使用公開 HTML 搜尋 adapter。要接 API 時，在 `.env` 設定 `SEARCH_API_URL` 和 `SEARCH_API_KEY`；API 應回傳：

```json
{"results": [{"page_url": "https://example.com", "image_url": "https://example.com/a.jpg", "title": "...", "snippet": "..."}]}
```

來源探索也會同時嘗試 Google Web Search 與 Google Images。Google 可能要求自動化 HTML 請求通過 CAPTCHA；系統**不會繞過 CAPTCHA**，會改用其他搜尋來源繼續工作。`GOOGLE_SEARCH_API_KEY` 與 `GOOGLE_SEARCH_ENGINE_ID` 只給已經有 Google Custom Search JSON API 的帳戶使用；Google 已停止接受新申請，並預計在 2027 年 1 月 1 日停止此 API，新使用者不需要申請。

## 使用規範

只使用公開、免登入且允許自動存取的來源。不要繞過驗證、CAPTCHA、付費牆或網站存取控制；來源授權不清楚時，由使用者自行確認。
