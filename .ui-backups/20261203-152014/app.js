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

const SKILL_PROMPTS = {
  showcard_docx: 'Generate showcard DOCX (DP-SC-001) for the attached file.',
  topline_reconcile: 'Reconcile topline tables across workbooks (BR-DP-002).',
  qpsmr_prep: 'Prepare QPSMR survey data tables (BR-DP-001).',
  document_generate: 'Generate a structured summary document from the attached inputs.',
  data_audit: 'Audit and compare the attached files for discrepancies and missing values.',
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
  if (!list || !countLbl) return;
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
      mediaHtml = `<img src="${objUrl}" alt="${escapeHtml(f.name)}" class="file-chip-thumb" />`;
    }
    chip.innerHTML = `<button type="button" class="chip-remove" onclick="removeStagedFile(${idx})">&#8855;</button><div class="file-chip-icon">${mediaHtml}</div><span class="file-chip-name" title="${escapeHtml(f.name)}">${escapeHtml(f.name)}</span>`;
    list.appendChild(chip);
  });
}

function handleFilesAdded(fileList) {
  for (const f of fileList) stagedFiles.push(f);
  const picker = document.getElementById('taskFilePicker');
  if (picker) picker.value = '';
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
  } catch (_) {
    return { parsed: {}, rawText };
  }
}

async function syncBrain() {
  const btn = document.getElementById('syncKbBtn');
  if (!btn) return;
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
    btn.disabled = false;
  }
}

async function refreshWorkspace() {
  const sel = document.getElementById('workspaceSelect');
  if (!sel) return;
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
  const answerEl = document.getElementById('answerBox');
  const txt = (answerEl && answerEl.textContent) || lastRawJsonPayload || '';
  if (navigator.clipboard && txt) {
    navigator.clipboard.writeText(txt).then(() => {
      const btn = document.getElementById('copyBtn');
      if (!btn) return;
      btn.textContent = 'Copied';
      setTimeout(() => { btn.textContent = 'Copy'; }, 1500);
    }).catch(() => {});
  }
}

function toggleFullJson() {
  const rawJsonEl = document.getElementById('rawJson');
  if (rawJsonEl) rawJsonEl.classList.toggle('expanded-full');
}

function copyFullJson() {
  if (navigator.clipboard && lastRawJsonPayload) {
    navigator.clipboard.writeText(lastRawJsonPayload).catch(() => {});
  }
}

function openPreviewModal() {
  const modalFileName = document.getElementById('modalFileName');
  const previewFileName = document.getElementById('previewFileName');
  const modalStage = document.getElementById('modalStage');
  const modal = document.getElementById('previewModal');
  if (modalFileName && previewFileName) {
    modalFileName.textContent = previewFileName.textContent;
  }
  if (modalStage) {
    if (currentPreviewHtml) {
      modalStage.innerHTML = currentPreviewHtml;
    } else {
      modalStage.textContent = currentPreviewText || '';
    }
  }
  if (modal) modal.style.display = 'flex';
}

function closePreviewModal() {
  const modal = document.getElementById('previewModal');
  if (modal) modal.style.display = 'none';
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
      lines.push('(Structured file inspected - expand Json below for full metadata)');
    }
    return lines.join('\n');
  }).join('\n\n');
}

async function updateFilePreview(data, finalText) {
  const previewCard = document.getElementById('previewCard');
  const previewName = document.getElementById('previewFileName');
  const previewStage = document.getElementById('previewStage');
  const dlLink = document.getElementById('downloadLink');
  if (!previewCard || !previewName || !previewStage || !dlLink) return;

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
  const copyBtn = document.getElementById('copyBtn');
  const answerBox = document.getElementById('answerBox');
  const rawJsonEl = document.getElementById('rawJson');
  if (copyBtn) copyBtn.style.display = 'inline-block';
  if (panel) panel.style.display = 'flex';

  const finalText = (answerText && String(answerText).trim())
    ? answerText
    : (data && typeof data.answer === 'string' && data.answer.trim() ? data.answer : '');

  if (answerBox) {
    answerBox.innerHTML = formatRichText(finalText || '(No text summary returned - check Json below.)');
  }

  try {
    lastRawJsonPayload = JSON.stringify(data, null, 2);
  } catch (_) {
    lastRawJsonPayload = String(data);
  }
  if (rawJsonEl) rawJsonEl.textContent = lastRawJsonPayload;

  const badge = document.getElementById('skillBadge');
  if (badge) {
    if (data && data.skill_used) {
      badge.textContent = `Skill: ${data.skill_used}`;
      badge.style.display = 'inline-block';
    } else {
      badge.style.display = 'none';
    }
  }

  const stepsList = document.getElementById('stepsList');
  if (stepsList) {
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
  }

  await updateFilePreview(data, finalText);
  if (panel) panel.scrollIntoView({ behavior: 'smooth', block: 'end' });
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
  
  if (window.__activeTaskController) {
    stopCurrentTask();
    return;
  }

  const promptEl = document.getElementById('taskPrompt');
  const reqText = promptEl ? promptEl.value.trim() : '';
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

  const sheetEl = document.getElementById('taskSheet');
  const deptEl = document.getElementById('taskDept');
  const kbEl = document.getElementById('taskUseKb');
  const sheetVal = sheetEl ? sheetEl.value.trim() : '';
  const deptVal = deptEl ? deptEl.value : '';
  if (sheetVal) formData.append('sheet_name', sheetVal);
  if (deptVal) formData.append('department_code', deptVal);
  formData.append('use_knowledge_base', Boolean(kbEl && kbEl.checked));

  const panel = document.getElementById('outputPanel');
  const thinkingBox = document.getElementById('thinkingBox');
  const thinkingStatus = document.getElementById('thinkingStatus');
  const answerBox = document.getElementById('answerBox');
  const previewCardEl = document.getElementById('previewCard');
  const skillBadgeEl = document.getElementById('skillBadge');
  const stepsListEl = document.getElementById('stepsList');
  const rawJsonEl = document.getElementById('rawJson');

  setWelcomeMode(false);
  if (panel) panel.style.display = 'flex';
  const copyBtn = document.getElementById('copyBtn');
  if (copyBtn) copyBtn.style.display = 'none';
  applyDevVisibility();

  if (previewCardEl) previewCardEl.style.display = 'none';
  if (thinkingBox) thinkingBox.textContent = '[Request] Sending prompt to Brillio AI...\n';
  if (thinkingStatus) thinkingStatus.textContent = '(Running...)';
  setCompanionState('thinking');
  if (answerBox) answerBox.textContent = 'Generating response...';
  if (skillBadgeEl) skillBadgeEl.style.display = 'none';
  if (stepsListEl) stepsListEl.style.display = 'none';
  if (rawJsonEl) rawJsonEl.textContent = '';

  const controller = new AbortController();
  window.__activeTaskController = controller;
  setSendButtonStopping(true);

  let streamedAnswer = '';
  let completedPayload = null;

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
          if (chunk && thinkingBox) {
            thinkingBox.textContent += chunk.endsWith('\n') ? chunk : `${chunk}\n`;
            thinkingBox.scrollTop = thinkingBox.scrollHeight;
          }
        } else if (evType === 'answer' || evType === 'chunk' || evType === 'token') {
          setCompanionState('generating');
          if (answerBox && answerBox.textContent === 'Generating response...') answerBox.textContent = '';
          streamedAnswer += chunk;
          if (answerBox) answerBox.innerHTML = formatRichText(streamedAnswer);
        } else if (evType === 'done' || evType === 'complete' || evType === 'final') {
          completedPayload = payload;
          if (thinkingStatus) {
            thinkingStatus.textContent = typeof payload.latency_ms === 'number'
              ? `(Completed in ${(payload.latency_ms / 1000).toFixed(1)}s)`
              : '(Completed)';
          }
          const candidateAnswer =
            (typeof payload.answer === 'string' && payload.answer.trim()) ||
            (typeof payload.response === 'string' && payload.response.trim()) ||
            (typeof payload.message === 'string' && payload.message.trim()) ||
            (typeof payload.output === 'string' && payload.output.trim()) ||
            '';
          const mergedAnswer = candidateAnswer || streamedAnswer || (answerBox && answerBox.textContent !== 'Generating response...' ? answerBox.textContent : '');
          await renderResult('Task Completed', mergedAnswer, payload);
        } else if (evType === 'error') {
          throw new Error(payload.detail || payload.error || payload.message || 'Stream error');
        } else if (chunk) {
          if (answerBox && answerBox.textContent === 'Generating response...') answerBox.textContent = '';
          streamedAnswer += chunk;
          if (answerBox) answerBox.innerHTML = formatRichText(streamedAnswer);
        }
      }
    }

    if (!completedPayload) {
      const fallbackText = streamedAnswer || (answerBox && answerBox.textContent !== 'Generating response...' ? answerBox.textContent : '');
      const fallbackPayload = {
        status: 'stream_ended_without_done',
        answer: fallbackText || '',
      };
      try { lastRawJsonPayload = JSON.stringify(fallbackPayload, null, 2); } catch (_) { lastRawJsonPayload = String(fallbackPayload); }
      if (rawJsonEl) rawJsonEl.textContent = lastRawJsonPayload;
      if (fallbackText.trim()) {
        await renderResult('Task Completed', fallbackText, fallbackPayload);
      }
    }
  } catch (err) {
    if (err && err.name === 'AbortError') {
      if (thinkingStatus) thinkingStatus.textContent = '(Stopped)';
      if (thinkingBox) thinkingBox.textContent += '\n[Stopped by user]';
      if (answerBox && (answerBox.textContent === 'Generating response...' || !answerBox.textContent.trim())) {
        answerBox.textContent = 'Response stopped.';
      }
    } else {
      if (thinkingStatus) thinkingStatus.textContent = '(Error)';
      setCompanionState('error');
      if (answerBox) answerBox.textContent = `Error: ${err.message || err}`;
    }
  } finally {
    window.__activeTaskController = null;
    setSendButtonStopping(false);
    if (companionAutoState !== 'error') setCompanionState('idle');
    if (answerBox && answerBox.textContent === 'Generating response...') {
      answerBox.textContent = '(Stream ended without a text response - check Json below or server logs.)';
    }
    const activeBadge = document.getElementById('skillBadge');
    const activeSkill = activeBadge && activeBadge.textContent
      ? activeBadge.textContent.replace(/^Skill:\s*/i, '').trim()
      : '';
    if (answerBox) finalizeCurrentTurnInHistory(answerBox.textContent, activeSkill);
  }
}

