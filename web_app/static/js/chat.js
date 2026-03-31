/* ── DOM refs ─────────────────────────────────────────────────────────── */
const historyEl = document.getElementById('history');
const input     = document.getElementById('message');
const sendBtn   = document.getElementById('sendBtn');
const statusEl  = document.getElementById('status');
const themeBtn  = document.getElementById('themeToggle');

let lastUserMsg = '';

/* ── Theme toggle ─────────────────────────────────────────────────────── */
(function initTheme() {
  const saved = localStorage.getItem('theme');
  if (saved) {
    document.documentElement.setAttribute('data-theme', saved);
    themeBtn.textContent = saved === 'dark' ? '☀️' : '🌙';
  }
})();

themeBtn.addEventListener('click', function () {
  const current = document.documentElement.getAttribute('data-theme');
  const next = current === 'dark' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', next);
  localStorage.setItem('theme', next);
  themeBtn.textContent = next === 'dark' ? '☀️' : '🌙';
});

/* ── Textarea auto-resize ─────────────────────────────────────────────── */
function autoResize() {
  input.style.height = 'auto';
  input.style.height = Math.min(input.scrollHeight, 120) + 'px';
}
input.addEventListener('input', autoResize);

/* ── Markdown + LaTeX renderer ────────────────────────────────────────── */
marked.setOptions({ breaks: true, gfm: true });

function renderContent(text) {
  const html = marked.parse(text);
  const div = document.createElement('div');
  div.innerHTML = html;
  if (window.renderMathInElement) {
    renderMathInElement(div, {
      delimiters: [
        { left: '$$', right: '$$', display: true },
        { left: '$',  right: '$',  display: false },
        { left: '\\(', right: '\\)', display: false },
        { left: '\\[', right: '\\]', display: true }
      ],
      throwOnError: false
    });
  }
  return div.innerHTML;
}

/* ── Lightbox ─────────────────────────────────────────────────────────── */
function openLightbox(src) {
  var overlay = document.createElement('div');
  overlay.className = 'lightbox-overlay';
  var img = document.createElement('img');
  img.src = src;
  img.alt = 'enlarged slide';
  overlay.appendChild(img);
  overlay.addEventListener('click', function () { overlay.remove(); });
  document.body.appendChild(overlay);
}

function attachImageListeners(container) {
  var imgs = container.querySelectorAll('img');
  for (var i = 0; i < imgs.length; i++) {
    imgs[i].addEventListener('click', function () { openLightbox(this.src); });
  }
}

/* ── Bubble helpers ───────────────────────────────────────────────────── */
function addMessage(role, text, isError) {
  const wrap = document.createElement('div');
  wrap.className = 'bubble-wrap ' + role;
  const bubble = document.createElement('div');
  bubble.className = 'bubble' + (isError ? ' error-bubble' : '');

  if (role === 'assistant') {
    bubble.innerHTML = renderContent(text);
    attachImageListeners(bubble);
    if (isError) {
      const retryBtn = document.createElement('button');
      retryBtn.className = 'retry-btn';
      retryBtn.textContent = '重试';
      retryBtn.addEventListener('click', function () {
        wrap.remove();
        if (lastUserMsg) {
          input.value = lastUserMsg;
          send();
        }
      });
      bubble.appendChild(retryBtn);
    }
  } else {
    bubble.textContent = text;
  }

  wrap.appendChild(bubble);
  historyEl.appendChild(wrap);
  historyEl.scrollTop = historyEl.scrollHeight;
}

function addSep(label) {
  const sep = document.createElement('div');
  sep.className = 'sep';
  sep.textContent = label;
  historyEl.appendChild(sep);
}

/* ── Typing indicator ─────────────────────────────────────────────────── */
let typingEl = null;

function showTyping() {
  if (typingEl) return;
  const wrap = document.createElement('div');
  wrap.className = 'bubble-wrap assistant';
  const indicator = document.createElement('div');
  indicator.className = 'typing-indicator';
  indicator.innerHTML = '<div class="dot"></div><div class="dot"></div><div class="dot"></div>';
  wrap.appendChild(indicator);
  historyEl.appendChild(wrap);
  historyEl.scrollTop = historyEl.scrollHeight;
  typingEl = wrap;
}

function hideTyping() {
  if (typingEl) {
    typingEl.remove();
    typingEl = null;
  }
}

/* ── State management ─────────────────────────────────────────────────── */
function setSending(busy) {
  sendBtn.disabled = busy;
  statusEl.textContent = busy ? '助教正在思考...' : '';
  if (!busy) input.focus();
}

/* ── Load history on page load ────────────────────────────────────────── */
async function loadHistory() {
  try {
    const r = await fetch('/api/history');
    if (!r.ok) return;
    const data = await r.json();
    const msgs = data.messages || [];
    if (msgs.length === 0) return;
    addSep('历史记录');
    for (const m of msgs) addMessage(m.role, m.content);
    addSep('当前会话');
  } catch (e) { /* silently ignore */ }
}

/* ── Send message (SSE streaming) ─────────────────────────────────────── */
async function send() {
  const msg = (input.value || '').trim();
  if (!msg) return;
  lastUserMsg = msg;
  input.value = '';
  autoResize();
  addMessage('user', msg);
  setSending(true);
  showTyping();

  try {
    const r = await fetch('/api/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: msg })
    });

    if (!r.ok) {
      const err = await r.json().catch(function () { return {}; });
      throw new Error(err.detail || 'HTTP ' + r.status);
    }

    const reader = r.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let responseText = '';
    let hadError = false;

    while (true) {
      const result = await reader.read();
      if (result.done) break;

      buffer += decoder.decode(result.value, { stream: true });
      var lines = buffer.split('\n');
      buffer = lines.pop() || '';

      for (var i = 0; i < lines.length; i++) {
        var line = lines[i];
        if (line.startsWith('data: ')) {
          try {
            var data = JSON.parse(line.slice(6));
            if (data.type === 'message') {
              responseText = data.content;
            } else if (data.type === 'error') {
              responseText = data.content;
              hadError = true;
            }
          } catch (e) { /* skip malformed line */ }
        }
      }
    }

    hideTyping();
    if (responseText) {
      addMessage('assistant', responseText, hadError);
    } else {
      addMessage('assistant', '助教未返回内容，请重试。', true);
    }
  } catch (e) {
    hideTyping();
    addMessage('assistant', '请求失败: ' + e.message, true);
  }

  setSending(false);
}

/* ── Event bindings ───────────────────────────────────────────────────── */
sendBtn.addEventListener('click', send);
input.addEventListener('keydown', function (e) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    send();
  }
});

document.addEventListener('DOMContentLoaded', loadHistory);
