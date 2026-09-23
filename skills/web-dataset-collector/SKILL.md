---
name: web-dataset-collector
description: Discover, review, crawl, clean, and locally store user-approved text and image sources for a one-off multimodal dataset task. Use when a local Web Agent must turn a user query into a reviewed collection plan before downloading public web content.
---

# Web Dataset Collector

Use this skill as the collection layer for the local Data Search Agent. The Agent owns the conversation and user confirmations; this skill owns deterministic search, policy checks, crawling, storage, cleaning, and export.

## Required workflow

1. Ask the user to choose `text`, `image`, or `mixed`, then collect the query and limits.
2. Ask Ollama to classify the request as general, list/name-oriented, or numeric/specification-oriented. For numeric requests, show a proposed schema and wait for confirmation or edits.
3. Generate separate text and image search queries. Show them before discovery and allow edits.
4. Discover candidate domains through all configured search adapters. Keep text and image candidates separate.
5. Never crawl before the user selects domains and explicitly confirms the plan. Treat unclear licensing as a review flag; do not bypass login, CAPTCHA, robots rules, or access controls.
6. Crawl only the selected search-result URLs by default. Follow internal links only when they match the query and an explicit crawl depth is configured. Apply limits, retries, timeouts, robots checks, and provenance storage.
   Use the generic HTML collection strategy: recognize structured data, tables, repeated list/card nodes, normal internal links, and common pagination/cursor links before falling back to model-assisted extraction. Do not encode a single website's CSS selectors into the main workflow.
7. Clean extracted text by normalizing whitespace, removing repeated boilerplate, deduplicating content, and excluding short or out-of-scope pages. Preserve raw files and produce a cleaning report.
8. For list tasks, treat 500 as the target number of unique requested names, not as a promise to collect 500 articles. Crawl selected text domains and relevant internal pages until the target is reached or the candidate queue is exhausted; report any shortfall. For other tasks, the default cap remains 500 text documents and 500 images.
   The target is interpreted per task plan and may be changed by an explicit user count. A task is complete only when its post-cleaning target is reached, not when a page count or visible browser-card count is reached.
9. Export an Excel workbook for every completed task, including a cleaning report even when zero records pass. Include cleaned text and/or image metadata as applicable. For list tasks, extract and deduplicate the requested names/items into a `名稱清單` sheet with source provenance and stop at the configured target. For numeric tasks, add a `數值資料` sheet with typed values, original wording, units, conditions, and source URL. Preserve conflicting values rather than selecting one silently.

Read [references/schema.md](references/schema.md) for records and output contracts. Read [references/operations.md](references/operations.md) when implementing or reviewing crawl behavior.

## Local runtime

The reference implementation uses the local Ollama HTTP API, with `qwen3.5:9b` for planning and extraction and `nomic-embed-text` reserved for later local retrieval. The model must return schema-constrained JSON for plans and extractions. The crawler itself remains ordinary Python code.

## Scope boundary

This skill is for a single user-triggered collection run. It does not schedule recurring crawls, infer image content, or decide that an unclear source is licensed. Keep the raw and processed layers separate so later queries can use the local database without re-crawling.