async function inspectOnly() {
  const wsVal = document.getElementById('workspaceSelect')?.value || '';
  const sheetVal = document.getElementById('taskSheet')?.value.trim() || '';
  if (!stagedFiles.length && !wsVal) {
    alert('Add one or more files or select one from storage\\workspace\\ first.');
    return;
  }

  const btn = document.getElementById('inspectBtn');
  if (btn) btn.disabled = true;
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
    if (btn) btn.disabled = false;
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

function initBrillioUi() {
  const promptEl = document.getElementById('taskPrompt');
  const wrap = promptEl ? promptEl.closest('.composer-prompt-wrap') : null;

  const expandPromptWrap = () => {
    if (wrap) wrap.classList.add('is-expanded');
  };
  const collapsePromptWrapIfEmpty = () => {
    if (promptEl && wrap && !promptEl.value.trim()) {
      wrap.classList.remove('is-expanded');
    }
  };

  if (promptEl && !promptEl.dataset.boundMain) {
    promptEl.dataset.boundMain = '1';
    autoResizePrompt(promptEl);

    promptEl.addEventListener('focus', expandPromptWrap);
    promptEl.addEventListener('click', expandPromptWrap);
    promptEl.addEventListener('paste', () => {
      expandPromptWrap();
      setTimeout(() => {
        autoResizePrompt(promptEl);
        expandPromptWrap();
      }, 0);
    });
    promptEl.addEventListener('input', () => {
      autoResizePrompt(promptEl);
      if (promptEl.value.trim()) expandPromptWrap();
      else collapsePromptWrapIfEmpty();

      if (companionAutoState !== 'thinking' && companionAutoState !== 'generating') {
        setCompanionState('usertyping');
        clearTimeout(typingResetTimer);
        typingResetTimer = setTimeout(() => {
          if (companionAutoState === 'usertyping') setCompanionState('idle');
        }, 900);
      }
    });
    promptEl.addEventListener('blur', collapsePromptWrapIfEmpty);
    promptEl.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        const runBtn = document.getElementById('runTaskBtn');
        if (!runBtn || !runBtn.disabled) executeTask();
      }
    });
  }

  const picker = document.getElementById('taskFilePicker');
  if (picker && !picker.dataset.boundAddFile) {
    picker.dataset.boundAddFile = '1';
    picker.addEventListener('change', (e) => {
      if (e.target && e.target.files && e.target.files.length) {
        handleFilesAdded(e.target.files);
      }
    });
  }

  const taskList = document.getElementById('specificTaskList');
  const arrowBtn = document.getElementById('specificTaskToggle');

  const setTaskListOpen = (nextOpen) => {
    if (!taskList) return;
    taskList.classList.toggle('is-open', Boolean(nextOpen));
    if (arrowBtn) {
      arrowBtn.classList.toggle('is-open', Boolean(nextOpen));
      arrowBtn.setAttribute('aria-expanded', String(Boolean(nextOpen)));
    }
  };

  if (taskList && !taskList.dataset.initializedClosed) {
    taskList.dataset.initializedClosed = '1';
    setTaskListOpen(false);
  }

  const headerEl = (taskList && taskList.previousElementSibling) || (arrowBtn ? arrowBtn.parentElement : null);
  if (headerEl && taskList && !headerEl.dataset.boundHeaderToggle) {
    headerEl.dataset.boundHeaderToggle = '1';
    headerEl.classList.add('task-header-toggle');
    headerEl.addEventListener('click', (e) => {
      if (e.target && e.target.closest('#specificTaskList li[data-skill]')) return;
      const isOpen = taskList.classList.contains('is-open');
      setTaskListOpen(!isOpen);
    });
  }

  document.querySelectorAll('#specificTaskList li[data-skill]').forEach((li) => {
    if (li.dataset.boundSkill) return;
    li.dataset.boundSkill = '1';
    li.addEventListener('click', (e) => {
      e.stopPropagation();
      const key = li.getAttribute('data-skill') || '';
      const targetPrompt = document.getElementById('taskPrompt');
      if (!targetPrompt) return;
      targetPrompt.value = SKILL_PROMPTS[key] || `Run ${key} on the selected input.`;
      expandPromptWrap();
      autoResizePrompt(targetPrompt);
      targetPrompt.focus();
      targetPrompt.dispatchEvent(new Event('input', { bubbles: true }));
    });
  });

  showInitialWelcome();
  enforceDefaultAllTeam();
  refreshWorkspace();
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initBrillioUi);
} else {
  initBrillioUi();
}

/* Fix stop button pointer-events and active controller state */
(function bindStopButtonDirect() {
  const attach = () => {
    const btn = document.getElementById('runTaskBtn');
    if (!btn || btn.dataset.boundStopFix) return;
    btn.dataset.boundStopFix = '1';
    btn.style.pointerEvents = 'auto';
    btn.style.zIndex = '5';
    btn.addEventListener('pointerdown', (e) => {
      if (btn.classList.contains('is-stopping') && window.__activeTaskController) {
        e.preventDefault();
        e.stopPropagation();
        stopCurrentTask();
        setSendButtonStopping(false);
      }
    }, true);
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', attach);
  } else {
    attach();
  }
})();

/* Fix #runTaskBtn click & stop handling */
(function bindRunTaskButton() {
  const wire = () => {
    const btn = document.getElementById('runTaskBtn');
    if (!btn || btn.dataset.boundRunBtn) return;
    btn.dataset.boundRunBtn = '1';
    btn.type = 'button';
    btn.style.pointerEvents = 'auto';
    btn.style.cursor = 'pointer';
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (btn.disabled) return;
      executeTask();
    });
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', wire);
  } else {
    wire();
  }
})();

