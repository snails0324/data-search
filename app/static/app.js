const state = { taskId: null, plan: null, pollTimer: null, planMessage: null, progressMessage: null };
const $ = (id) => document.getElementById(id);

function show(id) { $(id).classList.remove('hidden'); }
function hide(id) { $(id).classList.add('hidden'); }
function selectedMode() { return document.querySelector('input[name="mode"]:checked').value; }
function lines(id) { return $(id).value.split('\n').map((value) => value.trim()).filter(Boolean); }
function optionalLines(id) { return $(id) ? lines(id) : []; }
function escapeHtml(value) { return String(value).replace(/[&<>'"]/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char])); }

async function api(path, options = {}) {
  const response = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...options });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.detail || '請求失敗');
  return payload;
}

function scrollChat() {
  const log = $('chat-log');
  log.scrollTo({ top: log.scrollHeight, behavior: 'smooth' });
}

function addMessage(role, text, extraClass = '') {
  const message = document.createElement('article');
  message.className = `message ${role === 'user' ? 'user-message' : 'agent-message'} ${extraClass}`.trim();
  message.innerHTML = `<div class="message-label">${role === 'user' ? '你' : 'Data Search Agent'}</div><p></p>`;
  message.querySelector('p').textContent = text;
  $('chat-log').appendChild(message);
  scrollChat();
  return message;
}

function renderFields(fields, plan = {}) {
  const wrap = $('fields-wrap');
  if (plan.intent_type === 'list') {
    wrap.innerHTML = `<p class="muted">這次目標是清洗後 ${plan.list_target || plan.target_count || 500} 個不重複名稱；文章會保存作為來源，主要結果只輸出名稱到 Excel。</p>`;
    return;
  }
  if (!fields.length) {
    wrap.innerHTML = '<p class="muted">這是一般主題，Agent 不預設數值欄位。</p>';
    return;
  }
  wrap.innerHTML = '<label>推測欄位（可修改後再搜尋）</label>' + fields.map((field, index) => `
    <div class="field-row" data-field-index="${index}">
      <input class="field-name" value="${escapeHtml(field.name || '')}" aria-label="欄位名稱" />
      <input class="field-description" value="${escapeHtml(field.description || '')}" aria-label="欄位說明" />
      <input class="field-unit" value="${escapeHtml(field.unit || '')}" aria-label="單位" placeholder="單位" />
    </div>`).join('');
}

function renderPlanMessage(plan) {
  if (state.planMessage) state.planMessage.remove();
  const message = document.createElement('article');
  message.className = 'message agent-message plan-message';
  const textQueryBox = plan.mode === 'image' ? '' : '<div><label for="text-queries">文字搜尋詞</label><textarea id="text-queries" rows="4"></textarea></div>';
  const imageQueryBox = plan.mode === 'text' ? '' : '<div><label for="image-queries">圖片搜尋詞</label><textarea id="image-queries" rows="4"></textarea></div>';
  message.innerHTML = `
    <div class="message-label">Data Search Agent · 需求分析</div>
    <p id="plan-reason"></p>
    <p id="plan-adaptation" class="muted"></p>
    <div id="fields-wrap"></div>
    <div class="query-grid">${textQueryBox}${imageQueryBox}</div>
    <button id="discover-btn" class="primary" type="button">確認搜尋詞並找來源</button>`;
  $('chat-log').appendChild(message);
  state.planMessage = message;
  const intentLabel = plan.intent_type === 'numeric' ? '數值／規格型需求' : plan.intent_type === 'list' ? '名稱／清單型需求' : '一般文件需求';
  const dataTypeLabel = { documents: '文章', numeric_table: '數值表格', list: '名稱清單', images: '圖片', mixed_records: '混合資料' }[plan.data_type] || plan.data_type || '自動判斷';
  $('plan-reason').textContent = `${intentLabel} · 資料類型：${dataTypeLabel} · 清洗後目標：${plan.target_count || plan.list_target || 500} 筆：${plan.reason}`;
  const rag = plan.rag || {};
  const ragText = rag.used
    ? `已參考本機 ${rag.matches || 0} 筆相似任務調整來源與清洗規則。`
    : '目前沒有相似歷史任務，會依本次查詢建立清洗規則。';
  $('plan-adaptation').textContent = `蒐集主體：${plan.collection_subject || '依查詢自動判斷'}。${ragText}`;
  renderFields(plan.field_proposal || [], plan);
  if ($('text-queries')) $('text-queries').value = (plan.text_queries || []).join('\n');
  if ($('image-queries')) $('image-queries').value = (plan.image_queries || []).join('\n');
  $('discover-btn').addEventListener('click', discover);
  scrollChat();
}

