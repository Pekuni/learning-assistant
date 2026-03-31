/* global fetch */

(function initTheme() {
  const btn = document.getElementById('themeToggle');
  if (!btn) return;
  const saved = localStorage.getItem('theme');
  if (saved) {
    document.documentElement.setAttribute('data-theme', saved);
    btn.textContent = saved === 'dark' ? '☀️' : '🌙';
  }
  btn.addEventListener('click', function () {
    const current = document.documentElement.getAttribute('data-theme');
    const next = current === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('theme', next);
    btn.textContent = next === 'dark' ? '☀️' : '🌙';
  });
})();

const materialKind = document.getElementById('materialKind');
const fileInput = document.getElementById('fileInput');
const dropZone = document.getElementById('dropZone');
const uploadStatus = document.getElementById('uploadStatus');
const jobsTableWrap = document.getElementById('jobsTableWrap');
const statsSummary = document.getElementById('statsSummary');
const statsRecent = document.getElementById('statsRecent');
const remStudentId = document.getElementById('remStudentId');
const remBody = document.getElementById('remBody');
const remindersList = document.getElementById('remindersList');
const showResolvedReminders = document.getElementById('showResolvedReminders');
const noticesWrap = document.getElementById('noticesWrap');
const noticesUnreadOnly = document.getElementById('noticesUnreadOnly');
const btnRefreshNotices = document.getElementById('btnRefreshNotices');
const statsJobsWrap = document.getElementById('statsJobsWrap');
const btnQueueStatsJob = document.getElementById('btnQueueStatsJob');
const btnRefreshStatsJobs = document.getElementById('btnRefreshStatsJobs');
const statsJobDetail = document.getElementById('statsJobDetail');

const noticeCatLabel = {
  leave: '请假',
  attendance: '考勤/打卡',
  academic: '教务',
  unresolved: '未解决',
  message: '留言',
  other: '其他',
};

async function loadMeta() {
  const r = await fetch('/api/teacher/meta');
  if (!r.ok) return;
  const data = await r.json();
  const kinds = data.material_kinds || [];
  materialKind.innerHTML = '';
  for (const k of kinds) {
    const o = document.createElement('option');
    o.value = k.id;
    o.textContent = k.label;
    materialKind.appendChild(o);
  }
}

function renderJobs(jobs) {
  if (!jobs || !jobs.length) {
    jobsTableWrap.innerHTML = '<p class="teacher-muted">暂无任务</p>';
    return;
  }
  const rows = jobs
    .map(function (j) {
      const err = j.error ? '<br><small class="teacher-err">' + escapeHtml(j.error) + '</small>' : '';
      return (
        '<tr><td>' +
        escapeHtml(j.filename) +
        '</td><td>' +
        escapeHtml(j.kind) +
        '</td><td>' +
        escapeHtml(j.status) +
        err +
        '</td><td>' +
        fmtTime(j.created_at) +
        '</td></tr>'
      );
    })
    .join('');
  jobsTableWrap.innerHTML =
    '<table class="teacher-table"><thead><tr><th>文件</th><th>类型</th><th>状态</th><th>时间</th></tr></thead><tbody>' +
    rows +
    '</tbody></table>';
}

function escapeHtml(s) {
  if (!s) return '';
  const d = document.createElement('div');
  d.textContent = s;
  return d.innerHTML;
}

function fmtTime(ts) {
  if (ts == null) return '';
  try {
    return new Date(ts * 1000).toLocaleString();
  } catch (e) {
    return String(ts);
  }
}

async function refreshJobs() {
  const r = await fetch('/api/teacher/jobs');
  if (!r.ok) return;
  const data = await r.json();
  renderJobs(data.jobs || []);
}

