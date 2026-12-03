const stagedFiles = [];
let lastRawJsonPayload = '';
let currentPreviewText = '';
let currentPreviewHtml = '';

let companionMode = 'auto';
let companionAutoState = 'idle';
let typingResetTimer = null;

const COMPANION_STATE_GIFS = {
  idle: 'idle.gif',
  usertyping: 'usertyping.gif',
  thinking: 'thinking.gif',
  generating: 'generating.gif',
  error: 'error.gif',
};

function refreshCompanionGif() {
  const img = document.getElementById('companionGif');
  if (!img) return;
  const targetFile = (companionMode && companionMode !== 'auto')
    ? companionMode
    : (COMPANION_STATE_GIFS[companionAutoState] || 'idle.gif');
  const nextSrc = `/assets/${targetFile}`;
  if (!img.getAttribute('src') || !img.getAttribute('src').endsWith(targetFile)) {
    img.setAttribute('src', nextSrc);
  }
}

function setCompanionChoice(val) {
  companionMode = 'auto';
  refreshCompanionGif();
}

function setCompanionState(stateName) {
  if (COMPANION_STATE_GIFS[stateName]) {
    companionAutoState = stateName;
    refreshCompanionGif();
  }
}

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function formatInlineRichText(raw) {
  let safe = escapeHtml(raw);
  safe = safe.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  safe = safe.replace(/^([A-Za-z][A-Za-z0-9 _/-]{1,28}:)(\s+)/, '<strong>$1</strong>$2');
  return safe;
}

function renderBlocksToHtml(blocks) {
  if (!Array.isArray(blocks) || !blocks.length) return '';
  const out = ['<div class="doc-render">'];
  let listMode = null;
  const closeList = () => {
    if (listMode === 'ul') out.push('</ul>');
    if (listMode === 'ol') out.push('</ol>');
    listMode = null;
  };
  for (const b of blocks) {
    if (b.type === 'ul_item') {
      if (listMode !== 'ul') { closeList(); out.push('<ul>'); listMode = 'ul'; }
      out.push(`<li>${formatInlineRichText(b.text)}</li>`);
    } else if (b.type === 'ol_item') {
      if (listMode !== 'ol') { closeList(); out.push('<ol>'); listMode = 'ol'; }
      out.push(`<li>${formatInlineRichText(b.text)}</li>`);
    } else {
      closeList();
      if (b.type === 'h1') out.push(`<h1>${formatInlineRichText(b.text)}</h1>`);
      else if (b.type === 'h2') out.push(`<h2>${formatInlineRichText(b.text)}</h2>`);
      else if (b.type === 'h3') out.push(`<h3>${formatInlineRichText(b.text)}</h3>`);
      else if (b.type === 'table' && Array.isArray(b.rows) && b.rows.length) {
        out.push('<div class="doc-table-wrap"><table><thead><tr>');
        b.rows[0].forEach(cell => out.push(`<th>${formatInlineRichText(cell)}</th>`));
        out.push('</tr></thead><tbody>');
        b.rows.slice(1).forEach(r => {
          out.push('<tr>');
          r.forEach(cell => out.push(`<td>${formatInlineRichText(cell)}</td>`));
          out.push('</tr>');
        });
        out.push('</tbody></table></div>');
      } else {
        out.push(`<p>${formatInlineRichText(b.text || '')}</p>`);
      }
    }
  }
  closeList();
  out.push('</div>');
  return out.join('');
}

function renderPlainOrMarkdownToHtml(text) {
  const lines = String(text || '').split(/\r?\n/);
  const blocks = [];
  let tableBuffer = [];
  const flushTable = () => {
    if (tableBuffer.length) {
      blocks.push({ type: 'table', rows: tableBuffer });
      tableBuffer = [];
    }
  };
  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) { flushTable(); continue; }
    if (line.includes(' | ')) {
      const cells = line.split('|').map(c => c.trim()).filter((_, idx, arr) => !(idx === 0 && _ === '') && !(idx === arr.length - 1 && _ === ''));
      if (cells.every(c => /^:?-{2,}:?$/.test(c))) continue;
      tableBuffer.push(cells);
      continue;
    }
    flushTable();
    if (line.startsWith('=== ') && line.endsWith(' ===')) {
      blocks.push({ type: 'h2', text: line.slice(4, -4) });
    } else if (line.startsWith('### ')) {
      blocks.push({ type: 'h3', text: line.slice(4) });
    } else if (line.startsWith('## ')) {
      blocks.push({ type: 'h2', text: line.slice(3) });
    } else if (line.startsWith('# ')) {
      blocks.push({ type: 'h1', text: line.slice(2) });
    } else if (/^[-*]\s+/.test(line)) {
      blocks.push({ type: 'ul_item', text: line.replace(/^[-*]\s+/, '') });
    } else if (/^\d+\.\s+/.test(line)) {
      blocks.push({ type: 'ol_item', text: line.replace(/^\d+\.\s+/, '') });
    } else if (line === line.toUpperCase() && line.length >= 4 && line.length <= 60 && /[A-Z]/.test(line)) {
      blocks.push({ type: 'h3', text: line });
    } else {
      blocks.push({ type: 'p', text: line });
    }
  }
  flushTable();
  return renderBlocksToHtml(blocks);
}