/* Fix left sheet & workspace controls */
(function fixLeftDeckControls() {
  const wireLeftControls = () => {
    const sheetInput = document.getElementById('taskSheet');
    const wsSelect = document.getElementById('workspaceSelect');
    [sheetInput, wsSelect].forEach((el) => {
      if (!el) return;
      el.disabled = false;
      el.style.pointerEvents = 'auto';
      el.style.position = 'relative';
      el.style.zIndex = '5';
      el.addEventListener('mousedown', (e) => e.stopPropagation());
      el.addEventListener('click', (e) => {
        e.stopPropagation();
        if (typeof el.focus === 'function') el.focus();
      });
    });
    if (wsSelect && wsSelect.options.length <= 1 && typeof refreshWorkspace === 'function') {
      refreshWorkspace();
    }
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', wireLeftControls);
  } else {
    wireLeftControls();
  }
})();

/* Make upper task card header & toggle arrow clickable and expand smoothly */
(function fixTaskCardUpperClick() {
  const wire = () => {
    const taskCard = document.querySelector('.deck-card--tasks');
    const taskList = document.getElementById('specificTaskList');
    const arrowBtn = document.getElementById('specificTaskToggle');
    if (!taskCard || !taskList) return;

    const toggleList = (e) => {
      if (e && e.target && e.target.closest('#specificTaskList')) return;
      if (e) {
        e.preventDefault();
        e.stopPropagation();
      }
      const willOpen = !taskList.classList.contains('is-open');
      taskList.classList.toggle('is-open', willOpen);
      taskCard.classList.toggle('is-expanded', willOpen);
      if (arrowBtn) {
        arrowBtn.classList.toggle('is-open', willOpen);
        arrowBtn.setAttribute('aria-expanded', String(willOpen));
      }
    };

    if (!taskCard.dataset.boundUpperClick) {
      taskCard.dataset.boundUpperClick = '1';
      taskCard.addEventListener('click', toggleList, true);
    }

    if (arrowBtn && !arrowBtn.dataset.boundArrowDirect) {
      arrowBtn.dataset.boundArrowDirect = '1';
      arrowBtn.type = 'button';
      arrowBtn.addEventListener('click', toggleList, true);
    }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', wire);
  } else {
    wire();
  }
})();

/* Dock reviewBar directly above the center composer card */
(function dockReviewAboveComposer() {
  const placeReviewBar = () => {
    const reviewBar = document.getElementById('reviewBar');
    const composer = document.querySelector('.deck-card--composer');
    if (!reviewBar || !composer || !composer.parentElement) return;

    let dock = document.getElementById('composerReviewDock');
    if (!dock) {
      dock = document.createElement('div');
      dock.id = 'composerReviewDock';
      dock.className = 'composer-review-dock';
      composer.parentElement.insertBefore(dock, composer);
      dock.appendChild(composer);
    }
    if (reviewBar.parentElement !== dock || dock.firstElementChild !== reviewBar) {
      dock.insertBefore(reviewBar, composer);
    }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', placeReviewBar);
  } else {
    placeReviewBar();
  }
  setTimeout(placeReviewBar, 150);
})();

/* Set Department (#taskDept) default to General instead of Data Processing */
(function setDefaultDepartmentGeneral() {
  const applyGeneralDefault = () => {
    const deptSel = document.getElementById('taskDept');
    if (!deptSel) return;

    let generalOpt = Array.from(deptSel.options || []).find((o) =>
      /^general$/i.test((o.textContent || '').trim()) || /^(general|gen)$/i.test((o.value || '').trim())
    );

    if (!generalOpt) {
      generalOpt = document.createElement('option');
      generalOpt.value = 'general';
      generalOpt.textContent = 'General';
      deptSel.insertBefore(generalOpt, deptSel.firstChild);
    }

    deptSel.value = generalOpt.value;
    deptSel.selectedIndex = Array.from(deptSel.options).indexOf(generalOpt);
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', applyGeneralDefault);
  } else {
    applyGeneralDefault();
  }
  setTimeout(applyGeneralDefault, 100);
  setTimeout(applyGeneralDefault, 400);
})();

/* Cap preview height and render document tables cleanly inside previewStage */
(function enhanceDocumentTablePreview() {
  const origRenderPlain = window.renderPlainOrMarkdownToHtml;
  const origRenderBlocks = window.renderBlocksToHtml;

  window.renderPlainOrMarkdownToHtml = function patchedRenderPlain(text) {
    const lines = String(text || '').split(/\r?\n/);
    const blocks = [];
    let tableBuffer = [];

    const flushTable = () => {
      if (tableBuffer.length >= 2) {
        blocks.push({ type: 'table', rows: tableBuffer });
      } else if (tableBuffer.length === 1) {
        blocks.push({ type: 'p', text: tableBuffer[0].join(' - ') });
      }
      tableBuffer = [];
    };

    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line) {
        flushTable();
        continue;
      }

      if (line.includes('|')) {
        const cells = line.split('|').map(c => c.trim()).filter((_, idx, arr) => !(idx === 0 && _ === '') && !(idx === arr.length - 1 && _ === ''));
        if (cells.length && cells.every(c => /^:?-{2,}:?$/.test(c))) continue;
        if (cells.length >= 2) {
          tableBuffer.push(cells);
          continue;
        }
      }

      if (line.includes('\t')) {
        const tCells = line.split('\t').map(c => c.trim()).filter(Boolean);
        if (tCells.length >= 2) {
          tableBuffer.push(tCells);
          continue;
        }
      }

      const scaleMatch = line.match(/^(Dislike .+|Like .+|Neither .+|Strongly .+|Somewhat .+|Not at all .+)\s+(\d{1,2})$/i);
      if (scaleMatch) {
        tableBuffer.push([scaleMatch[1].trim(), scaleMatch[2].trim()]);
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
      } else {
        blocks.push({ type: 'p', text: line });
      }
    }
    flushTable();

    if (typeof origRenderBlocks === 'function') {
      return origRenderBlocks(blocks);
    }
    return typeof origRenderPlain === 'function' ? origRenderPlain(text) : '';
  };

  const origUpdatePreview = window.updateFilePreview;
  if (typeof origUpdatePreview === 'function') {
    window.updateFilePreview = async function patchedUpdatePreview(data, finalText) {
      await origUpdatePreview(data, finalText);
      const previewStage = document.getElementById('previewStage');
      if (!previewStage || previewStage.classList.contains('is-placeholder')) return;
      if (!previewStage.querySelector('table') && currentPreviewText) {
        const rebuilt = window.renderPlainOrMarkdownToHtml(currentPreviewText);
        if (rebuilt && rebuilt.includes('<table')) {
          currentPreviewHtml = rebuilt;
          previewStage.innerHTML = rebuilt;
        }
      }
    };
  }
})();

