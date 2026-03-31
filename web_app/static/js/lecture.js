/* global marked, renderMathInElement */

const historyEl = document.getElementById('history');
const input = document.getElementById('message');
const sendBtn = document.getElementById('sendBtn');
const statusEl = document.getElementById('status');
const themeBtn = document.getElementById('themeToggle');
const lectureSelect = document.getElementById('lectureSelect');
const btnPrev = document.getElementById('btnPrev');
const btnNext = document.getElementById('btnNext');
const pageLabel = document.getElementById('pageLabel');
const slideImage = document.getElementById('slideImage');
const pdfFrame = document.getElementById('pdfFrame');
const slideViewport = document.getElementById('slideViewport');
const lecturePlaceholderEl = document.getElementById('lecturePlaceholder');
const viewToggleWrap = document.getElementById('viewToggleWrap');
const showAgentTraceEl = document.getElementById('showAgentTrace');

let state = {
  enrichedId: null,
  pageCount: 0,
  currentPageIdx: 0,
  pages: [],
  pdfUrl: null,
  pdfAvailable: false,
  viewMode: 'png',
};

let lastUserMsg = '';

(function initTheme() {
  const saved = localStorage.getItem('theme');
  if (saved) {
    document.documentElement.setAttribute('data-theme', saved);
    themeBtn.textContent = saved === 'dark' ? '☀️' : '🌙';
  }
})();

(function initAgentTraceToggle() {
  if (!showAgentTraceEl) return;
  if (localStorage.getItem('lecture_show_agent_trace') === '1') {
    showAgentTraceEl.checked = true;
  }
  showAgentTraceEl.addEventListener('change', function () {
    localStorage.setItem(
      'lecture_show_agent_trace',
      showAgentTraceEl.checked ? '1' : '0'
    );
  });
})();

themeBtn.addEventListener('click', function () {
  const current = document.documentElement.getAttribute('data-theme');
  const next = current === 'dark' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', next);
  localStorage.setItem('theme', next);
  themeBtn.textContent = next === 'dark' ? '☀️' : '🌙';
});

function autoResize() {
  input.style.height = 'auto';
  input.style.height = Math.min(input.scrollHeight, 120) + 'px';
}

input.addEventListener('input', autoResize);

marked.setOptions({ breaks: true, gfm: true });

function renderContent(text) {
  const html = marked.parse(text);
  const div = document.createElement('div');
  div.innerHTML = html;
  if (window.renderMathInElement) {
    renderMathInElement(div, {
      delimiters: [
        { left: '$$', right: '$$', display: true },
        { left: '$', right: '$', display: false },
        { left: '\\(', right: '\\)', display: false },
        { left: '\\[', right: '\\]', display: true },
      ],
      throwOnError: false,
    });
  }
  return div.innerHTML;
}

function formatAgentTrace(trace) {
  if (!trace || !trace.length) return '';
  try {
    return JSON.stringify(trace, null, 2);
  } catch (e) {
    return String(trace);
  }
}

function addMessage(role, text, isError, agentTrace) {
  const wrap = document.createElement('div');
  wrap.className = 'bubble-wrap ' + role;
  const bubble = document.createElement('div');
  bubble.className = 'bubble' + (isError ? ' error-bubble' : '');
  if (role === 'assistant') {
    bubble.innerHTML = renderContent(text);
  } else {
    bubble.textContent = text;
  }
  wrap.appendChild(bubble);

  if (
    role === 'assistant' &&
    agentTrace &&
    Array.isArray(agentTrace) &&
    agentTrace.length
  ) {
    const details = document.createElement('details');
    details.className = 'agent-trace';
    const sum = document.createElement('summary');
    sum.textContent = '执行过程（' + agentTrace.length + ' 步）';
    details.appendChild(sum);
    const pre = document.createElement('pre');
    pre.textContent = formatAgentTrace(agentTrace);
    details.appendChild(pre);
    wrap.appendChild(details);
  }

  historyEl.appendChild(wrap);
  historyEl.scrollTop = historyEl.scrollHeight;
}

function addSep(label) {
  const sep = document.createElement('div');
  sep.className = 'sep';
  sep.textContent = label;
  historyEl.appendChild(sep);
}

function setSending(busy) {
  sendBtn.disabled = busy;
  statusEl.textContent = busy ? '助教正在思考...' : '';
  if (!busy) input.focus();
}

async function loadCatalog() {
  const r = await fetch('/api/enriched-catalog');
  if (!r.ok) return;

  const data = await r.json();
  const items = data.items || [];
  lectureSelect.innerHTML = '';

  const opt0 = document.createElement('option');
  opt0.value = '';
  opt0.textContent = '--- 请选择 ---';
  lectureSelect.appendChild(opt0);

  for (const it of items) {
    const o = document.createElement('option');
    o.value = it.id;
    o.textContent = it.lecture_stem + '（' + it.page_count + ' 页）';
    lectureSelect.appendChild(o);
  }
}

