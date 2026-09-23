# Collection operations

## Source review

- Text and image candidates are separate.
- The user selects domains, not individual text pages or image files.
- Candidates with unclear licensing are displayed as `review` and require the user's confirmation.
- The crawler only handles public HTTP(S) content and respects `robots.txt` when it can be read.
- Do not bypass authentication, CAPTCHA, access controls, or rate limits.

## Limits and retries

- General tasks default to a maximum of 500 text documents and 500 images per task. List tasks default to a target of 500 unique names, using up to 500 text documents and the configured list crawl depth; report a shortfall when the selected sources are exhausted.
- Requests retry up to `MAX_RETRIES` with a short backoff.
- By default, only the user-confirmed search-result URLs are fetched for general tasks. List tasks use `LIST_CRAWL_DEPTH` to follow same-domain internal links that may contain more names; other tasks use `MAX_CRAWL_DEPTH`. Relevance, length, and deduplication checks still apply at every level.
- If the result is below a limit, stop and report the shortfall instead of silently widening the scope.
- A crawl is driven by the requested data type, not by a fixed website or CSS selector. The generic HTML adapter checks structured data, tables, repeated list/card elements, ordinary links, and common pagination keys such as `page`, `offset`, `start`, and `cursor`.
- Count only records that pass extraction, normalization, validation, and deduplication. A page count, visible-card count, or downloaded-asset count is never treated as the final dataset count.
- Keep a candidate budget and a per-domain page budget so broader pagination can be followed without allowing an unbounded crawl.

## Cleaning

The raw HTML, raw text, and original image remain unchanged. Processed output normalizes whitespace, removes repeated lines and common navigation/login boilerplate, and excludes clearly off-topic, too-short, or duplicate records. The task writes `manifest.jsonl` and `cleaning_report.json` under `data/processed/<task_id>/`.

Every completed task writes an Excel workbook under the task's `export` directory, including a cleaning report when no records pass the filters. Text tasks include cleaned text and the cleaning report; list tasks additionally extract and deduplicate the requested names/items with source provenance; image tasks include image metadata and the cleaning report; numeric tasks additionally include typed extracted values with source document and URL columns.