/* Enforce strict preview table & document rendering */
(function enforcePreviewRendering() {
  function extractRowsFromLines(text) {
    const lines = String(text || '').split(/\r?\n/);
    const out = [];
    let buf = [];

    const flush = () => {
      if (buf.length >= 2) {
        const colCount = Math.max(...buf.map(r => r.length));
        const normalized = buf.map(r => {
          const copy = r.slice(0, colCount);
          while (copy.length < colCount) copy.push('');
          return copy;
        });
        out.push({ kind: 'table', rows: normalized });
      } else if (buf.length === 1) {
        out.push({ kind: 'line', text: buf[0].join('  ') });
      }
      buf = [];
    };

    for (const raw of lines) {
      const line = raw.replace(/\u00a0/g, ' ').trim();
      if (!line) {
        flush();
        continue;
      }

      if (line.includes('|')) {
        const parts = line.split('|').map(s => s.trim()).filter((_, i, arr) => !((i === 0 || i === arr.length - 1) && _ === ''));
        if (parts.length && parts.every(p => /^:?-{2,}:?$/.test(p))) continue;
        if (parts.length >= 2) {
          buf.push(parts);
          continue;
        }
      }

      if (line.includes('\t')) {
        const parts = line.split('\t').map(s => s.trim()).filter(Boolean);
        if (parts.length >= 2) {
          buf.push(parts);
          continue;
        }
      }

      const scaleLine = line.match(/^(.+?)\s{2,}(\d{1,3})$/) || line.match(/^(Dislike .+|Like .+|Neither .+|Strongly .+|Somewhat .+|Not at all .+)\s+(\d{1,3})$/i);
      if (scaleLine) {
        buf.push([scaleLine[1].trim(), scaleLine[2].trim()]);
        continue;
      }

      flush();
      out.push({ kind: 'line', text: line });
    }
    flush();
    return out;
  }

  function buildPreviewHtml(text) {
    const items = extractRowsFromLines(text);
    if (!items.length) return '<p>(Empty document preview)</p>';
    const html = ['<div class="doc-render">'];
    for (const item of items) {
      if (item.kind === 'table') {
        html.push('<div class="doc-table-wrap"><table><thead><tr>');
        item.rows[0].forEach(h => html.push(`<th>${escapeHtml(h)}</th>`));
        html.push('</tr></thead><tbody>');
        item.rows.slice(1).forEach(row => {
          html.push('<tr>');
          row.forEach(cell => html.push(`<td>${escapeHtml(cell)}</td>`));
          html.push('</tr>');
        });
        html.push('</tbody></table></div>');
      } else {
        html.push(`<p>${formatInlineRichText(item.text)}</p>`);
      }
    }
    html.push('</div>');
    return html.join('');
  }

  const origUpdate = window.updateFilePreview;
  if (typeof origUpdate === 'function') {
    window.updateFilePreview = async function strictUpdateFilePreview(data, finalText) {
      await origUpdate(data, finalText);
      const card = document.getElementById('previewCard');
      const stage = document.getElementById('previewStage');
      if (!card || !stage || card.style.display === 'none') return;

      stage.classList.remove('is-placeholder');
      let sourceText = (typeof currentPreviewText === 'string' && currentPreviewText.trim()) ? currentPreviewText : '';
      if (!sourceText && data) {
        if (typeof data.preview === 'string') sourceText = data.preview;
        else if (Array.isArray(data.files) && data.files.length) sourceText = formatInspectedFilesPreview(data.files);
      }
      if (!sourceText) sourceText = finalText || '';

      currentPreviewText = sourceText;
      currentPreviewHtml = buildPreviewHtml(sourceText);
      stage.innerHTML = currentPreviewHtml;
      stage.scrollTop = 0;
    };
  }

  const origOpenModal = window.openPreviewModal;
  if (typeof origOpenModal === 'function') {
    window.openPreviewModal = function strictOpenPreviewModal() {
      origOpenModal();
      const modalStage = document.getElementById('modalStage');
      if (modalStage && currentPreviewText) {
        modalStage.innerHTML = buildPreviewHtml(currentPreviewText);
        modalStage.scrollTop = 0;
      }
    };
  }
})();

/* Reset welcome state cleanly so File Preview and Copy stay hidden on load */
(function enforceCleanWelcomeOnLoad() {
  const resetWelcome = () => {
    const streamArea = document.querySelector('.stream-area');
    const isWelcome = Boolean(streamArea && streamArea.classList.contains('is-welcome'));
    if (!isWelcome) return;

    const previewCard = document.getElementById('previewCard');
    const copyBtn = document.getElementById('copyBtn');
    const reviewBar = document.getElementById('reviewBar');
    const jsonDetails = document.getElementById('rawJsonDetails');
    const thinkingBlock = document.getElementById('thinkingBlock');

    if (previewCard) previewCard.style.setProperty('display', 'none', 'important');
    if (copyBtn) copyBtn.style.setProperty('display', 'none', 'important');
    if (reviewBar) reviewBar.style.setProperty('display', 'none', 'important');
    if (jsonDetails) jsonDetails.style.setProperty('display', 'none', 'important');
    if (thinkingBlock) thinkingBlock.style.setProperty('display', 'none', 'important');

    const deptSel = document.getElementById('taskDept');
    if (deptSel) {
      const genOpt = Array.from(deptSel.options || []).find((o) =>
        /^general$/i.test((o.textContent || '').trim()) || /^(general|gen)$/i.test((o.value || '').trim())
      );
      if (genOpt) {
        deptSel.value = genOpt.value;
        deptSel.selectedIndex = Array.from(deptSel.options).indexOf(genOpt);
      }
    }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', resetWelcome);
  } else {
    resetWelcome();
  }
  setTimeout(resetWelcome, 120);
  setTimeout(resetWelcome, 500);
})();

/* Restore reliable file attachment and non-destructive review bar positioning */
(function restoreFileAttachmentAndControls() {
  function ensureFilePickerWorks() {
    const addBtn = document.querySelector('.add-file-btn, [for="taskFilePicker"]');
    const picker = document.getElementById('taskFilePicker');
    if (picker) {
      picker.disabled = false;
      picker.style.pointerEvents = 'auto';
      if (!picker.dataset.boundCleanChange) {
        picker.dataset.boundCleanChange = '1';
        picker.addEventListener('change', (e) => {
          if (e.target && e.target.files && e.target.files.length && typeof handleFilesAdded === 'function') {
            handleFilesAdded(e.target.files);
          }
        });
      }
    }
    if (addBtn && picker && !addBtn.dataset.boundCleanTrigger) {
      addBtn.dataset.boundCleanTrigger = '1';
      addBtn.addEventListener('click', (e) => {
        if (addBtn.tagName !== 'LABEL') {
          e.preventDefault();
          picker.click();
        }
      });
    }
  }

  function keepReviewAboveWithoutMovingComposer() {
    const reviewBar = document.getElementById('reviewBar');
    const composer = document.querySelector('.deck-card--composer');
    if (!reviewBar || !composer) return;
    const rect = composer.getBoundingClientRect();
    const isVisible = Boolean(reviewBar.offsetParent !== null || getComputedStyle(reviewBar).display !== 'none');
    if (!isVisible) return;
    const bottomPx = Math.max(135, Math.round(window.innerHeight - rect.top + 10));
    reviewBar.style.setProperty('position', 'fixed', 'important');
    reviewBar.style.setProperty('bottom', bottomPx + 'px', 'important');
    reviewBar.style.setProperty('left', rect.left + 'px', 'important');
    reviewBar.style.setProperty('width', rect.width + 'px', 'important');
    reviewBar.style.setProperty('max-width', rect.width + 'px', 'important');
    reviewBar.style.setProperty('z-index', '46', 'important');
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => {
      ensureFilePickerWorks();
      keepReviewAboveWithoutMovingComposer();
    });
  } else {
    ensureFilePickerWorks();
    keepReviewAboveWithoutMovingComposer();
  }
  window.addEventListener('resize', keepReviewAboveWithoutMovingComposer);
  setInterval(keepReviewAboveWithoutMovingComposer, 300);
})();