async function loadState(enrichedId) {
  if (!enrichedId) return;

  let r;
  try {
    r = await fetch('/api/enriched/' + encodeURIComponent(enrichedId) + '/state');
  } catch (e) {
    addMessage('assistant', '无法加载讲义：网络错误', true);
    return;
  }

  if (!r.ok) {
    addMessage('assistant', '无法加载讲义：' + r.status, true);
    return;
  }

  let data;
  try {
    data = await r.json();
  } catch (e) {
    addMessage('assistant', '无法加载讲义：响应无效', true);
    return;
  }

  state.enrichedId = data.enriched_id;
  state.pageCount = data.page_count || 0;
  state.pages = data.pages || [];
  state.pdfAvailable = !!data.pdf_available;
  state.pdfUrl = data.pdf_url || null;
  state.currentPageIdx = 0;
  state.viewMode = 'png';

  const pngRadio = document.querySelector('input[name="viewMode"][value="png"]');
  if (pngRadio) pngRadio.checked = true;

  viewToggleWrap.hidden = !state.pdfAvailable;

  updateSlideView();
  updatePageNav();

  historyEl.innerHTML = '';
  await loadLectureHistory();
}

async function loadLectureHistory() {
  if (!state.enrichedId) return;

  const r = await fetch(
    '/api/lecture-history?enriched_id=' + encodeURIComponent(state.enrichedId)
  );
  if (!r.ok) return;

  const data = await r.json();
  const msgs = data.messages || [];
  if (msgs.length === 0) return;

  addSep('本讲义历史');
  for (const m of msgs) addMessage(m.role, m.content);
  addSep('继续提问');
}

function updatePageNav() {
  const n = state.pageCount;
  const cur = state.currentPageIdx;
  pageLabel.textContent = n ? cur + 1 + ' / ' + n : '-- / --';
  btnPrev.disabled = !n || cur <= 0;
  btnNext.disabled = !n || cur >= n - 1;
}

function setLecturePlaceholderVisible(visible) {
  const el =
    lecturePlaceholderEl ||
    (slideViewport && slideViewport.querySelector('.lecture-placeholder'));
  if (!el) return;
  el.hidden = !visible;
  el.style.display = visible ? 'block' : 'none';
}

function updateSlideView() {
  setLecturePlaceholderVisible(!state.enrichedId);

  const usePdf = state.viewMode === 'pdf' && state.pdfAvailable && state.pdfUrl;
  if (usePdf) {
    slideImage.style.display = 'none';
    slideImage.removeAttribute('src');
    pdfFrame.style.display = 'block';
    const pageNum = state.currentPageIdx + 1;
    pdfFrame.src = state.pdfUrl + '#page=' + pageNum;
    return;
  }

  pdfFrame.style.display = 'none';
  pdfFrame.src = '';

  const p = state.pages[state.currentPageIdx];
  if (p && p.image_url) {
    slideImage.src = p.image_url;
    slideImage.style.display = 'block';
  } else {
    slideImage.removeAttribute('src');
    slideImage.style.display = 'none';
  }
}

lectureSelect.addEventListener('change', function () {
  const id = lectureSelect.value;
  if (!id) {
    state = {
      enrichedId: null,
      pageCount: 0,
      currentPageIdx: 0,
      pages: [],
      pdfUrl: null,
      pdfAvailable: false,
      viewMode: 'png',
    };
    historyEl.innerHTML = '';
    slideImage.removeAttribute('src');
    slideImage.style.display = 'none';
    pdfFrame.src = '';
    pdfFrame.style.display = 'none';
    setLecturePlaceholderVisible(true);
    pageLabel.textContent = '-- / --';
    return;
  }

  loadState(id);
});

btnPrev.addEventListener('click', function () {
  if (state.currentPageIdx > 0) {
    state.currentPageIdx -= 1;
    updateSlideView();
    updatePageNav();
  }
});

btnNext.addEventListener('click', function () {
  if (state.currentPageIdx < state.pageCount - 1) {
    state.currentPageIdx += 1;
    updateSlideView();
    updatePageNav();
  }
});

document.querySelectorAll('input[name="viewMode"]').forEach(function (el) {
  el.addEventListener('change', function () {
    const checked = document.querySelector('input[name="viewMode"]:checked');
    state.viewMode = checked ? checked.value : 'png';
    updateSlideView();
  });
});

async function send() {
  const msg = (input.value || '').trim();
  if (!msg) return;

  if (!state.enrichedId) {
    statusEl.textContent = '请先选择讲义';
    return;
  }

  lastUserMsg = msg;
  input.value = '';
  autoResize();
  addMessage('user', msg);
  setSending(true);

  try {
    const r = await fetch('/api/lecture-chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        message: msg,
        enriched_id: state.enrichedId,
        page_idx: state.currentPageIdx,
        include_agent_trace: !!(showAgentTraceEl && showAgentTraceEl.checked),
      }),
    });
    const data = await r.json().catch(function () {
      return {};
    });
    const text = data.response || data.detail || '无回答';
    if (!r.ok) {
      addMessage(
        'assistant',
        typeof text === 'string' ? text : JSON.stringify(text),
        true
      );
    } else {
      addMessage('assistant', text, false, data.agent_trace);
    }
  } catch (e) {
    addMessage('assistant', '请求失败: ' + e.message, true);
  }

  setSending(false);
}

sendBtn.addEventListener('click', send);
input.addEventListener('keydown', function (e) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    send();
  }
});

function bootLecturePage() {
  loadCatalog();
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', bootLecturePage);
} else {
  bootLecturePage();
}