function autoResizePrompt(el) {
  if (!el) return;
  el.style.height = 'auto';
  const maxH = 200;
  const nextH = Math.min(el.scrollHeight, maxH);
  el.style.height = `${Math.max(nextH, 28)}px`;
  el.style.overflowY = el.scrollHeight > maxH ? 'auto' : 'hidden';
}

function applyTaskPreset(promptText) {
  const promptEl = document.getElementById('taskPrompt');
  if (!promptEl) return;
  promptEl.value = promptText;
  autoResizePrompt(promptEl);
  promptEl.focus();
}

function getFileIconSvg(fileName) {
  const ext = (fileName || '').split('.').pop().toLowerCase();
  if (['xlsx', 'xlsm', 'xls', 'csv'].includes(ext)) {
    return '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="16" y2="17"/><line x1="12" y1="11" x2="12" y2="19"/></svg>';
  }
  if (['docx', 'doc', 'pdf', 'txt', 'md'].includes(ext)) {
    return '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg>';
  }
  return '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><polyline points="13 2 13 9 20 9"/></svg>';
}

const activeChipUrls = [];

function isImageFile(file) {
  if (!file) return false;
  if (file.type && file.type.startsWith('image/')) return true;
  const ext = (file.name || '').split('.').pop().toLowerCase();
  return ['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'svg'].includes(ext);
}

function clearChipUrls() {
  while (activeChipUrls.length) {
    const url = activeChipUrls.pop();
    URL.revokeObjectURL(url);
  }
}

function renderStagedFiles() {
  clearChipUrls();
  const list = document.getElementById('stagedFilesList');
  const countLbl = document.getElementById('fileCountLabel');
  list.innerHTML = '';
  if (!stagedFiles.length) {
    list.style.display = 'none';
    countLbl.textContent = 'No Files Added';
    return;
  }
  list.style.display = 'flex';
  countLbl.textContent = `${stagedFiles.length} File(s) Added`;
  stagedFiles.forEach((f, idx) => {
    const isImg = isImageFile(f);
    const chip = document.createElement('div');
    chip.className = isImg ? 'file-chip is-image' : 'file-chip';
    chip.dataset.ext = (f.name.split('.').pop() || 'file').toLowerCase();
    let mediaHtml = getFileIconSvg(f.name);
    if (isImg) {
      const objUrl = URL.createObjectURL(f);
      activeChipUrls.push(objUrl);
      mediaHtml = `<img src="${objUrl}" alt="${f.name}" class="file-chip-thumb" />`;
    }
    chip.innerHTML = `<button type="button" class="chip-remove" onclick="removeStagedFile(${idx})">&#8855;</button><div class="file-chip-icon">${mediaHtml}</div><span class="file-chip-name" title="${f.name}">${f.name}</span>`;
    list.appendChild(chip);
  });
}

function handleFilesAdded(fileList) {
  for (const f of fileList) stagedFiles.push(f);
  document.getElementById('taskFilePicker').value = '';
  renderStagedFiles();
}

function removeStagedFile(idx) {
  stagedFiles.splice(idx, 1);
  renderStagedFiles();
}

async function parseApiResponse(res) {
  const rawText = await res.text();
  try {
    return { parsed: JSON.parse(rawText), rawText };
  } catch (e) {
    return { parsed: {}, rawText };
  }
}

async function syncBrain() {
  const btn = document.getElementById('syncKbBtn');
  const answerBox = document.getElementById('answerBox');
  const orig = btn.textContent;
  btn.disabled = true;
  btn.textContent = 'Syncing KB...';
  try {
    const res = await fetch('/knowledge/sync', { method: 'POST' });
    const { parsed, rawText } = await parseApiResponse(res);
    if (!res.ok) throw new Error(parsed.detail || rawText || `HTTP ${res.status}`);
    btn.textContent = 'KB Synced';
    setTimeout(() => { btn.textContent = orig; }, 2200);
  } catch (err) {
    alert('Sync failed: ' + err.message);
    btn.textContent = orig;
  } finally {
    if (answerBox && answerBox.textContent === 'Generating response...') {
      answerBox.textContent = '(Stream ended without a text response ? check Json below or server logs.)';
    }
    const activeBadge = document.getElementById('skillBadge');
    const activeSkill = activeBadge && activeBadge.textContent
      ? activeBadge.textContent.replace(/^Skill:\s*/i, '').trim()
      : '';
    if (answerBox) finalizeCurrentTurnInHistory(answerBox.textContent, activeSkill);
    btn.disabled = false;
  }
}

async function refreshWorkspace() {
  const sel = document.getElementById('workspaceSelect');
  try {
    const res = await fetch('/tasks/workspace/files');
    const { parsed } = await parseApiResponse(res);
    const files = Array.isArray(parsed) ? parsed : (parsed.files || []);
    sel.innerHTML = '<option value="">-- None selected --</option>';
    files.forEach(name => {
      const opt = document.createElement('option');
      opt.value = name;
      opt.textContent = name;
      sel.appendChild(opt);
    });
  } catch (e) {
    console.warn('Workspace refresh failed:', e);
  }
}

function copyAnswer() {
  const txt = document.getElementById('answerBox').textContent || lastRawJsonPayload || '';
  if (navigator.clipboard && txt) {
    navigator.clipboard.writeText(txt).then(() => {
      const btn = document.getElementById('copyBtn');
      btn.textContent = 'Copied';
      setTimeout(() => { btn.textContent = 'Copy'; }, 1500);
    }).catch(() => {});
  }
}

function toggleFullJson() {
  document.getElementById('rawJson').classList.toggle('expanded-full');
}

function copyFullJson() {
  if (navigator.clipboard && lastRawJsonPayload) {
    navigator.clipboard.writeText(lastRawJsonPayload).catch(() => {});
  }
}

function openPreviewModal() {
  document.getElementById('modalFileName').textContent = document.getElementById('previewFileName').textContent;
  const modalStage = document.getElementById('modalStage');
  if (currentPreviewHtml) {
    modalStage.innerHTML = currentPreviewHtml;
  } else {
    modalStage.textContent = currentPreviewText || '';
  }
  document.getElementById('previewModal').style.display = 'flex';
}

function closePreviewModal() {
  document.getElementById('previewModal').style.display = 'none';
}

async function submitTaskReview(verdict) {
  const statusEl = document.getElementById('reviewStatus');
  const commentEl = document.getElementById('reviewCommentBox');
  const answerEl = document.getElementById('answerBox');
  const comment = commentEl ? commentEl.value.trim() : '';
  const excerpt = (answerEl ? answerEl.textContent : '').trim().slice(0, 2000);
  if (statusEl) statusEl.textContent = 'Saving review...';
  try {
    const resp = await fetch('/tasks/review', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ verdict, comment, output_excerpt: excerpt }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || ('HTTP ' + resp.status));
    const label = verdict === 'approved' ? 'Approved' : 'Flagged as mistake';
    if (statusEl) statusEl.textContent = `${label} (Review #${data.review.id})`;
  } catch (err) {
    if (statusEl) statusEl.textContent = 'Review failed: ' + err.message;
  }
}