/* === CLEAN WORKING RUNTIME PATCH === */
(function initCleanBrillioRuntime() {
  function setDepartmentDefaultGeneral() {
    const deptSel = document.getElementById('taskDept');
    if (!deptSel) return;
    let genOpt = Array.from(deptSel.options || []).find((o) =>
      /^general$/i.test((o.textContent || '').trim()) || /^(general|gen)$/i.test((o.value || '').trim())
    );
    if (!genOpt) {
      genOpt = document.createElement('option');
      genOpt.value = 'general';
      genOpt.textContent = 'General';
      deptSel.insertBefore(genOpt, deptSel.firstChild);
    }
    deptSel.value = genOpt.value;
    deptSel.selectedIndex = Array.from(deptSel.options).indexOf(genOpt);
  }

  function wireFileAttachment() {
    const picker = document.getElementById('taskFilePicker');
    const addBtn = document.querySelector('.add-file-btn');
    if (picker) {
      picker.disabled = false;
      picker.style.pointerEvents = 'auto';
      if (!picker.dataset.wiredChange) {
        picker.dataset.wiredChange = '1';
        picker.addEventListener('change', (e) => {
          if (e.target && e.target.files && e.target.files.length && typeof handleFilesAdded === 'function') {
            handleFilesAdded(e.target.files);
          }
        });
      }
    }
    if (addBtn && picker && !addBtn.dataset.wiredClick) {
      addBtn.dataset.wiredClick = '1';
      addBtn.addEventListener('click', (e) => {
        if (addBtn.tagName !== 'LABEL') {
          e.preventDefault();
          picker.click();
        }
      });
    }
  }

  function wirePromptAndSend() {
    const promptEl = document.getElementById('taskPrompt');
    const runBtn = document.getElementById('runTaskBtn');
    const wrap = promptEl ? promptEl.closest('.composer-prompt-wrap') : null;

    if (promptEl) {
      promptEl.disabled = false;
      promptEl.readOnly = false;
      promptEl.style.pointerEvents = 'auto';
      if (!promptEl.dataset.wiredInput) {
        promptEl.dataset.wiredInput = '1';
        const expand = () => {
          if (wrap) wrap.classList.add('is-expanded');
          if (typeof autoResizePrompt === 'function') autoResizePrompt(promptEl);
        };
        promptEl.addEventListener('focus', expand);
        promptEl.addEventListener('click', expand);
        promptEl.addEventListener('input', () => {
          expand();
          if (typeof companionAutoState !== 'undefined' && companionAutoState !== 'thinking' && companionAutoState !== 'generating') {
            if (typeof setCompanionState === 'function') setCompanionState('usertyping');
            clearTimeout(window.__cleanTypingTimer);
            window.__cleanTypingTimer = setTimeout(() => {
              if (companionAutoState === 'usertyping' && typeof setCompanionState === 'function') {
                setCompanionState('idle');
              }
            }, 900);
          }
        });
        promptEl.addEventListener('keydown', (e) => {
          if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
            e.preventDefault();
            if (runBtn && !runBtn.disabled && typeof executeTask === 'function') executeTask();
          }
        });
      }
    }

    if (runBtn) {
      runBtn.disabled = false;
      runBtn.style.pointerEvents = 'auto';
      if (!runBtn.dataset.wiredRun) {
        runBtn.dataset.wiredRun = '1';
        runBtn.addEventListener('click', (e) => {
          e.preventDefault();
          e.stopPropagation();
          if (runBtn.disabled) return;
          if (typeof executeTask === 'function') executeTask();
        });
      }
    }
  }

  function wireRightTaskToggle() {
    const taskCard = document.querySelector('.deck-card--tasks');
    const taskList = document.getElementById('specificTaskList');
    const arrowBtn = document.getElementById('specificTaskToggle');
    if (!taskCard || !taskList) return;

    const toggleOpen = (e) => {
      if (e && e.target && e.target.closest('#specificTaskList li[data-skill]')) return;
      if (e) {
        e.preventDefault();
        e.stopPropagation();
      }
      const nextOpen = !taskList.classList.contains('is-open');
      taskList.classList.toggle('is-open', nextOpen);
      taskCard.classList.toggle('is-expanded', nextOpen);
      if (arrowBtn) {
        arrowBtn.classList.toggle('is-open', nextOpen);
        arrowBtn.setAttribute('aria-expanded', String(nextOpen));
      }
    };

    if (!taskCard.dataset.wiredCardToggle) {
      taskCard.dataset.wiredCardToggle = '1';
      taskCard.addEventListener('click', toggleOpen);
    }
    if (arrowBtn && !arrowBtn.dataset.wiredArrowToggle) {
      arrowBtn.dataset.wiredArrowToggle = '1';
      arrowBtn.addEventListener('click', toggleOpen);
    }
  }

  function ensureWelcomeVisibleOnFreshLoad() {
    const histEl = document.getElementById('conversationHistory');
    const hasHistory = Boolean(histEl && histEl.children.length > 0);
    if (hasHistory) return;

    const panel = document.getElementById('outputPanel');
    const answerBox = document.getElementById('answerBox');
    const previewCard = document.getElementById('previewCard');
    const copyBtn = document.getElementById('copyBtn');
    const reviewBar = document.getElementById('reviewBar');
    const jsonDetails = document.getElementById('rawJsonDetails');
    const thinkingBlock = document.getElementById('thinkingBlock');

    if (typeof setWelcomeMode === 'function') setWelcomeMode(true);
    if (panel) panel.style.display = 'flex';
    if (answerBox && (!answerBox.textContent || !answerBox.textContent.trim())) {
      answerBox.textContent = 'Welcome! What file or task would you like to work on first?';
    }
    if (previewCard) previewCard.style.display = 'none';
    if (copyBtn) copyBtn.style.display = 'none';
    if (reviewBar) reviewBar.style.display = 'none';
    if (jsonDetails) jsonDetails.style.display = 'none';
    if (thinkingBlock) thinkingBlock.style.display = 'none';
  }

  function runAll() {
    wireFileAttachment();
    wirePromptAndSend();
    wireRightTaskToggle();
    setDepartmentDefaultGeneral();
    ensureWelcomeVisibleOnFreshLoad();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', runAll);
  } else {
    runAll();
  }
  setTimeout(runAll, 150);
})();

/* Hide File Preview card unless a real artifact or inspected file result exists */
(function guardPreviewVisibility() {
  function hidePreviewCard() {
    const card = document.getElementById('previewCard');
    const stage = document.getElementById('previewStage');
    const nameEl = document.getElementById('previewFileName');
    const dlLink = document.getElementById('downloadLink');
    if (card) card.style.setProperty('display', 'none', 'important');
    if (stage) {
      stage.innerHTML = '';
      stage.classList.remove('is-placeholder');
    }
    if (nameEl) nameEl.textContent = 'File name';
    if (dlLink) dlLink.style.display = 'none';
    if (typeof currentPreviewText !== 'undefined') currentPreviewText = '';
    if (typeof currentPreviewHtml !== 'undefined') currentPreviewHtml = '';
  }

  const origUpdatePreview = window.updateFilePreview;
  window.updateFilePreview = async function guardedUpdateFilePreview(data, finalText) {
    const hasArtifact = Boolean(data && (data.artifact_file || data.download_url));
    const hasInspected = Boolean(data && Array.isArray(data.files) && data.files.length > 0);
    if (!hasArtifact && !hasInspected) {
      hidePreviewCard();
      return;
    }
    if (typeof origUpdatePreview === 'function') {
      await origUpdatePreview(data, finalText);
    }
    const card = document.getElementById('previewCard');
    if (card) card.style.setProperty('display', 'flex', 'important');
  };

  const origStop = window.stopCurrentTask;
  if (typeof origStop === 'function') {
    window.stopCurrentTask = function guardedStopCurrentTask() {
      origStop();
      hidePreviewCard();
    };
  }

  function attachStopCleanup() {
    const btn = document.getElementById('runTaskBtn');
    if (!btn || btn.dataset.boundPreviewHide) return;
    btn.dataset.boundPreviewHide = '1';
    btn.addEventListener('click', () => {
      if (btn.classList.contains('is-stopping')) {
        setTimeout(hidePreviewCard, 0);
      }
    }, true);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => {
      hidePreviewCard();
      attachStopCleanup();
    });
  } else {
    hidePreviewCard();
    attachStopCleanup();
  }
})();

/* Prevent accidental immediate stop on Enter or Send click */
(function fixAccidentalImmediateStop() {
  window.__taskStartTimestamp = window.__taskStartTimestamp || 0;

  const origStop = window.stopCurrentTask;
  window.stopCurrentTask = function safeStopCurrentTask(forceStop = false) {
    const elapsed = Date.now() - (window.__taskStartTimestamp || 0);
    if (!forceStop && elapsed < 350) {
      return;
    }
    if (typeof origStop === 'function') {
      origStop();
    } else if (window.__activeTaskController) {
      window.__activeTaskController.abort();
      window.__activeTaskController = null;
    }
  };

  const origExecute = window.executeTask;
  if (typeof origExecute === 'function' && !origExecute.__wrappedNoAutoStop) {
    window.executeTask = async function guardedExecuteTask() {
      const btn = document.getElementById('runTaskBtn');
      const hasActive = Boolean(
        window.__activeTaskController &&
        (!window.__activeTaskController.signal || !window.__activeTaskController.signal.aborted)
      );

      if (hasActive) {
        const elapsed = Date.now() - (window.__taskStartTimestamp || 0);
        if (elapsed < 350) {
          return;
        }
        if (btn && btn.classList.contains('is-stopping')) {
          window.stopCurrentTask(true);
          if (typeof setSendButtonStopping === 'function') setSendButtonStopping(false);
          return;
        }
      }

      window.__activeTaskController = null;
      window.__taskStartTimestamp = Date.now();
      return await origExecute.apply(this, arguments);
    };
    window.executeTask.__wrappedNoAutoStop = true;
  }
})();