function renderNotices(data) {
  if (!noticesWrap) return;
  const items = data.items || [];
  if (!items.length) {
    noticesWrap.innerHTML =
      '<p class="teacher-muted">暂无记录（学生在对话中说明请假/留言等时，助教会写入此处）</p>';
    return;
  }
  const unreadHint =
    '<p class="teacher-hint">未读合计：<strong>' + (data.unread_total || 0) + '</strong></p>';
  const rows = items
    .map(function (n) {
      const cat = noticeCatLabel[n.category] || n.category;
      const st = n.status || '';
      const btns =
        st === 'unread'
          ? '<button type="button" data-nid="' +
            n.id +
            '" data-nact="read">标为已读</button> <button type="button" data-nid="' +
            n.id +
            '" data-nact="done">已处理</button>'
          : st === 'read'
            ? '<button type="button" data-nid="' +
              n.id +
              '" data-nact="done">已处理</button> <button type="button" data-nid="' +
              n.id +
              '" data-nact="archived">归档</button>'
            : '<button type="button" data-nid="' +
              n.id +
              '" data-nact="archived">归档</button>';
      return (
        '<tr><td>' +
        n.id +
        '</td><td>' +
        escapeHtml(n.student_id) +
        '</td><td>' +
        escapeHtml(n.student_name || '') +
        '</td><td>' +
        escapeHtml(cat) +
        '</td><td>' +
        escapeHtml(st) +
        '</td><td>' +
        fmtTime(n.created_at) +
        '</td><td class="teacher-preview">' +
        escapeHtml(n.summary || '') +
        '<div class="teacher-notice-detail">' +
        escapeHtml(n.detail || '') +
        '</div></td><td>' +
        btns +
        '</td></tr>'
      );
    })
    .join('');
  noticesWrap.innerHTML =
    unreadHint +
    '<table class="teacher-table"><thead><tr><th>ID</th><th>学号</th><th>姓名</th><th>类别</th><th>状态</th><th>时间</th><th>摘要 / 详情</th><th>操作</th></tr></thead><tbody>' +
    rows +
    '</tbody></table>';
}

async function refreshNotices() {
  if (!noticesWrap) return;
  const uo = noticesUnreadOnly && noticesUnreadOnly.checked ? 'true' : 'false';
  const r = await fetch('/api/teacher/notices?unread_only=' + uo + '&limit=80');
  if (!r.ok) return;
  const data = await r.json();
  renderNotices(data);
}

async function refreshStats() {
  const r = await fetch('/api/teacher/stats/summary');
  if (!r.ok) return;
  const s = await r.json();
  statsSummary.innerHTML =
    '<p>累计事件：<strong>' +
    (s.total_events || 0) +
    '</strong>；参与学生（人次去重）：<strong>' +
    (s.active_users_all_time || 0) +
    '</strong></p>';
  const byDay = s.by_day || [];
  let dayRows = byDay
    .map(function (d) {
      return '<tr><td>' + escapeHtml(d.date) + '</td><td>' + d.count + '</td></tr>';
    })
    .join('');
  if (!dayRows) dayRows = '<tr><td colspan="2">暂无按日数据</td></tr>';
  const recent = s.recent || [];
  let recentRows = recent
    .map(function (x) {
      return (
        '<tr><td>' +
        escapeHtml(x.user_id) +
        '</td><td>' +
        escapeHtml(x.event) +
        '</td><td>' +
        fmtTime(x.ts) +
        '</td><td class="teacher-preview">' +
        escapeHtml(x.text_preview || '') +
        '</td></tr>'
      );
    })
    .join('');
  if (!recentRows) recentRows = '<tr><td colspan="4">暂无最近提问</td></tr>';
  statsRecent.innerHTML =
    '<h3>近 14 日提问量</h3><table class="teacher-table"><thead><tr><th>日期</th><th>次数</th></tr></thead><tbody>' +
    dayRows +
    '</tbody></table><h3>最近 30 条</h3><table class="teacher-table"><thead><tr><th>学号</th><th>类型</th><th>时间</th><th>摘要</th></tr></thead><tbody>' +
    recentRows +
    '</tbody></table>';
}

async function exportCsv() {
  const r = await fetch('/api/teacher/stats/export.csv');
  if (!r.ok) {
    alert('导出失败');
    return;
  }
  const blob = await r.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'course_analytics.csv';
  a.click();
  URL.revokeObjectURL(url);
}