function formatInspectedFilesPreview(files) {
  if (!Array.isArray(files) || !files.length) return '(No file preview available)';
  return files.map((f, i) => {
    const name = f.file_name || f.filename || `File ${i + 1}`;
    const lines = [`=== ${name} ===`];
    if (f.sheet_name) lines.push(`Sheet: ${f.sheet_name}`);
    if (Array.isArray(f.sheets) && f.sheets.length) lines.push(`Sheets: ${f.sheets.join(', ')}`);
    if (Array.isArray(f.columns) && f.columns.length) lines.push(`Columns: ${f.columns.join(' | ')}`);
    if (typeof f.row_count === 'number') lines.push(`Rows: ${f.row_count}`);
    if (typeof f.preview_text === 'string' && f.preview_text.trim()) {
      lines.push(f.preview_text.trim());
    } else if (typeof f.text_preview === 'string' && f.text_preview.trim()) {
      lines.push(f.text_preview.trim());
    } else if (typeof f.content === 'string' && f.content.trim()) {
      lines.push(f.content.trim());
    } else if (Array.isArray(f.sample_rows) && f.sample_rows.length) {
      lines.push('--- Sample Rows ---');
      f.sample_rows.slice(0, 30).forEach(r => lines.push(Array.isArray(r) ? r.join(' | ') : String(r)));
    } else if (Array.isArray(f.rows) && f.rows.length) {
      lines.push('--- Rows ---');
      f.rows.slice(0, 30).forEach(r => lines.push(Array.isArray(r) ? r.join(' | ') : String(r)));
    } else {
      lines.push('(Structured file inspected ? expand Json below for full metadata)');
    }
    return lines.join('\n');
  }).join('\n\n');
}