function editedPlan() {
  const fields = [...document.querySelectorAll('.field-row')].map((row) => ({
    name: row.querySelector('.field-name').value.trim(),
    description: row.querySelector('.field-description').value.trim(),
    unit: row.querySelector('.field-unit').value.trim(),
  })).filter((field) => field.name);
  return { ...state.plan, text_queries: optionalLines('text-queries'), image_queries: optionalLines('image-queries'), field_proposal: fields };
}

async function health() {
  try {
    const result = await api('/api/health');
    $('health').textContent = `Ollama：${result.model}`;
  } catch (error) {
    $('health').textContent = 'Ollama 未連線';
    $('health').classList.add('error');
  }
}

async function analyze() {
  const query = $('query').value.trim();
  if (!query) {
    addMessage('agent', '請先輸入想蒐集的主題。');
    return;
  }
  if (state.pollTimer) clearTimeout(state.pollTimer);
  hide('source-overlay');
  hide('data-card');
  addMessage('user', `${query}\n資料模式：${selectedMode() === 'text' ? '文字' : selectedMode() === 'image' ? '圖片' : '圖文混合'}`);
  $('analyze-btn').disabled = true;
  addProgressMessage('模型分析進度');
  $('progress-text').textContent = 'Ollama 正在分析需求、判斷資料類型與推測欄位…';
  try {
    const result = await api('/api/plan', { method: 'POST', body: JSON.stringify({ mode: selectedMode(), query }) });
    state.taskId = result.task_id;
    state.plan = result.plan;
    renderPlanMessage(result.plan);
    $('progress-bar').style.width = '100%';
    $('progress-text').textContent = '需求分析完成，請確認搜尋詞後開始找來源。';
  } catch (error) {
    addMessage('agent', `需求分析失敗：${error.message}`, 'error');
  } finally {
    $('analyze-btn').disabled = false;
  }
}

function sourceItem(mediaType, item) {
  const examples = (item.titles || []).filter(Boolean).join('；');
  // Source discovery is already filtered by topic. Start with every returned
  // source selected so the default path can gather enough material; users can
  // still uncheck individual domains before confirming the crawl.
  const preselected = ' checked';
  return `<div class="source-item"><label><input type="checkbox" data-source-type="${mediaType}" value="${escapeHtml(item.domain)}"${preselected} /> <span><strong>${escapeHtml(item.domain)}</strong><small>${item.result_count} 個搜尋結果 · ${escapeHtml(examples || '無標題預覽')} · 授權狀態：待確認</small></span></label></div>`;
}

function renderSources(sources) {
  const hasTextSources = Boolean(sources.text?.length);
  const hasImageSources = Boolean(sources.image?.length);
  $('text-sources').innerHTML = hasTextSources ? sources.text.map((item) => sourceItem('text', item)).join('') : '<p class="muted">沒有文字來源。</p>';
  $('image-sources').innerHTML = hasImageSources ? sources.image.map((item) => sourceItem('image', item)).join('') : '<p class="muted">沒有圖片來源。</p>';
  $('source-guidance').textContent = !hasTextSources && !hasImageSources
    ? '這次沒有取得可驗證的來源。系統已嘗試一般網站、社群網站與 Google Images；若 Google 要求 CAPTCHA，系統不會繞過。可改用文字／圖文模式或補充英文搜尋詞；Google API 設定僅適用於既有 API 帳戶。'
    : state.plan?.intent_type === 'list'
    ? `名稱清單目標：${state.plan.list_target || 500} 個不重複名稱。符合主題的來源已全部預選，仍可取消不想使用的網域。`
    : '符合主題的來源已全部預選。你可以取消個別網域；系統只會抓取勾選的公開來源，不繞過登入、驗證、付費牆或 robots 規則。';
  $('source-status').textContent = '';
}