/* Format maximized modal tables and keep preview hidden during active streaming */
(function fixModalTablesAndStreamingPreview() {
  function parsePreviewIntoHtml(rawText) {
    const lines = String(rawText || '').split(/\r?\n/);
    const chunks = [];
    let rows = [];

    const flushRows = () => {
      if (rows.length >= 2) {
        const cols = Math.max(...rows.map(r => r.length));
        const norm = rows.map(r => {
          const c = r.slice(0, cols);
          while (c.length < cols) c.push('');
          return c;
        });
        chunks.push(
          '<div class="doc-table-wrap"><table><thead><tr>' +
          norm[0].map(h => `<th>${escapeHtml(h)}</th>`).join('') +
          '</tr></thead><tbody>' +
          norm.slice(1).map(r => '<tr>' + r.map(cell => `<td>${escapeHtml(cell)}</td>`).join('') + '</tr>').join('') +
          '</tbody></table></div>'
        );
      } else if (rows.length === 1) {
        chunks.push(`<p>${formatInlineRichText(rows[0].join(' - '))}</p>`);
      }
      rows = [];
    };

    for (const raw of lines) {
      const line = raw.replace(/\u00a0/g, ' ').trim();
      if (!line) {
        flushRows();
        continue;
      }

      if (line.includes('|')) {
        const parts = line.split('|').map(s => s.trim()).filter((_, i, arr) => !((i === 0 || i === arr.length - 1) && _ === ''));
        if (parts.length && parts.every(p => /^:?-{2,}:?$/.test(p))) continue;
        if (parts.length >= 2) {
          rows.push(parts);
          continue;
        }
      }

      if (line.includes('\t')) {
        const parts = line.split('\t').map(s => s.trim()).filter(Boolean);
        if (parts.length >= 2) {
          rows.push(parts);
          continue;
        }
      }

      const trailingNum = line.match(/^(.+?)\s+(\d{1,2})$/);
      if (trailingNum && trailingNum[1].trim().length >= 3) {
        rows.push([trailingNum[1].trim(), trailingNum[2].trim()]);
        continue;
      }

      flushRows();
      if (/^(Q\d+\s+SHOWCARD|SHOWCARD\s*\(\+\)|PROJECT|ROUND\s+\d+)$/i.test(line)) {
        chunks.push(`<h3>${escapeHtml(line)}</h3>`);
      } else {
        chunks.push(`<p>${formatInlineRichText(line)}</p>`);
      }
    }
    flushRows();

    return `<div class="doc-render">${chunks.join('')}</div>`;
  }

  function isStreamActive() {
    const btn = document.getElementById('runTaskBtn');
    const statusEl = document.getElementById('thinkingStatus');
    const runningByBtn = Boolean(btn && btn.classList.contains('is-stopping'));
    const runningByCtrl = Boolean(window.__activeTaskController);
    const runningByStatus = Boolean(statusEl && /running/i.test(statusEl.textContent || ''));
    return runningByBtn || runningByCtrl || runningByStatus;
  }

  function hidePreviewWhileGenerating() {
    if (!isStreamActive()) return;
    const card = document.getElementById('previewCard');
    if (card) {
      card.style.setProperty('display', 'none', 'important');
    }
  }

  const origUpdatePreview = window.updateFilePreview;
  if (typeof origUpdatePreview === 'function') {
    window.updateFilePreview = async function guardedStreamingPreview(data, finalText) {
      if (isStreamActive()) {
        hidePreviewWhileGenerating();
        return;
      }
      await origUpdatePreview(data, finalText);
      const stage = document.getElementById('previewStage');
      if (stage && currentPreviewText) {
        stage.classList.remove('is-placeholder');
        currentPreviewHtml = parsePreviewIntoHtml(currentPreviewText);
        stage.innerHTML = currentPreviewHtml;
      }
    };
  }

  const origOpenModal = window.openPreviewModal;
  if (typeof origOpenModal === 'function') {
    window.openPreviewModal = function formattedOpenPreviewModal() {
      origOpenModal();
      const modalStage = document.getElementById('modalStage');
      if (!modalStage) return;
      const raw = (typeof currentPreviewText === 'string' && currentPreviewText.trim())
        ? currentPreviewText
        : (modalStage.innerText || modalStage.textContent || '');
      if (raw.trim()) {
        modalStage.innerHTML = parsePreviewIntoHtml(raw);
      }
    };
  }
})();