async function updateFilePreview(data, finalText) {
  const previewCard = document.getElementById('previewCard');
  const previewName = document.getElementById('previewFileName');
  const previewStage = document.getElementById('previewStage');
  const dlLink = document.getElementById('downloadLink');

  const hasArtifact = Boolean(data && (data.artifact_file || data.download_url));
  const hasInspectedFiles = Boolean(data && Array.isArray(data.files) && data.files.length > 0);

  if (!hasArtifact && !hasInspectedFiles) {
    previewCard.style.display = 'none';
    previewStage.innerHTML = '';
    previewStage.classList.remove('is-placeholder');
    currentPreviewText = '';
    currentPreviewHtml = '';
    dlLink.style.display = 'none';
    return;
  }

  previewCard.style.display = 'block';
  if (hasArtifact) {
    const fileName = data.artifact_file || (data.download_url ? decodeURIComponent(data.download_url.split('/').pop() || '') : 'Generated File');
    previewName.textContent = fileName || 'Generated File';
    if (data.download_url) {
      dlLink.href = data.download_url;
      dlLink.style.display = 'inline-flex';
    } else if (fileName && fileName !== 'Generated File') {
      dlLink.href = `/tasks/download/${encodeURIComponent(fileName)}`;
      dlLink.style.display = 'inline-flex';
    } else {
      dlLink.style.display = 'none';
    }

    previewStage.textContent = 'File Preview';
    previewStage.classList.add('is-placeholder');
    currentPreviewText = finalText || JSON.stringify(data, null, 2);
    currentPreviewHtml = '';

    if (fileName && fileName !== 'Generated File') {
      try {
        const resp = await fetch(`/tasks/preview/${encodeURIComponent(fileName)}`);
        const payload = await resp.json();
        if (!resp.ok) throw new Error(payload.detail || `HTTP ${resp.status}`);
        previewStage.classList.remove('is-placeholder');
        currentPreviewText = payload.preview || '(No preview content)';
        currentPreviewHtml = (Array.isArray(payload.blocks) && payload.blocks.length)
          ? renderBlocksToHtml(payload.blocks)
          : renderPlainOrMarkdownToHtml(currentPreviewText);
        previewStage.innerHTML = currentPreviewHtml;
      } catch (err) {
        previewStage.classList.remove('is-placeholder');
        currentPreviewText = `Preview unavailable: ${err.message}`;
        currentPreviewHtml = '';
        previewStage.textContent = currentPreviewText;
      }
    }
  } else {
    previewName.textContent = data.files.map(f => f.file_name || f.filename || 'File').join(', ');
    previewStage.classList.remove('is-placeholder');
    currentPreviewText = formatInspectedFilesPreview(data.files);
    currentPreviewHtml = renderPlainOrMarkdownToHtml(currentPreviewText);
    previewStage.innerHTML = currentPreviewHtml;
    dlLink.style.display = 'none';
  }
}