async function uploadFile(file) {
  if (!file || !file.name.toLowerCase().endsWith('.pdf')) {
    uploadStatus.textContent = '请选择 PDF 文件';
    return;
  }
  uploadStatus.textContent = '上传中…';
  const fd = new FormData();
  fd.append('file', file);
  fd.append('kind', materialKind.value);
  const r = await fetch('/api/teacher/materials', { method: 'POST', body: fd });
  const data = await r.json().catch(function () {
    return {};
  });
  if (!r.ok) {
    uploadStatus.textContent = data.detail || JSON.stringify(data) || '上传失败';
    return;
  }
  uploadStatus.textContent = '已排队，任务 ID：' + (data.job_id || '') + '（后台处理中）';
  refreshJobs();
}

dropZone.addEventListener('dragover', function (e) {
  e.preventDefault();
  dropZone.classList.add('dragover');
});
dropZone.addEventListener('dragleave', function () {
  dropZone.classList.remove('dragover');
});
dropZone.addEventListener('drop', function (e) {
  e.preventDefault();
  dropZone.classList.remove('dragover');
  const f = e.dataTransfer.files[0];
  if (f) uploadFile(f);
});
fileInput.addEventListener('change', function () {
  const f = fileInput.files[0];
  if (f) uploadFile(f);
  fileInput.value = '';
});

document.getElementById('btnRefreshStats').addEventListener('click', refreshStats);
document.getElementById('btnExportCsv').addEventListener('click', exportCsv);

document.getElementById('btnAddReminder').addEventListener('click', async function () {
  const sid = (remStudentId.value || '').trim();
  const body = (remBody.value || '').trim();
  if (!sid || !body) return;
  const r = await fetch('/api/teacher/reminders', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ student_id: sid, body: body }),
  });
  if (r.ok) {
    remBody.value = '';
    refreshReminders();
  } else {
    const d = await r.json().catch(function () {
      return {};
    });
    alert(d.detail || '添加失败');
  }
});

function renderReminders(list) {
  if (!list || !list.length) {
    remindersList.innerHTML = '<p class="teacher-muted">暂无备忘</p>';
    return;
  }
  remindersList.innerHTML = list
    .map(function (r) {
      const done = r.resolved ? '已处理' : '待处理';
      const btnResolve =
        r.resolved ?
          '<button type="button" data-act="unresolve" data-id="' +
          r.id +
          '">标为待处理</button>'
        : '<button type="button" data-act="resolve" data-id="' + r.id + '">标为已处理</button>';
      const btnDel = '<button type="button" data-act="delete" data-id="' + r.id + '">删除</button>';
      return (
        '<div class="teacher-reminder-card" data-id="' +
        r.id +
        '"><div class="teacher-reminder-meta">' +
        escapeHtml(r.student_id) +
        ' · ' +
        fmtTime(r.created_at) +
        ' · ' +
        escapeHtml(r.source || 'manual') +
        ' · <span class="teacher-reminder-status">' +
        done +
        '</span></div><div class="teacher-reminder-body">' +
        escapeHtml(r.body) +
        '</div><div class="teacher-reminder-actions">' +
        btnResolve +
        ' ' +
        btnDel +
        '</div></div>'
      );
    })
    .join('');
}

remindersList.addEventListener('click', async function (e) {
  const t = e.target;
  if (t.tagName !== 'BUTTON') return;
  const id = parseInt(t.getAttribute('data-id'), 10);
  const act = t.getAttribute('data-act');
  if (act === 'resolve') {
    await fetch('/api/teacher/reminders/' + id, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ resolved: true }),
    });
    refreshReminders();
  } else if (act === 'unresolve') {
    await fetch('/api/teacher/reminders/' + id, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ resolved: false }),
    });
    refreshReminders();
  } else if (act === 'delete') {
    if (!confirm('确定删除？')) return;
    await fetch('/api/teacher/reminders/' + id, { method: 'DELETE' });
    refreshReminders();
  }
});

async function refreshReminders() {
  const inc = showResolvedReminders.checked ? 'true' : 'false';
  const r = await fetch('/api/teacher/reminders?include_resolved=' + inc);
  if (!r.ok) return;
  const data = await r.json();
  renderReminders(data.reminders || []);
}

showResolvedReminders.addEventListener('change', refreshReminders);