async function discover() {
  if (!state.taskId) return;
  state.plan = editedPlan();
  $('discover-btn').disabled = true;
  addProgressMessage('來源搜尋進度');
  $('progress-text').textContent = '正在啟動一般網站、Google、公開資料目錄、論文與社群來源搜尋…';
  poll();
  try {
    const result = await api('/api/discover', { method: 'POST', body: JSON.stringify({ task_id: state.taskId, plan: state.plan }) });
    if (state.pollTimer) clearTimeout(state.pollTimer);
    renderSources(result.sources);
    const textSources = result.sources.text?.length || 0;
    const imageSources = result.sources.image?.length || 0;
    $('progress-bar').style.width = '100%';
    $('progress-text').textContent = `來源搜尋完成 · 文字 ${textSources} 個網域 · 圖片 ${imageSources} 個網域；請確認要使用的來源。`;
    $('policy-confirm').checked = false;
    show('source-overlay');
  } catch (error) {
    if (state.pollTimer) clearTimeout(state.pollTimer);
    addMessage('agent', `來源搜尋失敗：${error.message}`, 'error');
    $('progress-text').textContent = `來源搜尋失敗：${error.message}`;
  } finally {
    $('discover-btn').disabled = false;
  }
}

function checked(type) { return [...document.querySelectorAll(`input[data-source-type="${type}"]:checked`)].map((input) => input.value); }

async function collect() {
  $('source-status').textContent = '';
  if (!$('policy-confirm').checked) {
    $('source-status').textContent = '請先確認來源規則。';
    return;
  }
  const textDomains = checked('text');
  const imageDomains = checked('image');
  if (state.plan.mode !== 'image' && !textDomains.length) {
    $('source-status').textContent = '請至少選擇一個文字來源網域。';
    return;
  }
  if (state.plan.mode !== 'text' && !imageDomains.length) {
    $('source-status').textContent = '請至少選擇一個圖片來源網域。';
    return;
  }
  state.plan = editedPlan();
  $('collect-btn').disabled = true;
  try {
    await api('/api/collect', { method: 'POST', body: JSON.stringify({ task_id: state.taskId, plan: state.plan, text_domains: textDomains, image_domains: imageDomains, confirm: true }) });
    hide('source-overlay');
    addMessage('agent', '來源已確認，開始收集。完成後我會回報 raw、processed 和 Excel 的檔案位置。');
    addProgressMessage();
    poll();
  } catch (error) {
    $('source-status').textContent = error.message;
  } finally {
    $('collect-btn').disabled = false;
  }
}

function addProgressMessage(title = '收集進度') {
  if (state.progressMessage) state.progressMessage.remove();
  const message = document.createElement('article');
  message.className = 'message agent-message';
  message.innerHTML = `<div class="message-label">Data Search Agent · ${escapeHtml(title)}</div><p id="progress-text">等待開始…</p><div class="progress-track"><div id="progress-bar" class="progress-fill"></div></div>`;
  $('chat-log').appendChild(message);
  state.progressMessage = message;
  scrollChat();
}