/* Show generated file preview after task completion while keeping it hidden during active streaming */
(function syncPreviewAfterGeneration() {
  function isActivelyStreaming() {
    const btn = document.getElementById('runTaskBtn');
    const statusEl = document.getElementById('thinkingStatus');
    const byBtn = Boolean(btn && btn.classList.contains('is-stopping'));
    const byCtrl = Boolean(window.__activeTaskController);
    const byStatus = Boolean(statusEl && /\(Running/i.test((statusEl.textContent || '').trim()));
    return byBtn || byCtrl || byStatus;
  }

  function extractArtifactFileName(data, fallbackText) {
    if (data && typeof data === 'object') {
      const direct = data.artifact_file || data.output_file || data.docx_path || data.pdf_path || data.file_name || '';
      if (typeof direct === 'string' && direct.trim()) {
        const cleaned = direct.trim().replace(/\\/g, '/').split('/').pop();
        if (cleaned) return cleaned;
      }
      if (typeof data.download_url === 'string' && data.download_url.trim()) {
        const part = decodeURIComponent(data.download_url.trim().split('/').pop() || '');
        if (part) return part;
      }
      if (data.artifacts && typeof data.artifacts === 'object') {
        for (const v of Object.values(data.artifacts)) {
          if (typeof v === 'string' && /\.(docx|pdf|xlsx|csv|md|json|txt)$/i.test(v)) {
            return v.trim().replace(/\\/g, '/').split('/').pop();
          }
        }
      }
    }

    const hay = [
      fallbackText || '',
      document.getElementById('answerBox')?.innerText || '',
      document.getElementById('rawJson')?.textContent || '',
    ].join('\n');

    const match = hay.match(/(?:storage[\\/]+outputs[\\/]+|Editable DOCX:\s*|Printable PDF:\s*)([^\r\n]+\.(?:docx|pdf|xlsx|csv|md|json))/i);
    if (match && match[1]) {
      return match[1].trim().replace(/\\/g, '/').split('/').pop();
    }
    return '';
  }

  function formatPreviewHtml(rawText) {
    const lines = String(rawText || '').split(/\r?\n/);
    const chunks = [];
    let rows = [];

    const flushRows = () => {
      if (rows.length >= 2) {
        const cols = Math.max(...rows.map(r => r.length));
        const norm = rows.map(r => {
          const c = r.slice(0, cols);
          while (c.length < cols) c.push('');
          return c;
        });
        chunks.push(
          '<div class="doc-table-wrap"><table><thead><tr>' +
          norm[0].map(h => `<th>${escapeHtml(h)}</th>`).join('') +
          '</tr></thead><tbody>' +
          norm.slice(1).map(r => '<tr>' + r.map(cell => `<td>${escapeHtml(cell)}</td>`).join('') + '</tr>').join('') +
          '</tbody></table></div>'
        );
      } else if (rows.length === 1) {
        chunks.push(`<p>${formatInlineRichText(rows[0].join(' - '))}</p>`);
      }
      rows = [];
    };

    for (const raw of lines) {
      const line = raw.replace(/\u00a0/g, ' ').trim();
      if (!line) {
        flushRows();
        continue;
      }
      if (line.includes('|')) {
        const parts = line.split('|').map(s => s.trim()).filter((_, i, arr) => !((i === 0 || i === arr.length - 1) && _ === ''));
        if (parts.length && parts.every(p => /^:?-{2,}:?$/.test(p))) continue;
        if (parts.length >= 2) {
          rows.push(parts);
          continue;
        }
      }
      if (line.includes('\t')) {
        const parts = line.split('\t').map(s => s.trim()).filter(Boolean);
        if (parts.length >= 2) {
          rows.push(parts);
          continue;
        }
      }
      const trailingNum = line.match(/^(.+?)\s+(\d{1,2})$/);
      if (trailingNum && trailingNum[1].trim().length >= 3) {
        rows.push([trailingNum[1].trim(), trailingNum[2].trim()]);
        continue;
      }
      flushRows();
      if (/^(Q\d+\s+SHOWCARD|SHOWCARD\s*\(\+\)|PROJECT|ROUND\s+\d+)$/i.test(line)) {
        chunks.push(`<h3>${escapeHtml(line)}</h3>`);
      } else {
        chunks.push(`<p>${formatInlineRichText(line)}</p>`);
      }
    }
    flushRows();
    return `<div class="doc-render">${chunks.join('')}</div>`;
  }

  async function revealGeneratedPreview(data, fallbackText) {
    if (isActivelyStreaming()) return;
    const card = document.getElementById('previewCard');
    const nameEl = document.getElementById('previewFileName');
    const stage = document.getElementById('previewStage');
    const dlLink = document.getElementById('downloadLink');
    if (!card || !nameEl || !stage) return;

    const fileName = extractArtifactFileName(data, fallbackText);
    const hasFiles = Boolean(data && Array.isArray(data.files) && data.files.length > 0);
    if (!fileName && !hasFiles) return;

    const displayName = fileName || data.files.map(f => f.file_name || f.filename || 'File').join(', ');
    nameEl.textContent = displayName;
    card.style.setProperty('display', 'flex', 'important');
    stage.classList.remove('is-placeholder');

    if (dlLink && fileName) {
      dlLink.href = (data && data.download_url) ? data.download_url : `/tasks/download/${encodeURIComponent(fileName)}`;
      dlLink.style.display = 'inline-flex';
    }

    if (fileName) {
      try {
        const resp = await fetch(`/tasks/preview/${encodeURIComponent(fileName)}`);
        const payload = await resp.json();
        if (resp.ok) {
          currentPreviewText = payload.preview || fallbackText || '(No preview content)';
          currentPreviewHtml = (Array.isArray(payload.blocks) && payload.blocks.length && typeof renderBlocksToHtml === 'function')
            ? renderBlocksToHtml(payload.blocks)
            : formatPreviewHtml(currentPreviewText);
          stage.innerHTML = currentPreviewHtml;
          return;
        }
      } catch (_) {}
    }

    currentPreviewText = (hasFiles && typeof formatInspectedFilesPreview === 'function')
      ? formatInspectedFilesPreview(data.files)
      : (fallbackText || '');
    currentPreviewHtml = formatPreviewHtml(currentPreviewText);
    stage.innerHTML = currentPreviewHtml;
  }

  const origRenderResult = window.renderResult;
  if (typeof origRenderResult === 'function' && !origRenderResult.__wrappedPreviewSync) {
    window.renderResult = async function syncedRenderResult(title, answerText, data) {
      await origRenderResult.apply(this, arguments);
      await revealGeneratedPreview(data, answerText);
    };
    window.renderResult.__wrappedPreviewSync = true;
  }

  const origOpenModal = window.openPreviewModal;
  if (typeof origOpenModal === 'function' && !origOpenModal.__wrappedModalTables) {
    window.openPreviewModal = function syncedOpenPreviewModal() {
      origOpenModal.apply(this, arguments);
      const modalStage = document.getElementById('modalStage');
      if (!modalStage) return;
      const src = (typeof currentPreviewText === 'string' && currentPreviewText.trim())
        ? currentPreviewText
        : (modalStage.innerText || modalStage.textContent || '');
      if (src.trim()) {
        modalStage.innerHTML = formatPreviewHtml(src);
      }
    };
    window.openPreviewModal.__wrappedModalTables = true;
  }
})();

/* Strict rule: keep #previewCard hidden during generation and only show when a generated file exists */
(function enforceGeneratedArtifactPreviewOnly() {
  function isGeneratingNow() {
    const runBtn = document.getElementById('runTaskBtn');
    const thinkingStatus = document.getElementById('thinkingStatus');
    return Boolean(
      window.__activeTaskController ||
      (runBtn && runBtn.classList.contains('is-stopping')) ||
      (thinkingStatus && /\(Running/i.test((thinkingStatus.textContent || '').trim()))
    );
  }

  function forceHidePreview() {
    const card = document.getElementById('previewCard');
    const stage = document.getElementById('previewStage');
    const nameEl = document.getElementById('previewFileName');
    const dlLink = document.getElementById('downloadLink');
    if (card) card.style.setProperty('display', 'none', 'important');
    if (stage) {
      stage.innerHTML = '';
      stage.classList.remove('is-placeholder');
    }
    if (nameEl) nameEl.textContent = 'File name';
    if (dlLink) dlLink.style.display = 'none';
    if (typeof currentPreviewText !== 'undefined') currentPreviewText = '';
    if (typeof currentPreviewHtml !== 'undefined') currentPreviewHtml = '';
  }

  function getGeneratedFileName(data, fallbackText) {
    if (data && typeof data === 'object') {
      const direct = data.artifact_file || data.generated_file || data.output_file || '';
      if (typeof direct === 'string' && direct.trim()) {
        return direct.trim().replace(/\\/g, '/').split('/').pop();
      }
      if (typeof data.download_url === 'string' && data.download_url.trim()) {
        const part = decodeURIComponent(data.download_url.trim().split('/').pop() || '');
        if (part) return part;
      }
      if (data.artifacts && typeof data.artifacts === 'object') {
        for (const v of Object.values(data.artifacts)) {
          if (typeof v === 'string' && /\.(docx|pdf|xlsx|xls|csv|md|json|txt|pptx)$/i.test(v)) {
            return v.trim().replace(/\\/g, '/').split('/').pop();
          }
        }
      }
    }

    const hay = [
      fallbackText || '',
      document.getElementById('answerBox')?.innerText || '',
      document.getElementById('rawJson')?.textContent || '',
    ].join('\n');

    const match = hay.match(/(?:storage[\\/]+outputs[\\/]+|Editable DOCX:\s*|Printable PDF:\s*)([^\r\n]+\.(?:docx|pdf|xlsx|xls|csv|md|json|txt|pptx))/i);
    return (match && match[1]) ? match[1].trim().replace(/\\/g, '/').split('/').pop() : '';
  }

  window.updateFilePreview = async function strictGeneratedOnlyPreview(data, finalText) {
    if (isGeneratingNow()) {
      forceHidePreview();
      return;
    }
    const fileName = getGeneratedFileName(data, finalText);
    if (!fileName) {
      forceHidePreview();
      return;
    }

    const card = document.getElementById('previewCard');
    const nameEl = document.getElementById('previewFileName');
    const stage = document.getElementById('previewStage');
    const dlLink = document.getElementById('downloadLink');
    if (!card || !nameEl || !stage) return;

    nameEl.textContent = fileName;
    card.style.setProperty('display', 'flex', 'important');
    stage.classList.remove('is-placeholder');

    if (dlLink) {
      dlLink.href = (data && data.download_url) ? data.download_url : `/tasks/download/${encodeURIComponent(fileName)}`;
      dlLink.style.display = 'inline-flex';
    }

    try {
      const resp = await fetch(`/tasks/preview/${encodeURIComponent(fileName)}`);
      const payload = await resp.json();
      if (resp.ok) {
        currentPreviewText = payload.preview || fallbackText || '(No preview content)';
        currentPreviewHtml = (Array.isArray(payload.blocks) && payload.blocks.length && typeof renderBlocksToHtml === 'function')
          ? renderBlocksToHtml(payload.blocks)
          : (typeof renderPlainOrMarkdownToHtml === 'function' ? renderPlainOrMarkdownToHtml(currentPreviewText) : escapeHtml(currentPreviewText));
        stage.innerHTML = currentPreviewHtml;
        return;
      }
    } catch (_) {}

    currentPreviewText = fallbackText || '';
    currentPreviewHtml = typeof renderPlainOrMarkdownToHtml === 'function'
      ? renderPlainOrMarkdownToHtml(currentPreviewText)
      : escapeHtml(currentPreviewText);
    stage.innerHTML = currentPreviewHtml;
  };
})();
/* Strict streaming & artifact-only guard for #previewCard */
(function strictPreviewArtifactOnly() {
  window.__isStreamingTask = window.__isStreamingTask || false;

  function hideCard() {
    const card = document.getElementById('previewCard');
    const stage = document.getElementById('previewStage');
    const nameEl = document.getElementById('previewFileName');
    const dl = document.getElementById('downloadLink');
    if (card) card.style.setProperty('display', 'none', 'important');
    if (stage) {
      stage.innerHTML = '';
      stage.classList.remove('is-placeholder');
    }
    if (nameEl) nameEl.textContent = 'File name';
    if (dl) {
      dl.style.display = 'none';
      dl.removeAttribute('href');
    }
    if (typeof currentPreviewText !== 'undefined') currentPreviewText = '';
    if (typeof currentPreviewHtml !== 'undefined') currentPreviewHtml = '';
  }

  function getArtifactInfo(data) {
    if (!data || typeof data !== 'object') return null;
    const rawFile = typeof data.artifact_file === 'string' ? data.artifact_file.trim() : '';
    const rawUrl = typeof data.download_url === 'string' ? data.download_url.trim() : '';
    if (!rawFile && !rawUrl) return null;
    const fileName = rawFile
      ? rawFile.replace(/\\/g, '/').split('/').pop()
      : decodeURIComponent(rawUrl.split('/').pop() || '');
    if (!fileName) return null;
    return {
      fileName,
      downloadUrl: rawUrl || `/tasks/download/${encodeURIComponent(fileName)}`,
    };
  }

  // Wrap fetch to track active /tasks/execute/stream requests deterministically
  if (typeof window.fetch === 'function' && !window.fetch.__wrappedStreamFlag) {
    const origFetch = window.fetch.bind(window);
    window.fetch = async function trackedFetch(input, init) {
      const url = typeof input === 'string' ? input : (input && input.url) || '';
      const isStreamReq = url.includes('/tasks/execute/stream');
      if (isStreamReq) {
        window.__isStreamingTask = true;
        hideCard();
      }
      try {
        return await origFetch(input, init);
      } finally {
        if (isStreamReq) {
          window.__isStreamingTask = false;
        }
      }
    };
    window.fetch.__wrappedStreamFlag = true;
  }

  window.updateFilePreview = async function strictArtifactOnlyUpdateFilePreview(data, finalText) {
    if (window.__isStreamingTask || window.__activeTaskController) {
      hideCard();
      return;
    }
    const art = getArtifactInfo(data);
    if (!art) {
      hideCard();
      return;
    }

    const card = document.getElementById('previewCard');
    const nameEl = document.getElementById('previewFileName');
    const stage = document.getElementById('previewStage');
    const dl = document.getElementById('downloadLink');
    if (!card || !nameEl || !stage) return;

    nameEl.textContent = art.fileName;
    if (dl) {
      dl.href = art.downloadUrl;
      dl.style.display = 'inline-flex';
    }
    card.style.setProperty('display', 'flex', 'important');
    stage.classList.remove('is-placeholder');

    try {
      const resp = await fetch(`/tasks/preview/${encodeURIComponent(art.fileName)}`);
      const payload = await resp.json();
      if (resp.ok) {
        currentPreviewText = payload.preview || finalText || '';
        currentPreviewHtml = (Array.isArray(payload.blocks) && payload.blocks.length && typeof renderBlocksToHtml === 'function')
          ? renderBlocksToHtml(payload.blocks)
          : (typeof renderPlainOrMarkdownToHtml === 'function' ? renderPlainOrMarkdownToHtml(currentPreviewText) : escapeHtml(currentPreviewText));
        stage.innerHTML = currentPreviewHtml;
        return;
      }
    } catch (_) {}

    currentPreviewText = finalText || '';
    currentPreviewHtml = typeof renderPlainOrMarkdownToHtml === 'function'
      ? renderPlainOrMarkdownToHtml(currentPreviewText)
      : escapeHtml(currentPreviewText);
    stage.innerHTML = currentPreviewHtml;
  };

  document.addEventListener('DOMContentLoaded', hideCard);
  hideCard();
})();
/* Standalone non-delegating updateFilePreview: hidden while streaming; visible only when a generated file exists */
(function installStandalonePreviewHandler() {
  window.__isStreamingTask = window.__isStreamingTask || false;

  function hidePreviewCardNow() {
    const card = document.getElementById('previewCard');
    const stage = document.getElementById('previewStage');
    const nameEl = document.getElementById('previewFileName');
    const dl = document.getElementById('downloadLink');
    if (card) card.style.setProperty('display', 'none', 'important');
    if (stage) {
      stage.innerHTML = '';
      stage.classList.remove('is-placeholder');
    }
    if (nameEl) nameEl.textContent = 'File name';
    if (dl) {
      dl.style.display = 'none';
      dl.removeAttribute('href');
    }
    if (typeof currentPreviewText !== 'undefined') currentPreviewText = '';
    if (typeof currentPreviewHtml !== 'undefined') currentPreviewHtml = '';
  }

  function extractGeneratedFile(data) {
    if (!data || typeof data !== 'object') return null;
    const artFile = typeof data.artifact_file === 'string' ? data.artifact_file.trim() : '';
    const dlUrl = typeof data.download_url === 'string' ? data.download_url.trim() : '';
    if (!artFile && !dlUrl) return null;
    const fileName = artFile
      ? artFile.replace(/\\/g, '/').split('/').pop()
      : decodeURIComponent(dlUrl.split('/').pop() || '');
    if (!fileName) return null;
    return {
      fileName,
      downloadUrl: dlUrl || `/tasks/download/${encodeURIComponent(fileName)}`,
    };
  }

  if (typeof window.fetch === 'function' && !window.fetch.__brillioStreamTracked) {
    const baseFetch = window.fetch.bind(window);
    window.fetch = async function brillioTrackedFetch(input, init) {
      const url = typeof input === 'string' ? input : (input && input.url) || '';
      const isStream = url.includes('/tasks/execute/stream');
      if (isStream) {
        window.__isStreamingTask = true;
        hidePreviewCardNow();
      }
      try {
        return await baseFetch(input, init);
      } finally {
        if (isStream) {
          window.__isStreamingTask = false;
        }
      }
    };
    window.fetch.__brillioStreamTracked = true;
  }

  window.updateFilePreview = async function standaloneUpdateFilePreview(data, finalText) {
    const btn = document.getElementById('runTaskBtn');
    const isBusy = Boolean(
      window.__isStreamingTask ||
      window.__activeTaskController ||
      (btn && btn.classList.contains('is-stopping'))
    );
    if (isBusy) {
      hidePreviewCardNow();
      return;
    }

    const generated = extractGeneratedFile(data);
    if (!generated) {
      hidePreviewCardNow();
      return;
    }

    const card = document.getElementById('previewCard');
    const stage = document.getElementById('previewStage');
    const nameEl = document.getElementById('previewFileName');
    const dl = document.getElementById('downloadLink');
    if (!card || !stage || !nameEl) return;

    nameEl.textContent = generated.fileName;
    if (dl) {
      dl.href = generated.downloadUrl;
      dl.style.display = 'inline-flex';
    }
    card.style.setProperty('display', 'flex', 'important');
    stage.classList.remove('is-placeholder');

    try {
      const resp = await fetch(`/tasks/preview/${encodeURIComponent(generated.fileName)}`);
      const payload = await resp.json();
      if (resp.ok) {
        currentPreviewText = payload.preview || finalText || '';
        currentPreviewHtml = (Array.isArray(payload.blocks) && payload.blocks.length && typeof renderBlocksToHtml === 'function')
          ? renderBlocksToHtml(payload.blocks)
          : (typeof renderPlainOrMarkdownToHtml === 'function' ? renderPlainOrMarkdownToHtml(currentPreviewText) : escapeHtml(currentPreviewText));
        stage.innerHTML = currentPreviewHtml;
        return;
      }
    } catch (_) {}

    currentPreviewText = finalText || '';
    currentPreviewHtml = typeof renderPlainOrMarkdownToHtml === 'function'
      ? renderPlainOrMarkdownToHtml(currentPreviewText)
      : escapeHtml(currentPreviewText);
    stage.innerHTML = currentPreviewHtml;
  };

  document.addEventListener('DOMContentLoaded', hidePreviewCardNow);
  hidePreviewCardNow();
})();