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

/* === PERSISTENT CAPSULE VISIBILITY + DOCS/EXCEL PAGINATED FULL PREVIEW === */
(function initPersistentHistoryAndPreviewFlow() {
  window.__brillioStreamActive = false;
  window.__currentTurnArtifact = null;
  window.__activeFullPreviewFile = null;
  let __capsuleSyncScheduled = false;

  function isStreamInFlight() {
    const ctrl = window.__activeTaskController;
    const liveCtrl = Boolean(ctrl && ctrl.signal && !ctrl.signal.aborted);
    return Boolean(window.__brillioStreamActive || liveCtrl);
  }

  function hideLegacyPreviewCard() {
    const card = document.getElementById('previewCard');
    const stage = document.getElementById('previewStage');
    const dl = document.getElementById('downloadLink');
    if (card) card.style.setProperty('display', 'none', 'important');
    if (stage) {
      stage.innerHTML = '';
      stage.classList.remove('is-placeholder');
    }
    if (dl) {
      dl.style.display = 'none';
      dl.removeAttribute('href');
    }
    if (typeof currentPreviewText !== 'undefined') currentPreviewText = '';
    if (typeof currentPreviewHtml !== 'undefined') currentPreviewHtml = '';
  }

  function setStreamingControls(active) {
    const streamArea = document.querySelector('.stream-area');
    if (streamArea) {
      streamArea.classList.toggle('is-streaming', Boolean(active));
    }

    const promptEl = document.getElementById('taskPrompt');
    const inspectBtn = document.getElementById('inspectBtn');
    const addFileBtn = document.querySelector('.add-file-btn');
    const picker = document.getElementById('taskFilePicker');
    const runBtn = document.getElementById('runTaskBtn');

    if (promptEl) {
      promptEl.readOnly = Boolean(active);
      promptEl.setAttribute('aria-disabled', String(Boolean(active)));
      promptEl.style.opacity = active ? '0.6' : '1';
    }
    if (inspectBtn) {
      inspectBtn.disabled = Boolean(active);
      inspectBtn.style.opacity = active ? '0.55' : '1';
      inspectBtn.style.pointerEvents = active ? 'none' : 'auto';
    }
    if (addFileBtn) {
      addFileBtn.style.opacity = active ? '0.55' : '1';
      addFileBtn.style.pointerEvents = active ? 'none' : 'auto';
    }
    if (picker) {
      picker.disabled = Boolean(active);
    }
    if (runBtn) {
      runBtn.disabled = false;
      runBtn.style.pointerEvents = 'auto';
      if (!active) runBtn.classList.remove('is-stopping');
    }
  }

  function pickPrimaryArtifact(data, answerText) {
    const candidates = [];
    const seen = new Set();
    const add = (rawPath, url = '') => {
      const cleanName = String(rawPath || '').replace(/\\/g, '/').split('/').pop().trim();
      if (!cleanName || seen.has(cleanName.toLowerCase())) return;
      seen.add(cleanName.toLowerCase());
      candidates.push({
        fileName: cleanName,
        downloadUrl: url || `/tasks/download/${encodeURIComponent(cleanName)}`,
        fallbackText: String(answerText || ''),
      });
    };

    if (data && typeof data === 'object') {
      if (typeof data.artifact_file === 'string' && data.artifact_file.trim()) {
        add(data.artifact_file, data.download_url || '');
      }
      if (typeof data.download_url === 'string' && data.download_url.trim()) {
        add(decodeURIComponent(data.download_url.split('/').pop() || ''), data.download_url.trim());
      }
      for (const k of ['docx_path', 'pdf_path', 'xlsx_path', 'output_file', 'file_path']) {
        if (typeof data[k] === 'string' && data[k].trim()) add(data[k], '');
      }
      for (const listKey of ['artifacts', 'outputs', 'files']) {
        if (Array.isArray(data[listKey])) {
          for (const item of data[listKey]) {
            if (typeof item === 'string' && item.trim()) add(item, '');
            else if (item && typeof item === 'object') {
              const p = item.file_name || item.filename || item.path || item.artifact_file || '';
              if (p) add(p, item.download_url || item.url || '');
            }
          }
        }
      }
    }

    const text = String(answerText || '');
    const storageRegex = /(?:storage[\\/]+outputs[\\/]+)([^\r\n|]+?\.(?:docx|pdf|xlsx|xls|csv|md|json|txt|pptx))(?=\s+(?:Editable|Printable|QA|Validated|Process:|Project:|Unique|$)|[\r\n]|$)/gi;
    let m;
    while ((m = storageRegex.exec(text)) !== null) {
      if (m[1]) add(m[1]);
    }

    const labelRegex = /(?:Editable DOCX|Printable PDF|QA Report|Validated JSON|Generated File|Artifact|File):\s*([^\r\n]+?\.(?:docx|pdf|xlsx|xls|csv|md|json|txt|pptx))(?=\s+(?:Editable|Printable|QA|Validated|$)|[\r\n]|$)/gi;
    while ((m = labelRegex.exec(text)) !== null) {
      if (m[1]) add(m[1]);
    }

    if (!candidates.length) return null;
    const docPick = candidates.find((c) => /\.(?:docx|pdf|xlsx|pptx)$/i.test(c.fileName));
    return docPick || candidates[0];
  }

  function colIndexToExcelName(idx) {
    let n = idx + 1;
    let label = '';
    while (n > 0) {
      const rem = (n - 1) % 26;
      label = String.fromCharCode(65 + rem) + label;
      n = Math.floor((n - 1) / 26);
    }
    return label;
  }

  function renderSpreadsheetPreview(container, sheets) {
    container.innerHTML = '';
    const wrapper = document.createElement('div');
    wrapper.className = 'excel-preview-shell';

    const tabBar = document.createElement('div');
    tabBar.className = 'excel-preview-tabs';

    const gridViewport = document.createElement('div');
    gridViewport.className = 'excel-preview-viewport';

    const renderSheet = (sheetIdx) => {
      Array.from(tabBar.children).forEach((btn, i) => {
        btn.classList.toggle('is-active', i === sheetIdx);
      });
      gridViewport.innerHTML = '';

      const sheet = sheets[sheetIdx] || { name: 'Sheet1', rows: [] };
      const rows = Array.isArray(sheet.rows) ? sheet.rows : [];
      if (!rows.length) {
        gridViewport.innerHTML = '<div class="doc-preview-empty">Empty worksheet</div>';
        return;
      }

      const maxCols = rows.reduce((m, r) => Math.max(m, r.length), 1);
      const table = document.createElement('table');
      table.className = 'excel-grid-table';

      const thead = document.createElement('thead');
      const headTr = document.createElement('tr');
      const cornerTh = document.createElement('th');
      cornerTh.className = 'excel-grid-corner';
      headTr.appendChild(cornerTh);

      for (let c = 0; c < maxCols; c++) {
        const th = document.createElement('th');
        th.textContent = colIndexToExcelName(c);
        headTr.appendChild(th);
      }
      thead.appendChild(headTr);
      table.appendChild(thead);

      const tbody = document.createElement('tbody');
      rows.forEach((r, rIdx) => {
        const tr = document.createElement('tr');
        if (rIdx === 0) tr.classList.add('is-header-row');

        const rowNumTd = document.createElement('td');
        rowNumTd.className = 'excel-grid-rownum';
        rowNumTd.textContent = String(rIdx + 1);
        tr.appendChild(rowNumTd);

        for (let c = 0; c < maxCols; c++) {
          const td = document.createElement('td');
          td.textContent = r[c] != null ? String(r[c]) : '';
          tr.appendChild(td);
        }
        tbody.appendChild(tr);
      });
      table.appendChild(tbody);
      gridViewport.appendChild(table);
    };

    sheets.forEach((sh, idx) => {
      const tab = document.createElement('button');
      tab.type = 'button';
      tab.className = 'excel-preview-tab';
      tab.textContent = sh.name || `Sheet ${idx + 1}`;
      tab.addEventListener('click', () => renderSheet(idx));
      tabBar.appendChild(tab);
    });

    wrapper.appendChild(tabBar);
    wrapper.appendChild(gridViewport);
    container.appendChild(wrapper);
    renderSheet(0);
  }

  function renderPaginatedDocumentPreview(container, blocks, fallbackText) {
    container.innerHTML = '';
    const canvas = document.createElement('div');
    canvas.className = 'doc-pages-canvas';

    if (!Array.isArray(blocks) || !blocks.length) {
      const page = document.createElement('div');
      page.className = 'doc-page-sheet';
      const badge = document.createElement('div');
      badge.className = 'doc-page-badge';
      badge.textContent = 'Page 1';
      page.appendChild(badge);

      const fallbackDiv = document.createElement('div');
      fallbackDiv.className = 'doc-page-content';
      fallbackDiv.innerHTML = typeof renderPlainOrMarkdownToHtml === 'function'
        ? renderPlainOrMarkdownToHtml(fallbackText || '')
        : escapeHtml(fallbackText || '');
      page.appendChild(fallbackDiv);
      canvas.appendChild(page);
      container.appendChild(canvas);
      return;
    }

    const pages = [];
    let currentPage = { page: 1, items: [] };
    pages.push(currentPage);

    blocks.forEach((blk) => {
      if (!blk) return;
      if (blk.type === 'page_start') {
        if (currentPage.items.length > 0) {
          currentPage = { page: blk.page || pages.length + 1, items: [] };
          pages.push(currentPage);
        } else {
          currentPage.page = blk.page || currentPage.page;
        }
        return;
      }
      if (blk.type === 'page_break') {
        if (currentPage.items.length > 0) {
          currentPage = { page: blk.page || pages.length + 1, items: [] };
          pages.push(currentPage);
        }
        return;
      }
      // Also start a clean page sheet on subsequent SHOWCARD headers if the current page already has content
      if (
        blk.type === 'paragraph' &&
        /^SHOWCARD\s*\(/i.test(String(blk.text || '').trim()) &&
        currentPage.items.length > 8
      ) {
        currentPage = { page: pages.length + 1, items: [blk] };
        pages.push(currentPage);
        return;
      }
      currentPage.items.push(blk);
    });

    const nonEmptyPages = pages.filter((p) => p.items.length > 0);
    const totalPages = nonEmptyPages.length || 1;

    nonEmptyPages.forEach((pg, idx) => {
      const sheet = document.createElement('div');
      sheet.className = 'doc-page-sheet';

      const badge = document.createElement('div');
      badge.className = 'doc-page-badge';
      badge.textContent = `Page ${idx + 1} of ${totalPages}`;
      sheet.appendChild(badge);

      const content = document.createElement('div');
      content.className = 'doc-page-content';

      pg.items.forEach((item) => {
        if (item.type === 'heading') {
          const h = document.createElement('h3');
          h.className = 'doc-page-heading';
          h.textContent = item.text || '';
          content.appendChild(h);
        } else if (item.type === 'table' && Array.isArray(item.rows)) {
          const tblWrap = document.createElement('div');
          tblWrap.className = 'doc-page-table-wrap';
          const table = document.createElement('table');
          table.className = 'doc-page-table';

          const tbody = document.createElement('tbody');
          item.rows.forEach((rowCells, rIdx) => {
            const tr = document.createElement('tr');
            if (rIdx === 0) tr.classList.add('is-first-row');
            rowCells.forEach((cellVal) => {
              const td = document.createElement('td');
              td.textContent = cellVal != null ? String(cellVal) : '';
              tr.appendChild(td);
            });
            tbody.appendChild(tr);
          });
          table.appendChild(tbody);
          tblWrap.appendChild(table);
          content.appendChild(tblWrap);
        } else if (item.type === 'paragraph') {
          const p = document.createElement('p');
          p.className = 'doc-page-paragraph';
          const txt = String(item.text || '');
          if (/^(?:PROJECT|ROUND|SHOWCARD|Tagalog|English|Showcards)/i.test(txt)) {
            p.classList.add('is-meta-line');
          }
          p.textContent = txt;
          content.appendChild(p);
        }
      });

      sheet.appendChild(content);
      canvas.appendChild(sheet);
    });

    container.appendChild(canvas);
  }

  async function loadRichPreviewIntoContainer(artifact, container) {
    container.innerHTML = '<div class="doc-preview-loading">Loading document preview...</div>';
    try {
      const resp = await fetch(`/tasks/preview/${encodeURIComponent(artifact.fileName)}?t=${Date.now()}`);
      const payload = await resp.json();
      if (resp.ok) {
        if (Array.isArray(payload.sheets) && payload.sheets.length) {
          renderSpreadsheetPreview(container, payload.sheets);
          return;
        }
        renderPaginatedDocumentPreview(container, payload.blocks || [], payload.preview || artifact.fallbackText || '');
        return;
      }
    } catch (_) {}

    renderPaginatedDocumentPreview(container, [], artifact.fallbackText || '');
  }

  function openFullScreenPreviewModal(artifact) {
    let modal = document.getElementById('brillioDocExpandModal');
    if (modal) modal.remove();

    modal = document.createElement('div');
    modal.id = 'brillioDocExpandModal';
    modal.className = 'doc-expand-modal-backdrop';

    const dialog = document.createElement('div');
    dialog.className = 'doc-expand-modal-dialog';

    const header = document.createElement('div');
    header.className = 'turn-full-preview-card__header';

    const titleSpan = document.createElement('span');
    titleSpan.className = 'turn-full-preview-card__title';
    titleSpan.textContent = artifact.fileName;

    const actions = document.createElement('div');
    actions.className = 'turn-full-preview-card__actions';

    const dlLink = document.createElement('a');
    dlLink.className = 'turn-preview-header-icon-btn';
    dlLink.href = artifact.downloadUrl;
    dlLink.setAttribute('download', artifact.fileName);
    dlLink.setAttribute('aria-label', `Download ${artifact.fileName}`);
    dlLink.title = 'Download';
    dlLink.innerHTML = `<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" d="M12 3v12m0 0l-4-4m4 4l4-4M4 19h16"/></svg>`;

    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'turn-preview-header-icon-btn';
    closeBtn.setAttribute('aria-label', 'Close expanded preview');
    closeBtn.title = 'Close';
    closeBtn.innerHTML = `<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" d="M18 6L6 18M6 6l12 12"/></svg>`;
    closeBtn.addEventListener('click', () => modal.remove());

    actions.appendChild(dlLink);
    actions.appendChild(closeBtn);
    header.appendChild(titleSpan);
    header.appendChild(actions);

    const body = document.createElement('div');
    body.className = 'doc-expand-modal-body';

    dialog.appendChild(header);
    dialog.appendChild(body);
    modal.appendChild(dialog);
    modal.addEventListener('click', (e) => {
      if (e.target === modal) modal.remove();
    });

    document.body.appendChild(modal);
    loadRichPreviewIntoContainer(artifact, body);
  }

  function getOrCreateBelowAnswerMount() {
    let mount = document.getElementById('belowResponsePreviewMount');
    if (mount) return mount;

    const answerBox = document.getElementById('answerBox');
    const copyBtn = document.getElementById('copyBtn');
    const rawJsonDetails = document.getElementById('rawJsonDetails');
    const streamArea = document.querySelector('.stream-area');

    mount = document.createElement('div');
    mount.id = 'belowResponsePreviewMount';
    mount.className = 'below-response-preview-mount';
    mount.style.display = 'none';

    if (answerBox && answerBox.parentElement) {
      const parent = answerBox.parentElement;
      if (rawJsonDetails && rawJsonDetails.parentElement === parent) {
        parent.insertBefore(mount, rawJsonDetails);
      } else if (copyBtn && copyBtn.parentElement === parent && copyBtn.nextSibling) {
        parent.insertBefore(mount, copyBtn.nextSibling);
      } else if (answerBox.nextSibling) {
        parent.insertBefore(mount, answerBox.nextSibling);
      } else {
        parent.appendChild(mount);
      }
    } else if (streamArea) {
      streamArea.appendChild(mount);
    }

    return mount;
  }

  async function renderFullPreviewBelowResponse(artifact) {
    hideLegacyPreviewCard();
    if (!artifact || !artifact.fileName) return;
    window.__activeFullPreviewFile = artifact.fileName;

    const mount = getOrCreateBelowAnswerMount();
    if (!mount) return;

    mount.innerHTML = '';
    mount.style.setProperty('display', 'block', 'important');

    const card = document.createElement('div');
    card.className = 'turn-full-preview-card';

    const header = document.createElement('div');
    header.className = 'turn-full-preview-card__header';

    const titleSpan = document.createElement('span');
    titleSpan.className = 'turn-full-preview-card__title';
    titleSpan.textContent = artifact.fileName;

    const actions = document.createElement('div');
    actions.className = 'turn-full-preview-card__actions';

    const dlLink = document.createElement('a');
    dlLink.className = 'turn-preview-header-icon-btn';
    dlLink.href = artifact.downloadUrl;
    dlLink.setAttribute('download', artifact.fileName);
    dlLink.setAttribute('aria-label', `Download ${artifact.fileName}`);
    dlLink.title = 'Download';
    dlLink.innerHTML = `<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" d="M12 3v12m0 0l-4-4m4 4l4-4M4 19h16"/></svg>`;

    const expandBtn = document.createElement('button');
    expandBtn.type = 'button';
    expandBtn.className = 'turn-preview-header-icon-btn';
    expandBtn.setAttribute('aria-label', `Expand ${artifact.fileName}`);
    expandBtn.title = 'Expand full document preview';
    expandBtn.innerHTML = `<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>`;
    expandBtn.addEventListener('click', () => openFullScreenPreviewModal(artifact));

    const body = document.createElement('div');
    body.className = 'turn-full-preview-card__body';

    actions.appendChild(dlLink);
    actions.appendChild(expandBtn);
    header.appendChild(titleSpan);
    header.appendChild(actions);
    card.appendChild(header);
    card.appendChild(body);
    mount.appendChild(card);

    await loadRichPreviewIntoContainer(artifact, body);
    body.scrollTop = 0;
  }

  function syncSingleCapsulePerPriorTurn() {
    const histEl = document.getElementById('conversationHistory');
    const answerBox = document.getElementById('answerBox');
    if (!histEl) return;

    histEl.style.setProperty('display', 'block', 'important');
    histEl.style.removeProperty('visibility');
    histEl.style.removeProperty('opacity');

    const turns = Array.from(histEl.querySelectorAll('.history-turn'));
    const liveText = answerBox ? (answerBox.textContent || '').trim() : '';
    const hasLiveAnswerBelow = Boolean(
      liveText &&
      liveText !== 'Welcome! What file or task would you like to work on first?'
    );

    turns.forEach((turnEl, idx) => {
      if (!turnEl) return;
      turnEl.style.setProperty('display', 'block', 'important');
      turnEl.style.removeProperty('visibility');
      turnEl.style.removeProperty('opacity');

      Array.from(turnEl.children).forEach((child) => {
        if (child && child.classList && (child.classList.contains('turn-file-preview-slot') || child.classList.contains('prior-file-capsule-row'))) {
          child.remove();
        }
      });

      const aiBlock = turnEl.querySelector('.ai-block');
      if (!aiBlock) return;

      const isLatestTurn = idx === turns.length - 1;
      if (isLatestTurn) {
        const latestCapsule = aiBlock.querySelector('.prior-file-capsule-row');
        if (latestCapsule) latestCapsule.remove();
        if (hasLiveAnswerBelow && !isStreamInFlight()) {
          aiBlock.style.setProperty('display', 'none', 'important');
        } else {
          aiBlock.style.setProperty('display', 'block', 'important');
        }
        return;
      }

      aiBlock.style.setProperty('display', 'block', 'important');
      aiBlock.style.removeProperty('visibility');
      aiBlock.style.removeProperty('opacity');

      const primary = pickPrimaryArtifact(null, aiBlock.textContent || '');
      let capsuleRow = aiBlock.querySelector('.prior-file-capsule-row');
      if (!primary) {
        if (capsuleRow) capsuleRow.remove();
        return;
      }

      if (!capsuleRow) {
        capsuleRow = document.createElement('div');
        capsuleRow.className = 'prior-file-capsule-row';
        aiBlock.appendChild(capsuleRow);
      }

      capsuleRow.style.setProperty('display', 'flex', 'important');
      capsuleRow.style.setProperty('visibility', 'visible', 'important');
      capsuleRow.style.setProperty('opacity', '1', 'important');

      const existingLabel = capsuleRow.querySelector('.turn-preview-capsule__label');
      if (existingLabel && existingLabel.textContent === primary.fileName) {
        return;
      }

      capsuleRow.innerHTML = '';
      const pill = document.createElement('div');
      pill.className = 'turn-preview-capsule';
      pill.title = primary.fileName;
      const extMatch = String(primary.fileName || '').match(/\.([a-z0-9]+)$/i);
      if (extMatch && extMatch[1]) {
        pill.dataset.fileExt = extMatch[1].toLowerCase();
      }

      const openBtn = document.createElement('button');
      openBtn.type = 'button';
      openBtn.className = 'turn-preview-capsule__btn';
      openBtn.innerHTML = `<svg class="turn-preview-capsule__doc-icon" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" points="14 2 14 8 20 8"/></svg><span class="turn-preview-capsule__label">${escapeHtml(primary.fileName)}</span>`;
      openBtn.addEventListener('click', () => {
        renderFullPreviewBelowResponse(primary);
        const mount = getOrCreateBelowAnswerMount();
        if (mount) mount.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      });

      const dlA = document.createElement('a');
      dlA.className = 'turn-artifact-dl-link turn-preview-capsule__dl';
      dlA.href = primary.downloadUrl;
      dlA.setAttribute('download', primary.fileName);
      dlA.setAttribute('aria-label', `Download ${primary.fileName}`);
      dlA.innerHTML = `<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" d="M12 3v12m0 0l-4-4m4 4l4-4M4 19h16"/></svg>`;

      pill.appendChild(openBtn);
      pill.appendChild(dlA);
      capsuleRow.appendChild(pill);
    });
  }

  function scheduleCapsuleSync() {
    if (__capsuleSyncScheduled) return;
    __capsuleSyncScheduled = true;
    requestAnimationFrame(() => {
      __capsuleSyncScheduled = false;
      syncSingleCapsulePerPriorTurn();
    });
  }

  function observeHistoryMutations() {
    const histEl = document.getElementById('conversationHistory');
    if (!histEl || histEl.__capsuleObserverAttached) return;
    histEl.__capsuleObserverAttached = true;

    const observer = new MutationObserver(() => {
      scheduleCapsuleSync();
    });
    observer.observe(histEl, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ['style', 'class']
    });
  }

  window.updateFilePreview = async function persistentUpdateFilePreview(data, finalText) {
    hideLegacyPreviewCard();
    if (isStreamInFlight()) return;
    const primary = pickPrimaryArtifact(data, finalText);
    window.__currentTurnArtifact = primary;
    syncSingleCapsulePerPriorTurn();
    if (primary) {
      await renderFullPreviewBelowResponse(primary);
    }
  };

  const origRenderResult = window.renderResult;
  if (typeof origRenderResult === 'function' && !origRenderResult.__persistentWrap) {
    window.renderResult = async function persistentRenderResult(title, answerText, data) {
      const res = await origRenderResult.apply(this, arguments);
      hideLegacyPreviewCard();
      const primary = pickPrimaryArtifact(data, answerText);
      window.__currentTurnArtifact = primary;
      syncSingleCapsulePerPriorTurn();
      if (!isStreamInFlight() && primary) {
        await renderFullPreviewBelowResponse(primary);
      }
      return res;
    };
    window.renderResult.__persistentWrap = true;
  }

  const origFinalizeTurn = window.finalizeCurrentTurnInHistory;
  if (typeof origFinalizeTurn === 'function' && !origFinalizeTurn.__persistentWrap) {
    window.finalizeCurrentTurnInHistory = function persistentFinalizeCurrentTurnInHistory(replyText, skillUsed) {
      const res = origFinalizeTurn.apply(this, arguments);
      syncSingleCapsulePerPriorTurn();
      return res;
    };
    window.finalizeCurrentTurnInHistory.__persistentWrap = true;
  }

  const baseExecuteTask = window.executeTask;
  if (typeof baseExecuteTask === 'function' && !baseExecuteTask.__persistentClean) {
    window.executeTask = async function persistentExecuteTask() {
      const runBtn = document.getElementById('runTaskBtn');
      const isStoppingClick = Boolean(
        runBtn && runBtn.classList.contains('is-stopping') &&
        window.__activeTaskController &&
        window.__activeTaskController.signal &&
        !window.__activeTaskController.signal.aborted
      );

      if (isStoppingClick) {
        if (typeof window.stopCurrentTask === 'function') {
          window.stopCurrentTask();
        } else if (window.__activeTaskController) {
          window.__activeTaskController.abort();
          window.__activeTaskController = null;
        }
        window.__brillioStreamActive = false;
        setSendButtonStopping(false);
        setStreamingControls(false);
        hideLegacyPreviewCard();
        syncSingleCapsulePerPriorTurn();
        return;
      }

      if (isStreamInFlight()) return;

      observeHistoryMutations();
      window.__currentTurnArtifact = null;
      window.__activeFullPreviewFile = null;
      window.__brillioStreamActive = true;
      setStreamingControls(true);
      hideLegacyPreviewCard();

      const mount = getOrCreateBelowAnswerMount();
      if (mount) {
        mount.innerHTML = '';
        mount.style.display = 'none';
      }

      syncSingleCapsulePerPriorTurn();

      try {
        return await baseExecuteTask.apply(this, arguments);
      } finally {
        window.__brillioStreamActive = false;
        setStreamingControls(false);
        hideLegacyPreviewCard();
        syncSingleCapsulePerPriorTurn();

        let primary = window.__currentTurnArtifact;
        if (!primary) {
          const answerBox = document.getElementById('answerBox');
          primary = pickPrimaryArtifact(null, answerBox ? answerBox.textContent : '');
        }
        if (primary) {
          await renderFullPreviewBelowResponse(primary);
        }
      }
    };
    window.executeTask.__persistentClean = true;
  }

  const baseStop = window.stopCurrentTask;
  if (typeof baseStop === 'function' && !baseStop.__persistentClean) {
    window.stopCurrentTask = function persistentStopCurrentTask() {
      const out = baseStop.apply(this, arguments);
      window.__brillioStreamActive = false;
      setStreamingControls(false);
      hideLegacyPreviewCard();
      syncSingleCapsulePerPriorTurn();
      return out;
    };
    window.stopCurrentTask.__persistentClean = true;
  }

  function bindNewChatReset() {
    const newChatBtn = document.getElementById('newChatBtn') || document.querySelector('[data-action="new-chat"]');
    if (!newChatBtn || newChatBtn.__persistentBound) return;
    newChatBtn.__persistentBound = true;
    newChatBtn.addEventListener('click', () => {
      const mount = document.getElementById('belowResponsePreviewMount');
      if (mount) {
        mount.innerHTML = '';
        mount.style.display = 'none';
      }
      document.querySelectorAll('.prior-file-capsule-row, .turn-file-preview-slot').forEach((el) => el.remove());
      window.__currentTurnArtifact = null;
      window.__activeFullPreviewFile = null;
      hideLegacyPreviewCard();
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    window.__brillioStreamActive = false;
    setStreamingControls(false);
    hideLegacyPreviewCard();
    observeHistoryMutations();
    syncSingleCapsulePerPriorTurn();
    bindNewChatReset();
  });
})();