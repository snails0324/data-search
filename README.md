# Data Search

本機 Web Agent，用來在使用者確認後蒐集公開網路上的文字與圖片資料，保留原始內容、來源和 metadata，再建立本機可查詢的資料集。

## 目前功能

- 使用者選擇文字、圖片或圖文混合
- 聊天室式的一問一答流程；只有需要挑選來源時才跳出勾選視窗
- Ollama 需求判斷與數值欄位建議
- 文字／圖片搜尋詞可編輯
- 文字與圖片來源分開列出，按網域複選
- 確認前不啟動爬蟲
- 一般任務每次最多 500 篇文字與 500 張圖片；名稱／清單任務預設以 500 個不重複名稱為目標，最多使用 500 篇文字頁面作為來源
- 需求會先轉成通用任務規格：資料類型、清洗後目標數量、欄位建議、去重鍵、是否保存全文與是否需要圖片
- 支援文章、名稱清單、數值表格、圖片與圖文混合；爬蟲依資料類型選擇清單抽取、數值抽取或圖片流程
- 會辨識常見分頁、下一頁、page／offset／cursor 連結；以清洗、驗證、去重後的有效資料數量判斷是否達標，而不是以目前畫面筆數或爬了幾頁判斷
- 超過來源或候選上限時會回報短缺數量，不會把搜尋頁數誤當成有效資料數量
- 查詢沒有明確數量時以清洗後 500 筆為預設；只有使用者寫出「50 種／100 筆／20 張圖片」等明確數量時才改用該目標
- 預設只抓使用者選取網域中的搜尋結果；清單任務會預選文字來源並探索相關內部頁面，以接近 500 個名稱，可用 `LIST_CRAWL_DEPTH` 控制深度
- 保存原始 HTML、完整正文、原始圖片和來源 metadata
- SQLite 保存索引
- 清洗文字、移除重複內容、排除過短與不符合主題的頁面，並輸出清洗報告
- 失敗請求自動重試
- 所有任務都產生 Excel；數值型需求另外用確認後的欄位產生數值資料工作表
- 收集完成後在聊天室回報 raw、processed、圖片和 Excel 的完整儲存路徑
- 後續問題優先查詢本機資料

## 已準備的本地模型

- `qwen3.5:9b`：需求規劃、名稱清單抽取、欄位推測、文字數值抽取
- `nomic-embed-text:latest`：預留給後續本機語意搜尋

## 啟動

PowerShell：

```powershell
Set-Location 'C:\Users\user\Desktop\Data Search'
Copy-Item .env.example .env
.\run_web.ps1
```

啟動後開啟 <http://127.0.0.1:8000>。若指定其他埠，可執行 `.\run_web.ps1 -Port 8010`。

## 搜尋 API

沒有設定 API 時，第一版使用公開 HTML 搜尋 adapter。若要接 API，在 `.env` 設定 `SEARCH_API_URL` 和 `SEARCH_API_KEY`；API 預期回傳：

```json
{"results": [{"page_url": "https://example.com", "image_url": "https://example.com/a.jpg", "title": "...", "snippet": "..."}]}
```

來源探索也會並行嘗試 Google Web Search 與 Google Images。Google 可能對自動化公開 HTML 請求要求 CAPTCHA；系統不會繞過 CAPTCHA，而會保留其他搜尋來源繼續工作。`GOOGLE_SEARCH_API_KEY` 與 `GOOGLE_SEARCH_ENGINE_ID` 僅保留給已經擁有 Google Custom Search JSON API 的帳戶使用；Google 官方目前不接受新客戶申請，且公告將於 2027 年 1 月 1 日停止此 API。新使用者不需要為本專案申請或付費。

## 注意事項

只使用公開、免登入且允許自動存取的來源。不要繞過驗證、CAPTCHA、付費牆或網站存取控制；授權不清楚的來源要由使用者自行確認。
