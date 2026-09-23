# Data Search schema

The application keeps raw and processed layers separate.

## Task plan

```json
{
  "mode": "text | image | mixed",
  "query": "user query",
  "intent_type": "general | list | numeric",
  "data_type": "documents | numeric_table | list | images | mixed_records",
  "target_count": 500,
  "list_target": 500,
  "deduplicate_by": ["content_hash"],
  "save_full_text": true,
  "need_images": false,
  "text_queries": ["..."],
  "image_queries": ["..."],
  "field_proposal": [
    {"name": "額定轉速", "description": "...", "unit": "rpm"}
  ]
}
```

`target_count` 永遠指清洗、驗證、去重後的有效資料數量。不同任務使用不同的有效鍵：名稱清單通常是標準化名稱，文章通常是內容雜湊，圖片通常是圖片網址，數值表格則保留來源、條件與原文片段後再判斷是否重複。

## Text record

The SQLite `documents` table stores `source_url`, `title`, full extracted `content`, `content_path`, `html_path`, a content hash, and crawl metadata. The corresponding raw files are under `data/raw/html/` and `data/raw/text/`.

## Image record

The SQLite `images` table stores the direct image URL, source page URL, local `image_path`, title, alt/description text, dimensions, MIME type, and crawl time. The original image is under `data/raw/images/`.

## Numeric extraction

Numeric records preserve all values returned from an article. The Excel export adds source URL, article title, and document ID. The extractor must not silently choose between conflicting source values.

## Excel export

Every completed task produces a workbook under `export/` (a zero-record task still contains `清洗報告`):

- `文字資料`: cleaned text, title, source URL, complete text-file path, raw HTML path, character count, and content hash.
- `名稱清單`: deduplicated requested names/items with source URL, article title, and document ID; used for list queries such as `植物種類`.
- `圖片資料`: page URL, source URL, alt text, local path, dimensions, and MIME type.
- `數值資料`: created for numeric queries when values are extracted; numeric fields use Excel numeric types and retain source metadata.
- `清洗報告`: collection counts, filtered-record counts, retry/robots status, and output paths.