function formatRichText(raw) {
  if (!raw) return '';
  let s = String(raw).replace(/\r\n/g, '\n');
  s = s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  s = s.replace(/^###\s+(.+)$/gm, '<strong>$1</strong>');
  s = s.replace(/^##\s+(.+)$/gm, '<strong>$1</strong>');
  s = s.replace(/^#\s+(.+)$/gm, '<strong>$1</strong>');
  s = s.replace(/\*\*([\s\S]+?)\*\*/g, '<strong>$1</strong>');
  s = s.replace(/(^|[^*])\*([^\*\n]+?)\*(?!\*)/g, '$1<em>$2</em>');
  s = s.replace(/`([^`\n]+?)`/g, '<code>$1</code>');
  s = s.replace(/^([ \t]*)[*-]\s+(.+)$/gm, '$1&bull; $2');
  return s;
}

async function renderResult(title, answerText, data) {
  setWelcomeMode(false);
  const panel = document.getElementById('outputPanel');
  const thinkingBlock = document.getElementById('thinkingBlock');
  const jsonDetails = document.getElementById('rawJsonDetails');
  const copyBtn = document.getElementById('copyBtn');
  if (thinkingBlock) thinkingBlock.style.display = 'none';
  if (jsonDetails) jsonDetails.style.display = 'none';
  if (copyBtn) copyBtn.style.display = 'inline-block';
  panel.style.display = 'flex';
  const finalText = (answerText && String(answerText).trim())
    ? answerText
    : (data && typeof data.answer === 'string' && data.answer.trim() ? data.answer : '');
  document.getElementById('answerBox').innerHTML = formatRichText(finalText || '(No text summary returned ? check Json below.)');
  try { lastRawJsonPayload = JSON.stringify(data, null, 2); } catch (e) { lastRawJsonPayload = String(data); }
  document.getElementById('rawJson').textContent = lastRawJsonPayload;

  const badge = document.getElementById('skillBadge');
  if (data && data.skill_used) {
    badge.textContent = `Skill: ${data.skill_used}`;
    badge.style.display = 'inline-block';
  } else {
    badge.style.display = 'none';
  }

  const stepsList = document.getElementById('stepsList');
  stepsList.innerHTML = '';
  if (data && Array.isArray(data.executed_steps) && data.executed_steps.length) {
    stepsList.style.display = 'block';
    data.executed_steps.forEach(s => {
      const li = document.createElement('li');
      li.textContent = s;
      stepsList.appendChild(li);
    });
  } else {
    stepsList.style.display = 'none';
  }

  await updateFilePreview(data, finalText);
  panel.scrollIntoView({ behavior: 'smooth', block: 'end' });
  if (typeof applyDevVisibility === 'function') applyDevVisibility();
}

function appendUserTurnToHistory(promptText, attachedFiles = []) {
  const histEl = document.getElementById('conversationHistory');
  const userRowEl = document.getElementById('userPromptRow');
  if (userRowEl) userRowEl.style.display = 'none';
  if (!histEl || (!promptText && !attachedFiles.length)) return null;

  const turnEl = document.createElement('div');
  turnEl.className = 'history-turn';

  const uRow = document.createElement('div');
  uRow.className = 'user-row';
  uRow.style.display = 'flex';

  const uTag = document.createElement('span');
  uTag.className = 'user-tag';
  uTag.textContent = 'User 0001';
  uRow.appendChild(uTag);

  if (Array.isArray(attachedFiles) && attachedFiles.length) {
    const attWrap = document.createElement('div');
    attWrap.className = 'user-attachments';
    attachedFiles.forEach(item => {
      const pill = document.createElement('div');
      pill.className = 'sent-file-pill';
      pill.title = item.name;
      pill.innerHTML = `${getFileIconSvg(item.name)}<span>${escapeHtml(item.name)}</span>`;
      attWrap.appendChild(pill);
    });
    uRow.appendChild(attWrap);
  }

  const uBubble = document.createElement('div');
  uBubble.className = 'user-bubble';
  uBubble.textContent = promptText;
  uRow.appendChild(uBubble);
  turnEl.appendChild(uRow);

  const aiSlot = document.createElement('div');
  aiSlot.className = 'ai-block history-ai-pending';
  turnEl.appendChild(aiSlot);

  histEl.appendChild(turnEl);
  window.__currentHistoryAiSlot = aiSlot;
  return aiSlot;
}

function finalizeCurrentTurnInHistory(replyText, skillUsed) {
  const aiSlot = window.__currentHistoryAiSlot;
  if (!aiSlot) return;
  const cleanText = String(replyText || '').trim();
  if (!cleanText || cleanText === 'Generating response...') return;

  aiSlot.classList.remove('history-ai-pending');
  aiSlot.innerHTML = '';

  const head = document.createElement('div');
  head.className = 'ai-head';

  const title = document.createElement('span');
  title.className = 'block-label-dark';
  title.textContent = 'Brillio AI';
  head.appendChild(title);

  if (skillUsed) {
    const badge = document.createElement('span');
    badge.className = 'badge';
    badge.style.display = 'inline-block';
    badge.textContent = `Skill: ${skillUsed}`;
    head.appendChild(badge);
  }

  const body = document.createElement('div');
  body.className = 'history-ai-answer';
  body.innerHTML = formatRichText(cleanText);

  aiSlot.appendChild(head);
  aiSlot.appendChild(body);
}

function archiveActiveTurnIfAny() {
  const answerEl = document.getElementById('answerBox');
  const badgeEl = document.getElementById('skillBadge');
  const skillText = badgeEl && badgeEl.textContent
    ? badgeEl.textContent.replace(/^Skill:\s*/i, '').trim()
    : '';
  if (window.__currentHistoryAiSlot && answerEl) {
    finalizeCurrentTurnInHistory(answerEl.textContent, skillText);
  }
}

window.__activeTaskController = null;
const SEND_ICON_SVG = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"></line><polygon points="22 2 15 22 11 13 2 9 22 2"></polygon></svg>';
const STOP_ICON_SVG = '<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor"><rect x="5" y="5" width="14" height="14" rx="2.5"></rect></svg>';

function setSendButtonStopping(isGenerating) {
  const btn = document.getElementById('runTaskBtn');
  if (!btn) return;
  if (!btn.dataset.defaultHtml) btn.dataset.defaultHtml = btn.innerHTML;
  if (isGenerating) {
    btn.disabled = false;
    btn.classList.add('is-stopping');
    btn.title = 'Stop response';
    btn.setAttribute('aria-label', 'Stop response');
    btn.innerHTML = STOP_ICON_SVG;
  } else {
    btn.disabled = false;
    btn.classList.remove('is-stopping');
    btn.title = 'Send prompt';
    btn.setAttribute('aria-label', 'Send prompt');
    btn.innerHTML = btn.dataset.defaultHtml || SEND_ICON_SVG;
  }
}

function stopCurrentTask() {
  if (window.__activeTaskController) {
    window.__activeTaskController.abort();
    window.__activeTaskController = null;
  }
}

async function executeTask() {
  const runBtnEl = document.getElementById('runTaskBtn');
  if (window.__activeTaskController && runBtnEl && !runBtnEl.classList.contains('is-stopping')) {
    window.__activeTaskController = null;
  }
  if (window.__activeTaskController) {
    stopCurrentTask();
    return;
  }

  const promptEl = document.getElementById('taskPrompt');
  const reqText = promptEl.value.trim();
  if (!reqText) { alert('Please enter a prompt.'); return; }

  promptEl.value = '';
  autoResizePrompt(promptEl);
  archiveActiveTurnIfAny();
  window.__currentHistoryAiSlot = null;

  const wsSelectEl = document.getElementById('workspaceSelect');
  const wsVal = wsSelectEl ? wsSelectEl.value : '';
  const sentAttachments = [
    ...stagedFiles.map(f => ({ name: f.name })),
    ...(wsVal ? [{ name: wsVal }] : []),
  ];

  appendUserTurnToHistory(reqText, sentAttachments);

  const formData = new FormData();
  formData.append('request', reqText);
  stagedFiles.forEach(file => formData.append('files', file));
  if (wsVal) formData.append('workspace_file', wsVal);

  stagedFiles.length = 0;
  renderStagedFiles();
  if (wsSelectEl) wsSelectEl.value = '';
  const sheetVal = document.getElementById('taskSheet').value.trim();
  if (sheetVal) formData.append('sheet_name', sheetVal);
  const deptVal = document.getElementById('taskDept').value;
  if (deptVal) formData.append('department_code', deptVal);
  formData.append('use_knowledge_base', document.getElementById('taskUseKb').checked);

  const panel = document.getElementById('outputPanel');
  const thinkingBox = document.getElementById('thinkingBox');
  const thinkingStatus = document.getElementById('thinkingStatus');
  const answerBox = document.getElementById('answerBox');

  setWelcomeMode(false);
  panel.style.display = 'flex';
  const copyBtn = document.getElementById('copyBtn');
  if (copyBtn) copyBtn.style.display = 'none';
  applyDevVisibility();

  document.getElementById('previewCard').style.display = 'none';
  thinkingBox.textContent = '[Request] Sending prompt to Brillio AI...\n';
  thinkingStatus.textContent = '(Running...)';
  setCompanionState('thinking');
  answerBox.textContent = 'Generating response...';
  document.getElementById('skillBadge').style.display = 'none';
  document.getElementById('stepsList').style.display = 'none';
  document.getElementById('rawJson').textContent = '';

  const controller = new AbortController();
  window.__activeTaskController = controller;
  setSendButtonStopping(true);

  try {
    const res = await fetch('/tasks/execute/stream', {
      method: 'POST',
      body: formData,
      signal: controller.signal,
    });
    if (!res.ok || !res.body) {
      const { parsed, rawText } = await parseApiResponse(res);
      throw new Error(parsed.detail || rawText || `HTTP ${res.status}`);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let streamedAnswer = '';
    let completedPayload = null;

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const events = buffer.split('\n\n');
      buffer = events.pop() || '';

      for (const rawEvent of events) {
        let evType = 'message';
        let evData = '';
        for (const line of rawEvent.split('\n')) {
          if (line.startsWith('event:')) evType = line.slice(6).trim();
          else if (line.startsWith('data:')) evData += line.slice(5).trim();
        }
        if (!evData) continue;

        let payload = {};
        try { payload = JSON.parse(evData); } catch (_) { payload = { text: evData }; }
        if (payload && typeof payload === 'object' && payload.event && evType === 'message') {
          evType = String(payload.event);
        }

        const chunk =
          (typeof payload.text === 'string' && payload.text) ||
          (typeof payload.delta === 'string' && payload.delta) ||
          (typeof payload.token === 'string' && payload.token) ||
          (typeof payload.content === 'string' && payload.content) ||
          (typeof payload.data === 'string' && payload.data) ||
          '';

        if (evType === 'thinking' || evType === 'status' || evType === 'step') {
          if (chunk) {
            thinkingBox.textContent += chunk.endsWith('\n') ? chunk : `${chunk}\n`;
            thinkingBox.scrollTop = thinkingBox.scrollHeight;
          }
        } else if (evType === 'answer' || evType === 'chunk' || evType === 'token') {
          setCompanionState('generating');
          if (answerBox.textContent === 'Generating response...') answerBox.textContent = '';
          streamedAnswer += chunk;
          answerBox.innerHTML = formatRichText(streamedAnswer);
        } else if (evType === 'done' || evType === 'complete' || evType === 'final') {
          completedPayload = payload;
          thinkingStatus.textContent = typeof payload.latency_ms === 'number'
            ? `(Completed in ${(payload.latency_ms / 1000).toFixed(1)}s)`
            : '(Completed)';
          const candidateAnswer =
            (typeof payload.answer === 'string' && payload.answer.trim()) ||
            (typeof payload.response === 'string' && payload.response.trim()) ||
            (typeof payload.message === 'string' && payload.message.trim()) ||
            (typeof payload.output === 'string' && payload.output.trim()) ||
            '';
          const mergedAnswer = candidateAnswer || streamedAnswer || (answerBox.textContent === 'Generating response...' ? '' : answerBox.textContent);
          await renderResult('Task Completed', mergedAnswer, payload);
        } else if (evType === 'error') {
          throw new Error(payload.detail || payload.error || payload.message || 'Stream error');
        } else if (chunk) {
          if (answerBox.textContent === 'Generating response...') answerBox.textContent = '';
          streamedAnswer += chunk;
          answerBox.innerHTML = formatRichText(streamedAnswer);
        }
      }
    }

    if (!completedPayload && (streamedAnswer.trim() || (answerBox.textContent && answerBox.textContent !== 'Generating response...'))) {
      await renderResult('Task Completed', streamedAnswer || answerBox.textContent, { answer: streamedAnswer || answerBox.textContent });
    }
  } catch (err) {
    if (err && err.name === 'AbortError') {
      thinkingStatus.textContent = '(Stopped)';
      thinkingBox.textContent += '\n[Stopped by user]';
      if (answerBox.textContent === 'Generating response...' || !answerBox.textContent.trim()) {
        answerBox.textContent = 'Response stopped.';
      }
    } else {
      thinkingStatus.textContent = '(Error)';
      setCompanionState('error');
      answerBox.textContent = `Error: ${err.message || err}`;
    }
  } finally {
    window.__activeTaskController = null;
    setSendButtonStopping(false);
    if (companionAutoState !== 'error') setCompanionState('idle');
    if (answerBox.textContent === 'Generating response...') {
      answerBox.textContent = '(Stream ended without a text response ? check Json below or server logs.)';
    }
  }
}

async function inspectOnly() {
  const wsVal = document.getElementById('workspaceSelect').value;
  const sheetVal = document.getElementById('taskSheet').value.trim();
  if (!stagedFiles.length && !wsVal) {
    alert('Add one or more files or select one from storage\\workspace\\ first.');
    return;
  }

  const btn = document.getElementById('inspectBtn');
  btn.disabled = true;
  try {
    const results = [];
    for (const f of stagedFiles) {
      const fd = new FormData();
      fd.append('file', f);
      if (sheetVal) fd.append('sheet_name', sheetVal);
      const res = await fetch('/files/inspect', { method: 'POST', body: fd });
      const { parsed, rawText } = await parseApiResponse(res);
      if (!res.ok) throw new Error(parsed.detail || rawText || `HTTP ${res.status}`);
      results.push(parsed);
    }
    if (wsVal) {
      const fd = new FormData();
      fd.append('workspace_file', wsVal);
      if (sheetVal) fd.append('sheet_name', sheetVal);
      const res = await fetch('/tasks/workspace/inspect', { method: 'POST', body: fd });
      const { parsed, rawText } = await parseApiResponse(res);
      if (!res.ok) throw new Error(parsed.detail || rawText || `HTTP ${res.status}`);
      results.push(parsed);
    }
    await renderResult(
      `Inspected ${results.length} File(s)`,
      `Deterministic inspection completed for ${results.map(r => r.file_name).join(', ')}. Expand Json below to view full schemas.`,
      { count: results.length, files: results }
    );
  } catch (err) {
    await renderResult('Error', err.message, { error: err.message });
  } finally {
    btn.disabled = false;
  }
}

function setWelcomeMode(enabled) {
  const streamArea = document.querySelector('.stream-area');
  if (!streamArea) return;
  streamArea.classList.toggle('is-welcome', Boolean(enabled));
}

function showInitialWelcome() {
  const panel = document.getElementById('outputPanel');
  const thinkingBlock = document.getElementById('thinkingBlock');
  const jsonDetails = document.getElementById('rawJsonDetails');
  const reviewBar = document.getElementById('reviewBar');
  const copyBtn = document.getElementById('copyBtn');
  const answerBox = document.getElementById('answerBox');
  if (!panel || !answerBox) return;

  setWelcomeMode(true);
  panel.style.display = 'flex';
  if (thinkingBlock) thinkingBlock.style.display = 'none';
  if (jsonDetails) jsonDetails.style.display = 'none';
  if (reviewBar) reviewBar.style.display = 'none';
  if (copyBtn) copyBtn.style.display = 'none';
  answerBox.textContent = 'Welcome! What file or task would you like to work on first?';
  setCompanionState('idle');
}

function toggleDevPanel() {
  const panel = document.getElementById('devPanel');
  const arrow = document.getElementById('devNavArrow');
  if (!panel) return;
  const open = panel.classList.toggle('is-open');
  if (arrow) arrow.innerHTML = open ? '&#9652;' : '&#9662;';
}

function applyDevVisibility() {
  const streamArea = document.querySelector('.stream-area');
  const isWelcome = Boolean(streamArea && streamArea.classList.contains('is-welcome'));
  const showThinking = !isWelcome && Boolean(document.getElementById('devShowThinking')?.checked);
  const showJson = !isWelcome && Boolean(document.getElementById('devShowJson')?.checked);
  const showReview = !isWelcome && Boolean(document.getElementById('devShowReview')?.checked);

  const thinkingEl = document.getElementById('thinkingBlock');
  const jsonEl = document.getElementById('rawJsonDetails');
  const reviewEl = document.getElementById('reviewBar');

  if (thinkingEl) thinkingEl.style.display = showThinking ? 'flex' : 'none';
  if (jsonEl) jsonEl.style.display = showJson ? 'block' : 'none';
  if (reviewEl) reviewEl.style.display = showReview ? 'flex' : 'none';
}

function enforceDefaultAllTeam() {
  const teamSel = document.getElementById('taskDept');
  if (!teamSel) return;
  let allOpt = Array.from(teamSel.options || []).find((o) =>
    /^all$/i.test((o.textContent || '').trim()) || o.value === ''
  );
  if (!allOpt) {
    allOpt = document.createElement('option');
    allOpt.value = '';
    allOpt.textContent = 'All';
    teamSel.insertBefore(allOpt, teamSel.firstChild);
  }
  teamSel.selectedIndex = Array.from(teamSel.options).indexOf(allOpt);
  teamSel.value = allOpt.value;
}

document.addEventListener('DOMContentLoaded', () => {
  const promptEl = document.getElementById('taskPrompt');
  if (promptEl) {
    autoResizePrompt(promptEl);
    promptEl.addEventListener('input', () => {
      autoResizePrompt(promptEl);
      if (companionAutoState !== 'thinking' && companionAutoState !== 'generating') {
        setCompanionState('usertyping');
        clearTimeout(typingResetTimer);
        typingResetTimer = setTimeout(() => {
          if (companionAutoState === 'usertyping') setCompanionState('idle');
        }, 900);
      }
    });
    promptEl.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        const runBtn = document.getElementById('runTaskBtn');
        if (!runBtn || !runBtn.disabled) executeTask();
      }
    });
  }
  showInitialWelcome();
  enforceDefaultAllTeam();
  refreshWorkspace();
});
document.addEventListener('DOMContentLoaded', () => {
  const picker = document.getElementById('taskFilePicker');
  if (picker && !picker.dataset.boundAddFile) {
    picker.dataset.boundAddFile = '1';
    picker.addEventListener('change', (e) => {
      if (e.target && e.target.files && e.target.files.length) {
        handleFilesAdded(e.target.files);
      }
    });
  }
});