async function poll() {
  if (state.pollTimer) clearTimeout(state.pollTimer);
  try {
    const task = await api(`/api/tasks/${state.taskId}`);
    const progress = task.progress || {};
    const stage = progress.stage || task.status || 'working';
    const discoveryStage = task.status === 'discovering' || stage === 'source_search' || stage === 'public_catalog_search' || stage === 'image_search';
    if (discoveryStage) {
      const completed = progress.completed_queries || 0;
      const total = progress.total_queries || 0;
      const candidateCount = progress.candidate_count || 0;
      const domainCount = progress.domain_count || 0;
      const stageLabels = {
        source_search: '搜尋引擎來源',
        public_catalog_search: '公開資料目錄／研究索引',
        image_search: '圖片來源',
      };
      const stageLabel = stageLabels[stage] || '來源搜尋';
      $('progress-bar').style.width = total ? `${Math.min(100, Math.round((completed / total) * 100))}%` : '8%';
      $('progress-text').textContent = `${stageLabel} · 查詢 ${completed}/${total || '—'} · 候選 ${candidateCount} 筆 · ${domainCount} 個網域`;
      if (task.status === 'awaiting_source_confirmation' || task.status === 'source_search_failed') return;
      state.pollTimer = setTimeout(poll, 1200);
      return;
    }
    const textCount = progress.text_count || 0;
    const imageCount = progress.image_count || 0;
    const numericCount = progress.numeric_count || 0;
    const mode = state.plan.mode;
    const listMode = state.plan.intent_type === 'list';
    const numericMode = state.plan.intent_type === 'numeric';
    const listTarget = progress.list_target || state.plan.list_target || 500;
    const listCount = progress.list_count || 0;
    const target = listMode ? listTarget : numericMode ? (progress.numeric_target || state.plan.target_count || 500) : mode === 'image' ? (progress.image_target || state.plan.target_count || 500) : (state.plan.target_count || 500);
    const numerator = listMode ? listCount : numericMode ? numericCount : mode === 'text' ? textCount : mode === 'image' ? imageCount : Math.max(textCount, imageCount);
    const denominator = target;
    $('progress-bar').style.width = `${Math.min(100, Math.round((numerator / denominator) * 100))}%`;
    const stageLabels = {
      queued: '排隊中',
      starting: '準備收集',
      starting_text: '準備文字來源',
      fetching: '下載文章',
      text_saved: '已保存文章',
      llm_extract: 'Ollama 清洗／抽取',
      starting_image: '準備圖片來源',
      fetching_image: '下載圖片',
      image_saved: '已保存圖片',
      cleaning: '建立清洗結果與 Excel',
      extract: 'Ollama 整理數值',
      list_extract: 'Ollama 整理名稱清單',
      completed: '完成',
    };
    const stageLabel = stageLabels[stage] || stage;
    const current = progress.current_document || progress.current_url || '';
    const currentText = current ? ` · 目前：${String(current).slice(0, 100)}` : '';
    const updated = progress.last_updated ? ` · 更新 ${String(progress.last_updated).replace('T', ' ').slice(0, 19)}` : '';
    $('progress-text').textContent = listMode
      ? `${stageLabel} · 名稱 ${listCount}/${listTarget} · 已保存文字 ${textCount}${currentText}${updated}`
      : numericMode
        ? `${stageLabel} · 有效數值 ${numericCount}/${target} · 已保存文字 ${textCount}${currentText}${updated}`
        : `${stageLabel} · 文字 ${textCount}/${mode === 'text' ? target : '—'} · 圖片 ${imageCount}/${mode === 'image' || mode === 'mixed' ? target : '—'}${currentText}${updated}`;
    if (task.status === 'completed' || task.status === 'failed' || task.status === 'interrupted') {
      await done(task);
      return;
    }
    state.pollTimer = setTimeout(poll, 1800);
  } catch (error) {
    $('progress-text').textContent = error.message;
    state.pollTimer = setTimeout(poll, 3000);
  }
}

function pathLine(label, value) {
  if (!value) return '';
  return `<div><strong>${escapeHtml(label)}：</strong><code>${escapeHtml(value)}</code></div>`;
}