if (noticesWrap) {
  noticesWrap.addEventListener('click', async function (e) {
    const t = e.target;
    if (t.tagName !== 'BUTTON') return;
    const nid = parseInt(t.getAttribute('data-nid'), 10);
    const act = t.getAttribute('data-nact');
    if (!nid || !act) return;
    const statusMap = { read: 'read', done: 'done', archived: 'archived' };
    const status = statusMap[act];
    if (!status) return;
    await fetch('/api/teacher/notices/' + nid, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status: status }),
    });
    refreshNotices();
  });
}
if (btnRefreshNotices) btnRefreshNotices.addEventListener('click', refreshNotices);
if (noticesUnreadOnly) noticesUnreadOnly.addEventListener('change', refreshNotices);

function renderStatsJobs(jobs) {
  if (!statsJobsWrap) return;
  if (!jobs || !jobs.length) {
    statsJobsWrap.innerHTML = '<p class="teacher-muted">暂无后台统计任务</p>';
    return;
  }
  const rows = jobs
    .map(function (j) {
      const shortId = escapeHtml((j.id || '').slice(0, 8)) + '…';
      const viewBtn =
        j.status === 'done'
          ? '<button type="button" data-sjid="' + escapeHtml(j.id) + '">查看报告</button>'
          : j.status === 'error'
            ? '<button type="button" data-sjid="' + escapeHtml(j.id) + '">查看错误</button>'
            : '—';
      return (
        '<tr><td title="' +
        escapeHtml(j.id || '') +
        '"><code>' +
        shortId +
        '</code></td><td>' +
        escapeHtml(j.kind || '') +
        '</td><td>' +
        escapeHtml(j.status || '') +
        '</td><td>' +
        fmtTime(j.created_at) +
        '</td><td>' +
        viewBtn +
        '</td></tr>'
      );
    })
    .join('');
  statsJobsWrap.innerHTML =
    '<table class="teacher-table"><thead><tr><th>任务 ID</th><th>类型</th><th>状态</th><th>创建时间</th><th>操作</th></tr></thead><tbody>' +
    rows +
    '</tbody></table>';
}

async function refreshStatsJobs() {
  if (!statsJobsWrap) return;
  const r = await fetch('/api/teacher/stats-jobs');
  if (!r.ok) return;
  const d = await r.json();
  renderStatsJobs(d.jobs || []);
}

if (statsJobsWrap) {
  statsJobsWrap.addEventListener('click', async function (e) {
    const t = e.target;
    if (t.tagName !== 'BUTTON' || !t.getAttribute('data-sjid')) return;
    const id = t.getAttribute('data-sjid');
    if (!statsJobDetail) return;
    statsJobDetail.textContent = '加载中…';
    statsJobDetail.classList.add('teacher-muted');
    const r = await fetch('/api/teacher/stats-jobs/' + encodeURIComponent(id));
    if (!r.ok) {
      statsJobDetail.textContent = '加载失败';
      return;
    }
    const d = await r.json();
    statsJobDetail.textContent =
      d.result_markdown || d.error || '状态：' + (d.status || '') + '（尚无正文）';
    statsJobDetail.classList.remove('teacher-muted');
  });
}

if (btnQueueStatsJob) {
  btnQueueStatsJob.addEventListener('click', async function () {
    btnQueueStatsJob.disabled = true;
    try {
      const r = await fetch('/api/teacher/stats-jobs', { method: 'POST' });
      const d = await r.json().catch(function () {
        return {};
      });
      if (statsJobDetail) {
        statsJobDetail.textContent = r.ok
          ? '已排队。任务 ID：' + (d.job_id || '') + '。请稍后刷新列表，状态为 done 后可查看报告。'
          : '排队失败';
        statsJobDetail.classList.toggle('teacher-muted', r.ok);
      }
    } finally {
      btnQueueStatsJob.disabled = false;
      refreshStatsJobs();
    }
  });
}
if (btnRefreshStatsJobs) btnRefreshStatsJobs.addEventListener('click', refreshStatsJobs);

setInterval(refreshJobs, 8000);
setInterval(function () {
  if (statsJobsWrap && document.visibilityState === 'visible') refreshStatsJobs();
}, 15000);

document.addEventListener('DOMContentLoaded', function () {
  loadMeta();
  refreshJobs();
  refreshStats();
  refreshStatsJobs();
  refreshNotices();
  refreshReminders();
});