async function done(task) {
  if (task.status === 'failed' || task.status === 'interrupted') {
    const prefix = task.status === 'interrupted' ? '已中斷' : '失敗';
    $('progress-text').innerHTML = `<span class="error">${prefix}：${escapeHtml(task.error || '未知錯誤')}</span>`;
    addMessage('agent', `這次收集${prefix}：${task.error || '未知錯誤'}`, 'error');
    return;
  }
  const summary = task.summary || {};
  const paths = summary.storage_paths || {};
    const numericMode = state.plan.intent_type === 'numeric';
    const listMode = state.plan.intent_type === 'list';
    const dataType = state.plan.data_type || (numericMode ? 'numeric_table' : listMode ? 'list' : 'documents');
  const listTarget = summary.list_target || 500;
    const listResult = listMode && summary.list_count !== undefined ? `，項目 ${summary.list_count || 0}/${listTarget} 筆` : '';
  const listItems = Array.isArray(summary.list_items) ? summary.list_items : [];
  const listPreview = listItems.slice(0, 100);
  const listSuffix = listItems.length > listPreview.length ? '、…（其餘請見 Excel）' : '';
    $('progress-text').textContent = `完成：文字 ${summary.text_count || 0} 篇，圖片 ${summary.image_count || 0} 張，數值 ${summary.numeric_count || 0} 筆${listResult}。`;
  const excelPath = paths.excel || task.export_path;
  const resultMessage = document.createElement('article');
  resultMessage.className = 'message agent-message';
  const filteredTotal = (summary.filtered_out_of_scope || 0)
    + (summary.filtered_short || 0)
    + (summary.filtered_duplicates || 0);
  resultMessage.innerHTML = `
    <div class="message-label">Data Search Agent · 收集完成</div>
    <p>資料已保存完成。主要結果是 ${dataType === 'numeric_table' ? '數值資料' : dataType === 'list' ? '名稱清單' : dataType === 'images' ? '圖片資料' : '文章資料'}，檔案位置如下：</p>
    ${numericMode ? `<p><strong>數值資料筆數：</strong>${summary.numeric_count || 0}</p>` : ''}
    ${listMode && listItems.length ? `<p><strong>項目名稱：</strong>${listPreview.map((item) => escapeHtml(item)).join('、')}${listSuffix}</p>` : ''}
    <p class="muted">清洗後保留 ${summary.cleaned_documents || 0} 篇文字；排除離題 ${summary.filtered_out_of_scope || 0}、過短 ${summary.filtered_short || 0}、重複 ${summary.filtered_duplicates || 0}（共 ${filteredTotal} 筆）。</p>
    ${summary.target_reached === false ? `<p class="muted">目前候選來源或限制已耗盡，尚差 ${summary.shortfall || summary.list_shortfall || summary.numeric_shortfall || summary.image_shortfall || 0} 筆；可以再選擇其他來源後繼續收集。</p>` : ''}
    <div class="path-list">
      ${pathLine('原始 HTML', paths.raw_html)}
      ${pathLine('完整文字', paths.raw_text)}
      ${pathLine('原始圖片', paths.raw_images)}
      ${pathLine('處理後資料', paths.processed)}
      ${pathLine('Excel', excelPath)}
    </div>
    ${excelPath ? `<a id="excel-link" class="download" href="/api/tasks/${state.taskId}/export">下載 Excel</a>` : ''}`;
  $('chat-log').appendChild(resultMessage);
  show('data-card');
  const data = await api(`/api/tasks/${state.taskId}/data`);
  $('data-preview').innerHTML = `<p class="muted">目前保存 ${data.documents.length} 篇文章與 ${data.images.length} 張圖片的 metadata。</p>`;
  scrollChat();
}

async function queryLocal() {
  const question = $('local-question').value.trim();
  if (!question || !state.taskId) return;
  addMessage('user', `針對本機資料：${question}`);
  $('answer').textContent = '查詢本機資料中…';
  try {
    const result = await api('/api/query', { method: 'POST', body: JSON.stringify({ task_id: state.taskId, question }) });
    $('answer').textContent = result.answer;
    addMessage('agent', result.answer);
  } catch (error) {
    $('answer').textContent = error.message;
    addMessage('agent', `本機資料查詢失敗：${error.message}`, 'error');
  }
}

function closeSourceDialog() {
  hide('source-overlay');
  addMessage('agent', '來源選擇已暫停。你可以稍後再按「確認搜尋詞並找來源」。');
}

$('analyze-btn').addEventListener('click', analyze);
$('collect-btn').addEventListener('click', collect);
$('close-source-btn').addEventListener('click', closeSourceDialog);
$('query-btn').addEventListener('click', queryLocal);
$('query').addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
    event.preventDefault();
    analyze();
  }
});
health();
