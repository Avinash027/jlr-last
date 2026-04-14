/* ================================================================
   ADMIN COMMAND CENTER — admin.js
   Super Admin Dashboard Logic
================================================================ */

const API = '';

// ── Sidebar Logic ────────────────────────────────────────────────
window.toggleSidebar = function() {
    const sidebar = document.getElementById('sidebar');
    const icon = document.getElementById('toggleIcon');
    if (!sidebar || !icon) return;

    sidebar.classList.toggle('collapsed');
    
    if (sidebar.classList.contains('collapsed')) {
        icon.classList.replace('fa-chevron-left', 'fa-chevron-right');
        localStorage.setItem('sidebarCollapsed', 'true');
    } else {
        icon.classList.replace('fa-chevron-right', 'fa-chevron-left');
        localStorage.setItem('sidebarCollapsed', 'false');
    }
};

function initSidebar() {
    const isCollapsed = localStorage.getItem('sidebarCollapsed') === 'true';
    if (isCollapsed) {
        const sidebar = document.getElementById('sidebar');
        const icon = document.getElementById('toggleIcon');
        if (sidebar) sidebar.classList.add('collapsed');
        if (icon) icon.classList.replace('fa-chevron-left', 'fa-chevron-right');
    }
}

// ── Auth guard ──────────────────────────────────────────────────
(function () {
    const token = localStorage.getItem('token');
    const user = JSON.parse(localStorage.getItem('user') || '{}');
    if (!token || user.role !== 'CME') {
        alert('Access denied. CME only.');
        window.location.href = '/login';
    }
})();

// ── State ────────────────────────────────────────────────────────
const state = {
    users: {},   // { creator: [], approver: [], auditor: [], user: [] }
    editLogs: [],
    allVideos: [],
    loaded: {},
    currentUser: JSON.parse(localStorage.getItem('user') || '{}'),
};

// ── API helper ────────────────────────────────────────────────────
async function api(path, opts = {}) {
    const token = localStorage.getItem('token');
    opts.headers = Object.assign(
        { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' },
        opts.headers || {}
    );
    const res = await fetch(API + path, opts);
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || res.statusText);
    }
    return res.json();
}

// ── Clock ─────────────────────────────────────────────────────────
function startClock() {
    const el = document.getElementById('clockDisplay');
    function tick() {
        const now = new Date();
        el.textContent = now.toLocaleTimeString('en-GB', { hour12: false });
    }
    tick();
    setInterval(tick, 1000);
}

// ── Panel navigation ──────────────────────────────────────────────
const panelTitles = {
    overview: { title: 'CME Command Center', breadcrumb: 'JLR WES › CME › Overview' },
    gspas: { title: 'GSPAS Master', breadcrumb: 'JLR WES › CME › GSPAS Management' },
    tree: { title: 'Station Allotment', breadcrumb: 'JLR WES › CME › Station Allotment' },
    production: { title: 'Production / QA Staff', breadcrumb: 'JLR WES › CME › Production' },
    auditor: { title: 'Auditor Network', breadcrumb: 'JLR WES › CME › Auditors' },
    operators: { title: 'Qualified Personnel', breadcrumb: 'JLR WES › CME › Operators' },
    workers: { title: 'Direct Workers', breadcrumb: 'JLR WES › CME › Workers' },
    logs: { title: 'System Activity', breadcrumb: 'JLR WES › CME › Audit Logs' },
    videos: { title: 'Global WES Repository', breadcrumb: 'JLR WES › CME › WES Sheets' },
    stations: { title: 'Station Intelligence', breadcrumb: 'JLR WES › CME › Station Performance' },
    approvals: { title: 'Approval Queue', breadcrumb: 'JLR WES › CME › Approvals' },
    orphans: { title: 'Orphan Report', breadcrumb: 'JLR WES › CME › Orphan Records' },
};

function showPanel(name) {
    document.querySelectorAll('.content-panel').forEach(p => p.classList.remove('active'));
    document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
    const panelEl = document.getElementById(`panel-${name}`);
    if (!panelEl) return;
    panelEl.classList.add('active');
    const navEl = document.getElementById(`nav-${name}`);
    if (navEl) navEl.classList.add('active');
    const meta = panelTitles[name] || { title: name, breadcrumb: `JLR WES › ${name}` };
    document.getElementById('topBarTitle').textContent = meta.title;
    document.getElementById('topBarBreadcrumb').textContent = meta.breadcrumb;
    const rolePanels = ['production', 'auditor'];
    if (rolePanels.includes(name) && !state.loaded[name]) {
        loadRolePanel(name === 'production' ? 'Production' : 'Auditor');
    }
    if (name === 'gspas' && !state.loaded.gspas) loadGspasMaster();
    if (name === 'tree' && !state.loaded.tree) loadStationAllotment();
    if (name === 'operators' && !state.loaded.operators) loadOperatorsPanel();
    if (name === 'workers' && !state.loaded.workers) loadWorkersPanel();
    if (name === 'logs' && !state.loaded.logs) loadLogsPanel();
    if (name === 'videos' && !state.loaded.videos) loadVideosPanel();
    if (name === 'stations' && !state.loaded.stations) loadStationsGrid();
    if (name === 'approvals' && !state.loaded.approvals) loadApprovalsPanel();
    if (name === 'orphans' && !state.loaded.orphans) loadOrphansPanel();
}

// ── Toast ─────────────────────────────────────────────────────────
function showToast(msg, icon = '✅') {
    const el = document.getElementById('toast');
    el.innerHTML = `${icon} ${msg}`;
    el.classList.add('show');
    setTimeout(() => el.classList.remove('show'), 3000);
}

// ── Logout ────────────────────────────────────────────────────────
async function adminLogout() {
    if (typeof logout === 'function') {
        await logout();
    } else {
        localStorage.clear();
        window.location.href = '/login';
    }
}

// ── Helpers ───────────────────────────────────────────────────────
function fmtDate(iso) {
    if (!iso) return '—';
    try {
        return new Date(iso).toLocaleString('en-GB', {
            day: '2-digit', month: 'short', year: 'numeric',
            hour: '2-digit', minute: '2-digit'
        });
    } catch { return iso; }
}

function timeAgo(iso) {
    if (!iso) return '';
    const diff = Date.now() - new Date(iso).getTime();
    const mins = Math.floor(diff / 60000);
    if (mins < 1) return 'just now';
    if (mins < 60) return `${mins}m ago`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return `${hrs}h ago`;
    return `${Math.floor(hrs / 24)}d ago`;
}

function avatarLetter(nameOrUsername) {
    return (nameOrUsername || '?')[0].toUpperCase();
}

function roleAvatarClass(role) {
    const map = { creator: 'avatar-creator', approver: 'avatar-approver', auditor: 'avatar-auditor', user: 'avatar-user', CME: 'avatar-admin' };
    return map[role] || 'avatar-user';
}

function roleBadgeClass(role) {
    const map = { creator: 'badge-creator', approver: 'badge-approver', auditor: 'badge-auditor', user: 'badge-user', admin: 'badge-admin' };
    return map[role] || 'badge-user';
}

function roleCardClass(role) {
    const map = { creator: 'role-creator', approver: 'role-approver', auditor: 'role-auditor', user: 'role-user', CME: 'role-admin' };
    return map[role] || 'role-user';
}

// ── Activity icon ─────────────────────────────────────────────────
function activityIconFor(action) {
    if (!action) return { icon: '📌', cls: 'icon-viewed' };
    const a = action.toLowerCase();
    if (a.includes('creat') || a.includes('upload') || a.includes('process')) return { icon: '<i class="fa-solid fa-clapperboard"></i>', cls: 'icon-created' };
    if (a.includes('edit') || a.includes('update') || a.includes('modif')) return { icon: '<i class="fa-solid fa-pen"></i>', cls: 'icon-edited' };
    if (a.includes('audit') || a.includes('flag') || a.includes('ticket')) return { icon: '<i class="fa-solid fa-magnifying-glass"></i>', cls: 'icon-audited' };
    if (a.includes('approv') || a.includes('comment') || a.includes('review')) return { icon: '<i class="fa-solid fa-check"></i>', cls: 'icon-approved' };
    if (a.includes('login') || a.includes('logout')) return { icon: '<i class="fa-solid fa-lock"></i>', cls: 'icon-login' };
    return { icon: '<i class="fa-solid fa-thumbtack"></i>', cls: 'icon-viewed' };
}

// ── Truncate text ─────────────────────────────────────────────────
function truncate(str, n = 80) {
    if (!str) return '—';
    return str.length > n ? str.substring(0, n) + '…' : str;
}

// ── Build activity item for role timeline ─────────────────────────
function buildActivityItem(log, clickable = false) {
    const { icon, cls } = activityIconFor(log.action || log.description || '');
    const when = timeAgo(log.edited_at || log.created_at || log.timestamp);

    let chips = '';
    if (log.wes_number) chips += `<span class="meta-chip chip-wes">WES: ${log.wes_number}</span>`;
    if (log.step_number) chips += `<span class="meta-chip chip-station">Step ${log.step_number}</span>`;
    if (log.station_number) chips += `<span class="meta-chip chip-station">${log.station_number}</span>`;
    if (log.element_number) chips += `<span class="meta-chip chip-elem">${log.element_number}</span>`;

    const desc = log.action || log.description || 'System activity';
    const who = log.editor_name || log.approver_name || log.username || '';

    // Build detail snippet for quick preview
    let detailSnippet = '';
    if (log.comment) {
        const flagIcon = log.is_flagged ? '🚩 ' : '💬 ';
        detailSnippet = `<div class="activity-snippet">${flagIcon}"${truncate(log.comment, 100)}"</div>`;
    } else if (log.changes && Object.keys(log.changes).length > 0) {
        const fieldNames = Object.keys(log.changes).join(', ');
        detailSnippet = `<div class="activity-snippet">✏️ Changed: <strong>${fieldNames}</strong></div>`;
    } else if (log.step_title) {
        detailSnippet = `<div class="activity-snippet">📋 ${truncate(log.step_title, 100)}</div>`;
    }

    const clickAttr = clickable ? `onclick="expandActivity(this, ${JSON.stringify(JSON.stringify(log))})" style="cursor:pointer;"` : '';

    return `
    <div class="activity-item" ${clickAttr}>
        <div class="activity-icon ${cls}">${icon}</div>
        <div class="activity-details">
            <div class="activity-action">${desc}${who ? ' <span style="color:#64748b;font-weight:400">by ' + who + '</span>' : ''}</div>
            ${detailSnippet}
            <div class="activity-meta">${chips}<span class="chip-time">${fmtDate(log.edited_at || log.created_at || log.timestamp)}</span></div>
        </div>
        <div class="activity-time">${when}</div>
    </div>`;
}

// ── Expand activity item (inline) ─────────────────────────────────
function expandActivity(el, logJson) {
    const log = JSON.parse(logJson);
    // Toggle existing expansion
    const existing = el.querySelector('.activity-expansion');
    if (existing) { existing.remove(); return; }

    let html = '<div class="activity-expansion">';

    if (log.comment) {
        html += `
        <div class="exp-section">
            <div class="exp-label">${log.is_flagged ? '🚩 Flagged Comment' : '💬 Comment'}</div>
            <div class="exp-content">${log.comment}</div>
            ${log.step_id ? `<div class="exp-meta">Step ID: ${log.step_id}</div>` : ''}
        </div>`;
    }

    if (log.changes && Object.keys(log.changes).length > 0) {
        html += '<div class="exp-section">';
        for (const [field, change] of Object.entries(log.changes)) {
            html += `
            <div class="exp-field-row">
                <div class="exp-label">Field: <strong>${field}</strong> <span class="exp-lang">[${change.lang || 'en'}]</span></div>
                <div class="exp-diff-row">
                    <div class="exp-diff exp-old">
                        <div class="exp-diff-label">BEFORE</div>
                        <div class="exp-diff-text">${change.old || '<em style="opacity:0.4">empty</em>'}</div>
                    </div>
                    <div class="exp-arrow">→</div>
                    <div class="exp-diff exp-new">
                        <div class="exp-diff-label">AFTER</div>
                        <div class="exp-diff-text">${change.new || '<em style="opacity:0.4">empty</em>'}</div>
                    </div>
                </div>
            </div>`;
        }
        html += '</div>';
    }

    if (log.wes_number && !log.changes && !log.comment) {
        html += `<div class="exp-section">
            <div class="exp-label">WES</div>
            <div class="exp-content">${log.wes_number}${log.description ? ' — ' + log.description : ''}</div>
        </div>`;
    }

    if (!log.changes && !log.comment && !log.wes_number) {
        html += '<div class="exp-section"><div class="exp-content" style="opacity:0.5">No additional details available.</div></div>';
    }

    html += '</div>';
    el.insertAdjacentHTML('beforeend', html);
}

// ── Build operator card (2 buttons: View Activity | Assign) ────────
function buildOperatorCard(op) {
    const initials = avatarLetter(op.full_name || op.username);
    const assignedLabel = op.assignment_count > 0
        ? `▣ ${op.assignment_count} assigned`
        : '□ Not assigned';
    const trainedLabel = op.trained_wes > 0
        ? `✓ ${op.trained_wes} trained`
        : '0 trained';
    const stNum = op.station_number || '—';

    return `
    <div class="user-card role-user" id="card-${op._id}" data-name="${(op.full_name || op.username).toLowerCase()}">
        <div class="user-card-header">
            <div class="user-avatar avatar-user">${initials}</div>
            <div class="user-card-info">
                <div class="user-fullname">${op.full_name || '—'}</div>
                <div class="user-username">@${op.username} · ${op.qps_id || ''}</div>
            </div>
            <span class="user-role-badge badge-user" style="font-size:9px;background:rgba(245,158,11,.15);color:#fcd34d;border-color:rgba(245,158,11,.3)">${stNum}</span>
        </div>
        <div class="user-stats-row">
            <div class="user-stat">
                <span class="user-stat-val">${op.assignment_count}</span>
                <span class="user-stat-lbl">Assigned QPS</span>
            </div>
            <div class="user-stat">
                <span class="user-stat-val">${op.trained_wes}</span>
                <span class="user-stat-lbl">WES Trained</span>
            </div>
        </div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:6px">
            <button class="view-detail-btn" onclick="openUserDetail('${op._id}', 'operators')" style="margin:0;font-size:10px;padding:7px 4px">
                <i class="fa-solid fa-eye"></i> View Activity
            </button>
            <button class="view-detail-btn" onclick="openAssignModal('${op._id}', '${(op.full_name || op.username).replace(/'/g, '')}')" style="margin:0;font-size:10px;padding:7px 4px;background:rgba(245,158,11,0.12);color:#fcd34d;border-color:rgba(245,158,11,0.3)">
                <i class="fa-solid fa-thumbtack"></i> Assign
            </button>
        </div>
    </div>`;
}

// ── Build worker card (same as before, just View Activity) ────────
function buildWorkerCard(user, roleStats) {
    const initials = avatarLetter(user.full_name || user.username);
    return `
    <div class="user-card role-user" id="card-${user._id}" data-name="${(user.full_name || user.username).toLowerCase()}">
        <div class="user-card-header">
            <div class="user-avatar avatar-user">${initials}</div>
            <div class="user-card-info">
                <div class="user-fullname">${user.full_name || '—'}</div>
                <div class="user-username">@${user.username}</div>
            </div>
            <span class="user-role-badge badge-user">Worker</span>
        </div>
        <div class="user-stats-row">
            <div class="user-stat">
                <span class="user-stat-val">${user.trained_wes ?? 0}</span>
                <span class="user-stat-lbl">WES Trained</span>
            </div>
        </div>
        <button class="view-detail-btn" onclick="openUserDetail('${user._id}', 'workers')">
            <i class="fa-solid fa-eye"></i> View Full Activity
        </button>
    </div>`;
}

// ── Build generic role card (creator/approver/auditor) ────────
function buildUserCard(user, roleStats) {
    const initials = avatarLetter(user.full_name || user.username);
    const role = user.role || 'user';
    const videos = roleStats[user._id]?.videos || 0;
    const edits = roleStats[user._id]?.edits || 0;
    const comments = roleStats[user._id]?.comments || 0;

    return `
    <div class="user-card ${roleCardClass(role)}" id="card-${user._id}" data-name="${(user.full_name || user.username).toLowerCase()}">
        <div class="user-card-header">
            <div class="user-avatar ${roleAvatarClass(role)}">${initials}</div>
            <div class="user-card-info">
                <div class="user-fullname">${user.full_name || '—'}</div>
                <div class="user-username">@${user.username}</div>
            </div>
            <span class="user-role-badge ${roleBadgeClass(role)}">${role}</span>
        </div>
        <div class="user-stats-row">
            <div class="user-stat"><span class="user-stat-val">${videos}</span><span class="user-stat-lbl">Videos</span></div>
            <div class="user-stat"><span class="user-stat-val">${edits}</span><span class="user-stat-lbl">Edits</span></div>
            <div class="user-stat"><span class="user-stat-val">${comments}</span><span class="user-stat-lbl">Comments</span></div>
        </div>
        <button class="view-detail-btn" onclick="openUserDetail('${user._id}', '${role}')">
            <i class="fa-solid fa-eye"></i> View Full Activity
        </button>
    </div>`;
}

// ── OVERVIEW LOAD ─────────────────────────────────────────────────
async function loadOverview() {
    try {
        const data = await api('/admin/overview');

        document.getElementById('ov-total-users').textContent = data.total_users ?? '—';
        document.getElementById('ov-total-videos').textContent = data.total_videos ?? '—';
        document.getElementById('ov-total-edits').textContent = data.total_edits ?? '—';
        document.getElementById('ov-total-comments').textContent = data.total_comments ?? '—';
        document.getElementById('ov-flagged').textContent = data.flagged_issues ?? '—';
        document.getElementById('ov-stations').textContent = data.total_stations ?? '—';

        const roles = ['creator', 'approver', 'auditor'];
        roles.forEach(r => {
            const el = document.getElementById(`cnt-${r}`);
            if (el) el.textContent = data.role_counts?.[r] ?? '—';
        });
        const logsEl = document.getElementById('cnt-logs');
        if (logsEl) logsEl.textContent = data.total_edits ?? '—';
        const vidsEl = document.getElementById('cnt-videos');
        if (vidsEl) vidsEl.textContent = data.total_videos ?? '—';

        document.getElementById('ov-users-change').textContent = `Roles: ${roles.map(r => data.role_counts?.[r] ?? 0).join(' · ')}`;
        document.getElementById('ov-videos-change').textContent = `WES: ${data.total_videos ?? 0}`;


        const recentData = await api('/admin/edit-logs?limit=8');
        const recentLogs = recentData.logs || recentData || [];
        const logsContainer = document.getElementById('overviewRecentLogs');
        document.getElementById('recent-log-count').textContent = recentLogs.length;
        if (recentLogs.length === 0) {
            logsContainer.innerHTML = `<div class="no-activity"><span class="no-activity-icon"><i class="fa-solid fa-inbox"></i></span>No recent activity found</div>`;
        } else {
            logsContainer.innerHTML = recentLogs.map(l => buildActivityItem(l, true)).join('');
        }

    } catch (err) {
        console.error('Overview load error:', err);
        document.getElementById('overviewRecentLogs').innerHTML =
            `<div class="no-activity"><span class="no-activity-icon"><i class="fa-solid fa-triangle-exclamation"></i></span>Failed to load overview: ${err.message}</div>`;
    }
}

// ── OPERATORS PANEL ────────────────────────────────────────────
async function loadOperatorsPanel(force = false) {
    if (state.loaded.operators && !force) return;
    const grid = document.getElementById('grid-operators');
    if (!grid) return;
    grid.innerHTML = `<div class="loading-state" style="grid-column:1/-1"><div class="spinner"></div><span class="loading-text">Loading operators…</span></div>`;

    try {
        const data = await api('/admin/operators-list');
        const ops = data.operators || [];
        state.users['operators'] = ops;
        state.loaded.operators = true;

        const cnt = document.getElementById('cnt-operators');
        if (cnt) cnt.textContent = ops.length;
        const tc = document.getElementById('title-count-operators');
        if (tc) tc.textContent = ops.length;

        if (ops.length === 0) {
            grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1"><span class="empty-icon">👷</span><div class="empty-title">No operators found</div><div class="empty-desc">Run the migration script first</div></div>`;
            return;
        }
        grid.innerHTML = ops.map(op => buildOperatorCard(op)).join('');
    } catch (err) {
        grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1"><span class="empty-icon">⚠️</span><div class="empty-title">Failed to load operators</div><div class="empty-desc">${err.message}</div></div>`;
    }
}

// ── WORKERS PANEL ─────────────────────────────────────────────
async function loadWorkersPanel(force = false) {
    if (state.loaded.workers && !force) return;
    const grid = document.getElementById('grid-workers');
    if (!grid) return;
    grid.innerHTML = `<div class="loading-state" style="grid-column:1/-1"><div class="spinner"></div><span class="loading-text">Loading workers…</span></div>`;

    try {
        const data = await api('/admin/workers-list');
        const workers = data.workers || [];
        state.users['workers'] = workers;
        state.loaded.workers = true;

        const cnt = document.getElementById('cnt-workers');
        if (cnt) cnt.textContent = workers.length;
        const tc = document.getElementById('title-count-workers');
        if (tc) tc.textContent = workers.length;

        if (workers.length === 0) {
            grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1"><span class="empty-icon">👤</span><div class="empty-title">No workers found</div></div>`;
            return;
        }
        grid.innerHTML = workers.map(w => buildWorkerCard(w, {})).join('');
    } catch (err) {
        grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1"><span class="empty-icon">⚠️</span><div class="empty-title">Failed</div><div class="empty-desc">${err.message}</div></div>`;
    }
}

// ── ROLE PANEL (creator/approver/auditor) ─────────────────────────
async function loadRolePanel(role) {
    const grid = document.getElementById(`grid-${role}`);
    grid.innerHTML = `<div class="loading-state" style="grid-column:1/-1"><div class="spinner"></div><span class="loading-text">Loading ${role}s…</span></div>`;

    try {
        const data = await api(`/admin/users?role=${role}`);
        const users = data.users || data || [];
        const roleStats = data.stats || {};

        state.users[role] = users;
        state.loaded[role] = true;

        const cntEl = document.getElementById(`cnt-${role}`);
        if (cntEl) cntEl.textContent = users.length;
        const titleCnt = document.getElementById(`title-count-${role}`);
        if (titleCnt) titleCnt.textContent = users.length;

        if (users.length === 0) {
            grid.innerHTML = `
            <div class="empty-state" style="grid-column:1/-1">
                <span class="empty-icon">👤</span>
                <div class="empty-title">No ${role}s found</div>
                <div class="empty-desc">No users registered with this role yet</div>
            </div>`;
            return;
        }

        grid.innerHTML = users.map(u => buildUserCard(u, roleStats)).join('');

    } catch (err) {
        console.error(`Role panel load error [${role}]:`, err);
        grid.innerHTML = `
        <div class="empty-state" style="grid-column:1/-1">
            <span class="empty-icon">⚠️</span>
            <div class="empty-title">Failed to load ${role}s</div>
            <div class="empty-desc">${err.message}</div>
        </div>`;
    }
}

// ── Filter cards ─────────────────────────────────────────────────
function filterCards(panelName, query) {
    const q = query.toLowerCase().trim();
    const cards = document.querySelectorAll(`#grid-${panelName} .user-card`);
    cards.forEach(card => {
        const name = card.dataset.name || '';
        card.style.display = name.includes(q) ? '' : 'none';
    });
}

// ── USER DETAIL MODAL ─────────────────────────────────────────────
async function openUserDetail(userId, role) {
    document.getElementById('detailOverlay').classList.add('open');
    document.getElementById('detailActivityList').innerHTML =
        `<div class="loading-state"><div class="spinner"></div></div>`;

    const userArr = state.users[role] || [];
    const user = userArr.find(u => u._id === userId);

    if (user) {
        const initials = avatarLetter(user.full_name || user.username);
        const avatarEl = document.getElementById('detail-avatar');
        avatarEl.textContent = initials;
        avatarEl.className = `detail-avatar ${roleAvatarClass(role)}`;
        document.getElementById('detail-fullname').textContent = user.full_name || user.username;
        document.getElementById('detail-username').textContent = `@${user.username}`;
        const rb = document.getElementById('detail-role-badge');
        rb.textContent = role;
        rb.className = `user-role-badge ${roleBadgeClass(role)}`;
    }

    try {
        const data = await api(`/admin/user-activity/${userId}`);
        const edits = data.edits || [];
        const comments = data.comments || [];
        const videos = data.videos || [];
        const progress = data.progress || [];

        document.getElementById('ds-edits').textContent = edits.length;
        document.getElementById('ds-comments').textContent = comments.length;
        document.getElementById('ds-videos').textContent = videos.length;
        document.getElementById('ds-progress').textContent = progress.length;

        const timeline = [];

        edits.forEach(e => timeline.push({
            ...e,
            action: `Edited WES step${e.step_number ? ' #' + e.step_number : ''}`,
            description: `Edited step — WES: ${e.wes_number || '—'}`,
            sort_time: e.edited_at
        }));

        comments.forEach(c => timeline.push({
            ...c,
            action: c.is_flagged ? '🚩 Flagged a step with comment' : '💬 Added comment',
            description: `WES step comment${c.is_flagged ? ' (FLAGGED)' : ''}`,
            sort_time: c.created_at
        }));

        videos.forEach(v => timeline.push({
            ...v,
            action: '🎬 Uploaded / Created WES video',
            description: `WES video created — ${v.wes_number || v.filename || '—'}`,
            sort_time: v.uploaded_at
        }));

        progress.forEach(p => timeline.push({
            ...p,
            action: '👁 Viewed WES content',
            description: `Progress tracked`,
            sort_time: p.updated_at || p.created_at
        }));

        timeline.sort((a, b) => new Date(b.sort_time || 0) - new Date(a.sort_time || 0));

        const listEl = document.getElementById('detailActivityList');
        if (timeline.length === 0) {
            listEl.innerHTML = `<div class="no-activity"><span class="no-activity-icon">📭</span>No activity recorded for this user yet.</div>`;
        } else {
            listEl.innerHTML = timeline.map(l => buildActivityItem(l, true)).join('');
        }

    } catch (err) {
        document.getElementById('detailActivityList').innerHTML =
            `<div class="no-activity"><span class="no-activity-icon">⚠️</span>Failed to load activity: ${err.message}</div>`;
    }
}

function closeDetail(event) {
    if (event.target === document.getElementById('detailOverlay')) {
        document.getElementById('detailOverlay').classList.remove('open');
    }
}

// ── LOGS PANEL ────────────────────────────────────────────────────
async function loadLogsPanel() {
    const container = document.getElementById('logs-container');
    container.innerHTML = `<div class="loading-state"><div class="spinner"></div><span class="loading-text">Loading all activity logs…</span></div>`;

    try {
        const data = await api('/admin/edit-logs?limit=200');
        const logs = data.logs || data || [];
        state.editLogs = logs;
        state.loaded.logs = true;

        const cntEl = document.getElementById('title-count-logs');
        if (cntEl) cntEl.textContent = logs.length;
        const navCnt = document.getElementById('cnt-logs');
        if (navCnt) navCnt.textContent = logs.length;

        renderLogs(logs, container);

    } catch (err) {
        container.innerHTML =
            `<div class="empty-state"><span class="empty-icon">⚠️</span><div class="empty-title">Failed to load logs</div><div class="empty-desc">${err.message}</div></div>`;
    }
}

function renderLogs(logs, container) {
    if (logs.length === 0) {
        container.innerHTML = `<div class="empty-state"><span class="empty-icon">📭</span><div class="empty-title">No logs found</div></div>`;
        return;
    }

    const rows = logs.map((l, i) => {
        const { icon } = activityIconFor(l.action || 'edit');
        const wes = l.wes_number || '—';
        const stepNum = l.step_number ? `Step ${l.step_number}` : '—';
        const who = l.editor_name || l.username || '—';
        const when = timeAgo(l.edited_at || l.created_at);

        // Changed fields summary
        let changedFields = '—';
        if (l.changes && Object.keys(l.changes).length > 0) {
            changedFields = Object.keys(l.changes).map(k => `<span class="chip-field">${k}</span>`).join(' ');
        }

        const logJson = JSON.stringify(l).replace(/"/g, '&quot;');
        return `
        <tr class="log-row" onclick="openLogDetail(this, '${i}')" data-log="${logJson}" style="cursor:pointer;" title="Click to see what changed">
            <td style="color:#475569">${i + 1}</td>
            <td class="log-action">${icon} ${l.action || 'Edit'}</td>
            <td>${who}</td>
            <td><span class="meta-chip chip-wes" style="font-size:11px">${wes}</span></td>
            <td>${stepNum}</td>
            <td>${changedFields}</td>
            <td style="white-space:nowrap">${when}</td>
        </tr>
        <tr class="log-detail-row" id="log-detail-${i}" style="display:none">
            <td colspan="7">
                <div class="log-detail-panel" id="log-detail-panel-${i}"></div>
            </td>
        </tr>`;
    }).join('');

    container.innerHTML = `
    <table class="log-table">
        <thead><tr>
            <th>#</th>
            <th>Action</th>
            <th>By</th>
            <th>WES</th>
            <th>Step</th>
            <th>Changed Fields</th>
            <th>When</th>
        </tr></thead>
        <tbody>${rows}</tbody>
    </table>`;
}

function openLogDetail(rowEl, idx) {
    const detailRow = document.getElementById(`log-detail-${idx}`);
    const panel = document.getElementById(`log-detail-panel-${idx}`);
    const isOpen = detailRow.style.display !== 'none';

    // Close all other open detail rows
    document.querySelectorAll('.log-detail-row').forEach(r => r.style.display = 'none');
    document.querySelectorAll('.log-row.log-row-active').forEach(r => r.classList.remove('log-row-active'));

    if (isOpen) return; // Toggle off if clicking same

    rowEl.classList.add('log-row-active');
    detailRow.style.display = '';

    // Parse log data
    const log = JSON.parse(rowEl.dataset.log);
    let html = '<div class="log-detail-inner">';

    // Header
    html += `<div class="log-detail-title">
        <span>📋 Edit Details</span>
        <button class="log-close-btn" onclick="event.stopPropagation(); document.getElementById('log-detail-${idx}').style.display='none'; document.querySelectorAll('.log-row-active').forEach(r=>r.classList.remove('log-row-active'))">✕</button>
    </div>`;

    // Meta row
    html += `<div class="log-meta-row">`;
    if (log.wes_number) html += `<div class="log-meta-item"><span class="log-meta-lbl">WES</span><span class="log-meta-val chip-wes-inline">${log.wes_number}</span></div>`;
    if (log.step_number) html += `<div class="log-meta-item"><span class="log-meta-lbl">Step</span><span class="log-meta-val">#${log.step_number}</span></div>`;
    if (log.step_title) html += `<div class="log-meta-item"><span class="log-meta-lbl">Step Title</span><span class="log-meta-val">${truncate(log.step_title, 60)}</span></div>`;
    if (log.description) html += `<div class="log-meta-item"><span class="log-meta-lbl">Description</span><span class="log-meta-val">${truncate(log.description, 60)}</span></div>`;
    html += `<div class="log-meta-item"><span class="log-meta-lbl">Edited by</span><span class="log-meta-val">${log.editor_name || log.username || '—'}</span></div>`;
    html += `<div class="log-meta-item"><span class="log-meta-lbl">When</span><span class="log-meta-val">${fmtDate(log.edited_at)}</span></div>`;
    html += '</div>';

    // Changes diff
    if (log.changes && Object.keys(log.changes).length > 0) {
        html += '<div class="log-changes-title">📝 What Changed</div>';
        for (const [field, change] of Object.entries(log.changes)) {
            html += `
            <div class="log-change-block">
                <div class="log-change-header">
                    <span class="log-field-badge">${field}</span>
                    <span class="log-lang-badge">[${change.lang || 'en'}]</span>
                </div>
                <div class="log-diff-grid">
                    <div class="log-diff log-diff-old">
                        <div class="log-diff-label">⬅ BEFORE</div>
                        <div class="log-diff-content">${change.old || '<em style="opacity:0.4">was empty</em>'}</div>
                    </div>
                    <div class="log-diff log-diff-new">
                        <div class="log-diff-label">✅ AFTER</div>
                        <div class="log-diff-content">${change.new || '<em style="opacity:0.4">now empty</em>'}</div>
                    </div>
                </div>
            </div>`;
        }
    } else {
        html += '<div class="log-no-changes">No field-level change data stored for this log entry.</div>';
    }

    html += '</div>';
    panel.innerHTML = html;
}

function filterLogs(q) {
    if (!q.trim()) {
        renderLogs(state.editLogs, document.getElementById('logs-container'));
        return;
    }
    const filtered = state.editLogs.filter(l => {
        const hay = [l.action, l.editor_name, l.username, l.wes_number, l.step_number, l.step_title, l.element_number]
            .join(' ').toLowerCase();
        return hay.includes(q.toLowerCase());
    });
    renderLogs(filtered, document.getElementById('logs-container'));
}

// ── VIDEOS PANEL ─────────────────────────────────────────────────
async function loadVideosPanel() {
    const grid = document.getElementById('grid-videos');
    grid.innerHTML = `<div class="loading-state" style="grid-column:1/-1"><div class="spinner"></div></div>`;

    try {
        const data = await api('/admin/all-videos');
        const videos = data.videos || data || [];
        state.allVideos = videos;
        state.loaded.videos = true;

        const cntEl = document.getElementById('title-count-videos');
        if (cntEl) cntEl.textContent = videos.length;
        const navCnt = document.getElementById('cnt-videos');
        if (navCnt) navCnt.textContent = videos.length;

        renderVideoGrid(videos);

    } catch (err) {
        grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1"><span class="empty-icon">⚠️</span><div class="empty-title">Failed to load videos</div><div class="empty-desc">${err.message}</div></div>`;
    }
}

function renderVideoGrid(videos) {
    const grid = document.getElementById('grid-videos');
    if (videos.length === 0) {
        grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1"><span class="empty-icon">🎥</span><div class="empty-title">No WES videos found</div></div>`;
        return;
    }

    const statusColor = { approved: '#10b981', pending: '#f59e0b', flagged: '#ef4444' };
    const statusIcon = { approved: '✅', pending: '⏳', flagged: '🚩' };

    grid.innerHTML = videos.map(v => {
        const status = v.review_status || 'pending';
        const sc = statusColor[status] || '#64748b';
        const si = statusIcon[status] || '⏳';
        const steps = v.step_count ?? (v.steps || []).length;
        const station = v.station_number ? `<span class="meta-chip chip-station" style="font-size:10px">${v.station_number}</span>` : '';

        return `
    <div class="user-card role-creator video-card" data-name="${(v.wes_number || v.filename || '').toLowerCase()}">
        <div class="user-card-header">
            <div class="user-avatar avatar-creator" style="font-size:20px">🎥</div>
            <div class="user-card-info">
                <div class="user-fullname">${v.wes_number || 'No WES #'}</div>
                <div class="user-username" style="font-size:10px">${v.filename || '—'}</div>
            </div>
            <span style="font-size:11px;color:${sc};font-weight:700">${si} ${status}</span>
        </div>
        <div class="user-stats-row">
            <div class="user-stat">
                <span class="user-stat-val">${steps}</span>
                <span class="user-stat-lbl">Steps</span>
            </div>
            <div class="user-stat">
                <span class="user-stat-val" style="font-size:11px">${v.detected_language || '?'}</span>
                <span class="user-stat-lbl">Language</span>
            </div>
            <div class="user-stat">
                <span class="user-stat-val" style="font-size:11px">${timeAgo(v.uploaded_at)}</span>
                <span class="user-stat-lbl">Uploaded</span>
            </div>
        </div>
        <div style="margin: 8px 0 6px; display:flex; align-items:center; gap:6px; flex-wrap:wrap">
            ${station}
            <span style="font-size:10px;color:#475569">by <span style="color:#a5b4fc">${v.uploaded_by || '—'}</span></span>
        </div>
        <button class="view-detail-btn" style="margin-top:6px" onclick="openWESViewer('${v._id}', '${v.wes_number || 'WES'}')">
            📋 View Full WES
        </button>
    </div>`;
    }).join('');
}

function filterVideos(q) {
    const cards = document.querySelectorAll('#grid-videos .user-card');
    const ql = q.toLowerCase();
    cards.forEach(c => {
        const name = c.dataset.name || '';
        c.style.display = name.includes(ql) ? '' : 'none';
    });
}

// ── WES VIEWER MODAL ─────────────────────────────────────────────
async function openWESViewer(videoId, wesNumber) {
    const overlay = document.getElementById('wesViewerOverlay');
    const body = document.getElementById('wesViewerBody');
    overlay.classList.add('open');
    document.getElementById('wesViewerTitle').textContent = `📋 ${wesNumber}`;
    body.innerHTML = `<div class="loading-state"><div class="spinner"></div><span class="loading-text">Loading WES data…</span></div>`;

    try {
        const wes = await api(`/admin/video-detail/${videoId}`);
        renderWESViewer(wes, body);
    } catch (err) {
        body.innerHTML = `<div class="no-activity"><span class="no-activity-icon">⚠️</span>Failed to load WES: ${err.message}</div>`;
    }
}

function closeWESViewer(event) {
    if (!event || event.target === document.getElementById('wesViewerOverlay') || event.currentTarget.classList.contains('detail-close')) {
        document.getElementById('wesViewerOverlay').classList.remove('open');
    }
}

function renderWESViewer(wes, container) {
    const statusColor = { approved: '#10b981', pending: '#f59e0b', flagged: '#ef4444' };
    const sc = statusColor[wes.review_status] || '#64748b';

    let html = `
    <div class="wes-meta-header">
        <div class="wes-meta-grid">
            <div class="wes-meta-item"><span class="wes-meta-lbl">WES Number</span><span class="wes-meta-val wes-num-big">${wes.wes_number || '—'}</span></div>
            <div class="wes-meta-item"><span class="wes-meta-lbl">Station</span><span class="wes-meta-val">${wes.station_number || '—'}${wes.station_name ? ' · ' + wes.station_name : ''}</span></div>
            <div class="wes-meta-item"><span class="wes-meta-lbl">Language</span><span class="wes-meta-val">${wes.detected_language || 'multilingual'}</span></div>
            <div class="wes-meta-item"><span class="wes-meta-lbl">Status</span><span class="wes-meta-val" style="color:${sc}">● ${wes.review_status || 'pending'}</span></div>
            <div class="wes-meta-item"><span class="wes-meta-lbl">Uploaded By</span><span class="wes-meta-val">${wes.uploaded_by || '—'}</span></div>
            <div class="wes-meta-item"><span class="wes-meta-lbl">Uploaded At</span><span class="wes-meta-val">${fmtDate(wes.uploaded_at)}</span></div>
            <div class="wes-meta-item" style="grid-column:1/-1"><span class="wes-meta-lbl">Description</span><span class="wes-meta-val" style="color:#e2e8f0">${wes.description || '—'}</span></div>
        </div>
        <div class="wes-step-count-badge">${wes.step_count} Steps</div>
    </div>`;

    if (!wes.steps || wes.steps.length === 0) {
        html += `<div class="no-activity" style="padding:40px"><span class="no-activity-icon">📭</span>No steps found for this WES.</div>`;
    } else {
        html += '<div class="wes-steps-list">';
        wes.steps.forEach(step => {
            const auditBadge = step.audit_status === 'approved'
                ? `<span class="step-audit-badge audit-approved">✅ Audited by ${step.audited_by || '?'}</span>`
                : `<span class="step-audit-badge audit-pending">⏳ Pending Audit</span>`;

            const editBadge = step.edit_count > 0
                ? `<span class="step-edit-badge">✏️ ${step.edit_count} edit${step.edit_count > 1 ? 's' : ''}</span>`
                : '';

            const commentsHtml = step.comments && step.comments.length > 0
                ? `<div class="step-comments-section">
                    <div class="step-comments-title">💬 ${step.comments.length} Comment${step.comments.length > 1 ? 's' : ''}</div>
                    ${step.comments.map(c => `
                    <div class="step-comment-item ${c.is_flagged ? 'comment-flagged' : ''}">
                        <span class="comment-flag">${c.is_flagged ? '🚩' : '💬'}</span>
                        <div>
                            <div class="comment-text">"${c.comment}"</div>
                            <div class="comment-meta">by ${c.by} · ${fmtDate(c.created_at)}</div>
                        </div>
                    </div>`).join('')}
                </div>`
                : '';

            // Duration
            const dur = step.end_time - step.start_time;
            const durStr = dur > 0 ? `${dur.toFixed(1)}s` : '';

            html += `
            <div class="wes-step-card">
                <div class="wes-step-header">
                    <div class="wes-step-number">Step ${step.step_number}</div>
                    <div class="wes-step-badges">
                        ${auditBadge}
                        ${editBadge}
                        ${durStr ? `<span class="step-dur-badge">⏱ ${durStr}</span>` : ''}
                    </div>
                </div>
                <div class="wes-step-langs">
                    ${renderLangBlock(step, 'en', '🇬🇧 English')}
                    ${renderLangBlock(step, 'hi', '🇮🇳 Hindi')}
                    ${renderLangBlock(step, 'mr', '📍 Marathi')}
                </div>
                ${commentsHtml}
            </div>`;
        });
        html += '</div>';
    }

    container.innerHTML = html;
}

function renderLangBlock(step, lang, label) {
    const what = (step.what && step.what[lang]) ? step.what[lang] : null;
    const how = (step.how && step.how[lang]) ? step.how[lang] : null;
    const why = (step.why && step.why[lang]) ? step.why[lang] : null;
    if (!what && !how && !why) return '';
    return `
    <div class="step-lang-block">
        <div class="step-lang-label">${label}</div>
        ${what ? `<div class="step-field"><span class="step-field-lbl">WHAT</span><div class="step-field-val">${what}</div></div>` : ''}
        ${how ? `<div class="step-field"><span class="step-field-lbl">HOW</span><div class="step-field-val">${how}</div></div>` : ''}
        ${why ? `<div class="step-field"><span class="step-field-lbl">WHY</span><div class="step-field-val">${why}</div></div>` : ''}
    </div>`;
}

// ── INIT ──────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
    initSidebar();
    startClock();
    loadOverview();
});

function handleLogout() {
    if (confirm('Are you sure you want to logout?')) {
        localStorage.removeItem('token');
        localStorage.removeItem('user');
        window.location.href = '/login.html';
    }
}

// ================================================================
//  STATION INTELLIGENCE
// ================================================================

const healthIcon = { healthy: '✅', warning: '🚨', 'in-progress': '🟡', pending: '⏳', empty: '○' };
const healthBarColor = { healthy: '#10b981', warning: '#ef4444', 'in-progress': '#f59e0b', pending: '#6366f1', empty: '#334155' };

async function loadStationsGrid(force = false) {
    if (state.loaded.stations && !force) return;
    const grid = document.getElementById('stationGrid');
    grid.innerHTML = `<div class="loading-state" style="grid-column:1/-1"><div class="spinner"></div><span class="loading-text">Loading station intelligence…</span></div>`;
    document.getElementById('stationDetailPane').style.display = 'none';

    try {
        const data = await api('/admin/stations-grid');
        state.allStations = data.stations || [];
        state.loaded.stations = true;
        const cnt = document.getElementById('title-count-stations');
        if (cnt) cnt.textContent = state.allStations.length;
        renderStationGrid(state.allStations);
    } catch (err) {
        grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1"><span class="empty-icon">⚠️</span><div class="empty-title">Failed to load stations</div><div class="empty-desc">${err.message}</div></div>`;
    }
}

function renderStationGrid(stations) {
    const grid = document.getElementById('stationGrid');
    if (!stations.length) {
        grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1"><span class="empty-icon">🏭</span><div class="empty-title">No stations found</div></div>`;
        return;
    }

    grid.innerHTML = stations.map(st => {
        const pct = st.total_processes > 0 ? Math.round(st.wes_done / st.total_processes * 100) : 0;
        const barColor = healthBarColor[st.health] || '#6366f1';
        const icon = healthIcon[st.health] || '⏳';

        return `
        <div class="station-tile health-${st.health}" id="tile-${st.id}" onclick="openStationDetail('${st.id}', '${st.station_number}')">
            <div class="station-tile-health">${icon}</div>
            <div class="station-tile-num">${st.station_number}</div>
            <div class="station-tile-name" title="${st.station_name}">${st.station_name}</div>
            <div class="station-tile-bar">
                <div class="station-tile-bar-fill" style="width:${pct}%;background:${barColor}"></div>
            </div>
            <div class="station-tile-stats">
                <div class="station-tile-stat">
                    <span class="station-tile-stat-val">${st.wes_done}/${st.total_processes}</span>
                    <span class="station-tile-stat-lbl">WES</span>
                </div>
                <div class="station-tile-stat">
                    <span class="station-tile-stat-val">${st.wes_approved}</span>
                    <span class="station-tile-stat-lbl">OK</span>
                </div>
                <div class="station-tile-stat">
                    <span class="station-tile-stat-val" style="color:${st.wes_flagged > 0 ? '#ef4444' : '#e2e8f0'}">${st.wes_flagged}</span>
                    <span class="station-tile-stat-lbl">Flag</span>
                </div>
                <div class="station-tile-stat">
                    <span class="station-tile-stat-val">${st.avg_training_pct}%</span>
                    <span class="station-tile-stat-lbl">Train</span>
                </div>
            </div>
        </div>`;
    }).join('');
}

let currentStationId = null;

async function openStationDetail(stationId, stationNum) {
    // Toggle active on tile
    document.querySelectorAll('.station-tile').forEach(t => t.classList.remove('active-station'));
    const tile = document.getElementById(`tile-${stationId}`);

    // If clicking same station again, collapse it
    if (currentStationId === stationId) {
        currentStationId = null;
        document.getElementById('stationDetailPane').style.display = 'none';
        return;
    }

    currentStationId = stationId;
    if (tile) tile.classList.add('active-station');

    const pane = document.getElementById('stationDetailPane');
    pane.style.display = 'block';
    pane.innerHTML = `<div class="station-detail-pane"><div class="loading-state" style="padding:30px"><div class="spinner"></div><span class="loading-text">Loading ${stationNum} intelligence…</span></div></div>`;

    // Scroll to detail pane
    setTimeout(() => pane.scrollIntoView({ behavior: 'smooth', block: 'start' }), 100);

    try {
        const data = await api(`/admin/station-intelligence/${stationId}`);
        pane.innerHTML = renderStationDetail(data);
    } catch (err) {
        pane.innerHTML = `<div class="station-detail-pane"><div class="no-activity" style="padding:30px"><span class="no-activity-icon">⚠️</span>Failed: ${err.message}</div></div>`;
    }
}

function renderStationDetail(data) {
    const st = data.station;
    const sm = data.summary;
    const tree = data.gspas_tree || [];

    const flagChip = sm.wes_flagged > 0
        ? `<span class="ssum-chip ssum-flag">🚩 ${sm.wes_flagged} Flagged</span>`
        : '';

    let html = `
    <div class="station-detail-pane">
        <div class="station-detail-header">
            <div>
                <div class="station-detail-title">🏭 ${st.station_number} — ${st.station_name}</div>
                <div class="station-detail-sub">${st.line} · ${st.area} · ${st.status}</div>
            </div>
            <div class="station-summary-chips">
                <span class="ssum-chip ssum-total">📌 ${sm.total_processes} Total WES</span>
                <span class="ssum-chip ssum-done">🎥 ${sm.wes_done} Done</span>
                <span class="ssum-chip ssum-approv">✅ ${sm.wes_approved} Approved</span>
                ${flagChip}
                <span class="ssum-chip ssum-ops">👷 ${sm.operator_count} Operators</span>
            </div>
        </div>`;

    if (tree.length === 0) {
        html += `<div class="no-ops-msg">No GSPAS / process data found for this station.</div>`;
    } else {
        tree.forEach((gspas, gi) => {
            const gspasId = `gspas-${gi}`;
            html += `
            <div class="gspas-block">
                <div class="gspas-header" id="${gspasId}-hdr" onclick="toggleGspas('${gspasId}')">
                    <div class="gspas-left">
                        <div class="gspas-icon">📄</div>
                        <div>
                            <div class="gspas-label">${gspas.gspas_number}</div>
                            <div class="gspas-meta">${gspas.model} ${gspas.variant} · ${gspas.revision}</div>
                        </div>
                    </div>
                    <div class="gspas-right">
                        <span class="gspas-badge">${gspas.wes_done}/${gspas.total_wes} WES done</span>
                        <span class="gspas-badge" style="background:rgba(16,185,129,0.12);color:#6ee7b7;border-color:rgba(16,185,129,0.2)">✅ ${gspas.wes_approved} approved</span>
                        <span class="gspas-chevron">▶</span>
                    </div>
                </div>
                <div class="gspas-body" id="${gspasId}-body">`;

            if (!gspas.qps_list || gspas.qps_list.length === 0) {
                html += `<div class="no-ops-msg">No operators assigned to this GSPAS.</div>`;
            } else {
                gspas.qps_list.forEach((qps, qi) => {
                    const qpsId = `${gspasId}-qps-${qi}`;
                    const trainedLabel = `${qps.op_trained_wes}/${qps.total_wes} trained`;

                    html += `
                    <div class="qps-block">
                        <div class="qps-header" id="${qpsId}-hdr" onclick="toggleQps('${qpsId}')">
                            <div class="qps-left">
                                <div class="qps-icon">👷</div>
                                <div>
                                    <div class="qps-id-label">${qps.qps_id}</div>
                                    <div class="qps-name">${qps.operator_name} · ${qps.qualification_level}</div>
                                </div>
                            </div>
                            <div class="qps-right">
                                <span class="qps-wes-badge">${qps.wes_done}/${qps.total_wes} WES done</span>
                                <span class="qps-train-badge">📚 ${trainedLabel}</span>
                                <span class="qps-chevron">▶</span>
                            </div>
                        </div>
                        <div class="qps-body" id="${qpsId}-body">`;

                    if (!qps.wes_list || qps.wes_list.length === 0) {
                        html += `<div class="no-ops-msg">No WES assigned.</div>`;
                    } else {
                        // Column headers
                        html += `
                        <div class="wes-row-header">
                            <span>WES #</span>
                            <span>Description</span>
                            <span>Status</span>
                            <span>Training</span>
                            <span>Audit</span>
                            <span>Flags</span>
                        </div>`;

                        qps.wes_list.forEach(wes => {
                            const statusClass = `status-${wes.status.replace('_', '-')}`;
                            const trainPct = wes.training_pct || 0;
                            const trainLabel = wes.has_video
                                ? `${wes.trained_users}/${wes.total_users}`
                                : `—`;

                            const auditCell = wes.has_video
                                ? (wes.audit_status === 'fully_audited' ? '✅ Audited'
                                    : wes.audit_status === 'partially_audited' ? '🔍 Partial'
                                        : '⏳ Not audited')
                                : '—';

                            const auditStyle = wes.audit_status === 'fully_audited'
                                ? 'color:#10b981'
                                : wes.audit_status === 'partially_audited'
                                    ? 'color:#f59e0b' : '';

                            const flagCell = wes.flagged_count > 0
                                ? `🚩 ${wes.flagged_count}`
                                : `<span style="color:#334155">—</span>`;

                            const opTrainIcon = wes.op_trained
                                ? `<span title="This operator trained" style="color:#10b981;margin-left:3px;font-size:10px">✓</span>`
                                : '';

                            html += `
                            <div class="wes-intel-row">
                                <div class="wes-num-cell">${wes.wes_number}${opTrainIcon}</div>
                                <div class="wes-desc-cell" title="${wes.description}">${wes.description}</div>
                                <div class="wes-status-cell">
                                    <span class="wes-status-pill ${statusClass}">${wes.status_label}</span>
                                </div>
                                <div class="wes-training-cell">
                                    ${wes.has_video ? `
                                    <div class="train-bar"><div class="train-bar-fill" style="width:${trainPct}%"></div></div>
                                    <span class="train-pct">${trainLabel}</span>` : `<span class="train-pct">—</span>`}
                                </div>
                                <div class="wes-audit-cell" style="${auditStyle}">${auditCell}</div>
                                <div class="wes-flag-cell">${flagCell}</div>
                            </div>`;
                        });
                    }

                    html += `</div></div>`; // close qps-body + qps-block
                });
            }

            html += `</div></div>`; // close gspas-body + gspas-block
        });
    }

    html += `</div>`; // close station-detail-pane
    return html;
}

function toggleGspas(id) {
    const hdr = document.getElementById(`${id}-hdr`);
    const body = document.getElementById(`${id}-body`);
    if (!hdr || !body) return;
    const isOpen = body.classList.contains('open');
    body.classList.toggle('open', !isOpen);
    hdr.classList.toggle('open', !isOpen);
}

function toggleQps(id) {
    const hdr = document.getElementById(`${id}-hdr`);
    const body = document.getElementById(`${id}-body`);
    if (!hdr || !body) return;
    const isOpen = body.classList.contains('open');
    body.classList.toggle('open', !isOpen);
    hdr.classList.toggle('open', !isOpen);
}

// ═══════════════════════════════════════════════════════════
//  ASSIGN MODAL — 3-step wizard
// ═══════════════════════════════════════════════════════════
let _assignModalOperatorId = null;
let _assignModalOperatorName = '';
let _assignAllStations = [];           // [{id, station_number, station_name, qps_list}]
let _assignSelectedStations = new Set(); // station ids selected in step 1
let _assignSelectedQPS = [];           // [{station_id, qps_id}]
let _assignSelectedWorkingStations = new Set();

async function openAssignModal(operatorId, operatorName) {
    _assignModalOperatorId = operatorId;
    _assignModalOperatorName = operatorName;
    _assignSelectedStations = new Set();
    _assignSelectedQPS = [];
    _assignSelectedWorkingStations = new Set();

    // Show modal backdrop
    let modal = document.getElementById('assignModal');
    if (!modal) {
        modal = document.createElement('div');
        modal.id = 'assignModal';
        modal.innerHTML = _buildAssignModalHTML();
        document.body.appendChild(modal);
    } else {
        modal.querySelector('.assign-modal-inner').innerHTML = _assignModalStepHTML(1);
    }
    modal.style.display = 'flex';

    // Load existing assignments to pre-tick
    try {
        const existing = await api(`/admin/operator-assignments/${operatorId}`);
        // Pre-select existing assigned stations
        (existing.assignments || []).forEach(a => {
            _assignSelectedStations.add(a.station_id);
        });
        (existing.working_station_ids || []).forEach(id => _assignSelectedWorkingStations.add(id));
    } catch (_) { }

    // Load all stations
    try {
        const data = await api('/admin/stations-for-assign');
        _assignAllStations = data.stations || [];
    } catch (e) {
        _assignAllStations = [];
    }

    _renderAssignStep1();
}

function _buildAssignModalHTML() {
    return `
    <div class="assign-modal-backdrop" onclick="closeAssignModal(event)">
        <div class="assign-modal-inner" onclick="event.stopPropagation()">
            <!-- content injected by step renders -->
        </div>
    </div>`;
}

function _assignModalStepHTML(step) { return ''; } // placeholder

function _renderAssignStep1() {
    const inner = document.querySelector('#assignModal .assign-modal-inner');
    if (!inner) return;

    const stationsHtml = _assignAllStations.map(st => {
        const checked = _assignSelectedStations.has(st.id) ? 'checked' : '';
        return `
        <label class="assign-check-row">
            <input type="checkbox" class="assign-st-cb" value="${st.id}"
                   data-st-num="${st.station_number}" data-st-name="${st.station_name}"
                   ${checked} onchange="toggleAssignStation(this)">
            <span class="assign-check-label">
                <strong>${st.station_number}</strong>
                <span style="color:#94a3b8;font-size:11px">${st.station_name}</span>
            </span>
        </label>`;
    }).join('');

    inner.innerHTML = `
    <div class="assign-modal-header">
        <div>
            <div class="assign-modal-title">📌 Assign — ${_assignModalOperatorName}</div>
            <div class="assign-modal-sub">Step 1 of 2 — Select Training Stations</div>
        </div>
        <button onclick="closeAssignModal()" class="assign-close-btn">✕</button>
    </div>
    <div class="assign-step-body">
        <div class="assign-section-label">Select stations to assign for training</div>
        <div class="assign-check-grid">${stationsHtml}</div>
    </div>
    <div class="assign-modal-footer">
        <button onclick="closeAssignModal()" class="assign-btn-cancel">Cancel</button>
        <button onclick="_renderAssignStep2()" class="assign-btn-next">Next →</button>
    </div>`;
}

function toggleAssignStation(cb) {
    if (cb.checked) {
        _assignSelectedStations.add(cb.value);
    } else {
        _assignSelectedStations.delete(cb.value);
    }
}

function _renderAssignStep2() {
    // Collect currently checked stations from DOM
    document.querySelectorAll('.assign-st-cb:checked').forEach(cb => _assignSelectedStations.add(cb.value));
    document.querySelectorAll('.assign-st-cb:not(:checked)').forEach(cb => _assignSelectedStations.delete(cb.value));

    const inner = document.querySelector('#assignModal .assign-modal-inner');
    if (!inner) return;

    const selectedStObjs = _assignAllStations.filter(s => _assignSelectedStations.has(s.id));

    // QPS section  
    let qpsHtml = '';
    selectedStObjs.forEach(st => {
        qpsHtml += `<div class="assign-sub-section">
            <div class="assign-sub-label">${st.station_number} — ${st.station_name}</div>
            <div class="assign-check-grid">
            ${(st.qps_list || []).map(q => {
            const key = `${st.id}||${q.qps_id}`;
            const alreadyChecked = _assignSelectedQPS.find(a => a.station_id === st.id && a.qps_id === q.qps_id);
            return `<label class="assign-check-row">
                    <input type="checkbox" class="assign-qps-cb" value="${key}" ${alreadyChecked ? 'checked' : ''}>
                    <span class="assign-check-label">
                        <strong>${q.qps_id}</strong>
                        <span style="color:#94a3b8;font-size:11px">${q.operator_name}</span>
                    </span>
                </label>`;
        }).join('')}
            </div>
        </div>`;
    });

    // Working station section
    const workingHtml = _assignAllStations.map(st => {
        const checked = _assignSelectedWorkingStations.has(st.id) ? 'checked' : '';
        return `<label class="assign-check-row">
            <input type="checkbox" class="assign-ws-cb" value="${st.id}" ${checked}>
            <span class="assign-check-label">
                <strong>${st.station_number}</strong>
                <span style="color:#94a3b8;font-size:11px">${st.station_name}</span>
            </span>
        </label>`;
    }).join('');

    inner.innerHTML = `
    <div class="assign-modal-header">
        <div>
            <div class="assign-modal-title">📌 Assign — ${_assignModalOperatorName}</div>
            <div class="assign-modal-sub">Step 2 of 2 — Select QPS, Working Station & Deadline</div>
        </div>
        <button onclick="closeAssignModal()" class="assign-close-btn">✕</button>
    </div>
    <div class="assign-step-body">
        ${selectedStObjs.length === 0
            ? `<div style="color:#f87171;padding:24px;text-align:center">No stations selected. Go back and pick at least one.</div>`
            : `<div class="assign-section-label">📋 Training QPS (select which QPS to train on)</div>${qpsHtml}`
        }
        <div class="assign-section-label" style="margin-top:20px">🏭 Working Station (physical work location)</div>
        <div class="assign-check-grid">${workingHtml}</div>
        <div class="assign-section-label" style="margin-top:20px">📅 Training Deadline <span style="color:#64748b;font-size:10px">(Optional)</span></div>
        <input type="date" id="assignDeadlineInput" class="assign-date-input"
               style="width:220px;padding:8px 12px;border-radius:8px;border:1px solid rgba(255,255,255,0.15);background:rgba(255,255,255,0.05);color:#f1f5f9;font-size:13px">
    </div>
    <div class="assign-modal-footer">
        <button onclick="_renderAssignStep1()" class="assign-btn-cancel">← Back</button>
        <button onclick="submitAssignment()" class="assign-btn-next" style="background:linear-gradient(135deg,#10b981,#059669)">✓ Assign</button>
    </div>`;
}

async function submitAssignment() {
    // Collect QPS selections
    const qpsSelections = [];
    document.querySelectorAll('.assign-qps-cb:checked').forEach(cb => {
        const [stId, qpsId] = cb.value.split('||');
        qpsSelections.push({ station_id: stId, qps_id: qpsId });
    });

    // Collect working stations
    const workingStations = [];
    document.querySelectorAll('.assign-ws-cb:checked').forEach(cb => workingStations.push(cb.value));

    // Deadline
    const deadlineEl = document.getElementById('assignDeadlineInput');
    const deadline = deadlineEl && deadlineEl.value ? deadlineEl.value + 'T00:00:00' : null;

    const btn = document.querySelector('#assignModal .assign-btn-next');
    if (btn) { btn.disabled = true; btn.textContent = '⏳ Saving…'; }

    try {
        await api('/admin/assign-operator', {
            method: 'POST',
            body: JSON.stringify({
                operator_user_id: _assignModalOperatorId,
                training_assignments: qpsSelections,
                working_station_ids: workingStations,
                deadline,
            }),
        });
        closeAssignModal();
        showToast(`✓ Assigned ${qpsSelections.length} QPS to ${_assignModalOperatorName}`, '📌');
        // Refresh operators panel to show updated counts
        state.loaded.operators = false;
        loadOperatorsPanel(true);
    } catch (e) {
        showToast(`Failed: ${e.message}`, '❌');
        if (btn) { btn.disabled = false; btn.textContent = '✓ Assign'; }
    }
}

function closeAssignModal(event) {
    if (event && event.target !== document.querySelector('#assignModal .assign-modal-backdrop')) return;
    const m = document.getElementById('assignModal');
    if (m) m.style.display = 'none';
}

// ═══════════════════════════════════════════════════════════
//  GSPAS MASTER MANAGEMENT (Feature 3)
// ═══════════════════════════════════════════════════════════

async function loadGspasMaster() {
    state.loaded.gspas = true;
    loadGspasList();
}

async function loadGspasList() {
    const tbody = document.getElementById('gspas-tbody');
    const status = document.getElementById('gspas-status-filter').value;
    const cnt = document.getElementById('md-cnt-gspas');

    try {
        const list = await api(`/erp/gspas?status=${status}`);
        if (cnt) cnt.textContent = list.length;
        if (list.length === 0) {
            tbody.innerHTML = '<tr><td colspan="9" style="text-align:center;padding:32px;color:#94a3b8">No GSPAS records found.</td></tr>';
            return;
        }

        tbody.innerHTML = list.map(g => `
            <tr>
                <td style="font-weight:600;color:#f1f5f9">${g.gspas_number}</td>
                <td>${truncate(g.process_title, 40)}</td>
                <td><span class="meta-chip chip-station" style="background:rgba(99,102,241,0.1);color:#818cf8">${g.model || '—'}</span></td>
                <td>${g.line_code || '—'}</td>
                <td>${g.revision || '0'}</td>
                <td>${g.version || '1.0'}</td>
                <td><span class="wes-status-pill status-${g.status}">${g.status}</span></td>
                <td style="font-size:11px;color:#94a3b8">${fmtDate(g.created_at)}</td>
                <td>
                    <div style="display:flex;gap:8px">
                        <button class="action-btn-mini btn-view" title="View Elements" onclick="viewGspasElements('${g._id}', '${g.gspas_number}')"><i class="fa-solid fa-list-check"></i></button>
                    </div>
                </td>
            </tr>
        `).join('');
    } catch (e) {
        tbody.innerHTML = `<tr><td colspan="9" style="color:#ef4444;text-align:center;padding:20px">Error: ${e.message}</td></tr>`;
    }
}

function toggleGspasImport() {
    const el = document.getElementById('gspas-import-area');
    el.style.display = el.style.display === 'none' ? 'block' : 'none';
}

async function uploadGspasFile(file) {
    if (!file) return;
    const resEl = document.getElementById('gspas-import-result');
    resEl.innerHTML = '<div class="spinner-mini"></div> Importing GSPAS & Intelligence...';

    const formData = new FormData();
    formData.append('file', file);
    
    try {
        const resp = await fetch(`${API}/erp/gspas/import-ai`, {
            method: 'POST',
            headers: { 'Authorization': `Bearer ${localStorage.getItem('token')}` },
            body: formData
        });
        if (!resp.ok) throw new Error(await resp.text());
        const data = await resp.json();
        resEl.innerHTML = `<div style="color:#10b981;font-size:12px;margin-top:8px">✓ Successfully imported ${data.gspas_number} (${data.element_count} elements)</div>`;
        loadGspasList();
        setTimeout(() => { toggleGspasImport(); resEl.innerHTML = ''; }, 2000);
    } catch (e) {
        resEl.innerHTML = `<div style="color:#ef4444;font-size:12px;margin-top:8px">❌ Upload failed: ${e.message}</div>`;
    }
}

async function viewGspasElements(id, num) {
    showToast(`Viewing elements for ${num}`, '📄');
}


// ═══════════════════════════════════════════════════════════
//  STATION ALLOTMENT / PROCESS TREE (Feature 4)
// ═══════════════════════════════════════════════════════════

async function loadStationAllotment() {
    state.loaded.tree = true;
    loadTree();
    loadGspasLibrary();
}

async function loadTree() {
    const canvas = document.getElementById('tree-station-canvas');
    if (!canvas) return;
    const line = document.getElementById('tree-line-filter').value;
    
    canvas.innerHTML = '<div class="spinner"></div> Loading hierarchy...';
    
    try {
        const stations = await api(`/erp/stations?line_code=${line}`);
        if (stations.length === 0) {
            canvas.innerHTML = '<div style="color:#64748b;padding:40px">No stations found for this line.</div>';
            return;
        }

        canvas.innerHTML = stations.map(st => `
            <div class="tree-station-node" style="min-width:240px;background:rgba(255,255,255,0.02);border:1px solid var(--border);border-radius:12px;padding:16px">
                <div style="font-weight:700;margin-bottom:8px;color:#f1f5f9;display:flex;justify-content:space-between">
                    <span>🏭 ${st.station_number}</span>
                    <span style="font-size:10px;background:rgba(16,185,129,0.1);color:#10b981;padding:2px 6px;border-radius:4px">${st.status}</span>
                </div>
                <div style="color:#94a3b8;font-size:12px;margin-bottom:12px">${st.name}</div>
                <div id="tree-drop-${st.id || st._id}" class="tree-drop-zone" ondragover="event.preventDefault();this.classList.add('hover')" ondragleave="this.classList.remove('hover')" ondrop="handleGspasToStationDrop(event, '${st.id || st._id}')">
                    <span style="color:#475569;font-size:11px">Drop GSPAS here to allot</span>
                </div>
                <div id="tree-allotted-${st.id || st._id}" style="margin-top:12px">
                    <!-- allotted GSPAS will load here -->
                </div>
            </div>
        `).join('');
        
        stations.forEach(st => loadAllottedGspas(st.id || st._id));

    } catch (e) {
        canvas.innerHTML = `<div style="color:#ef4444">Error: ${e.message}</div>`;
    }
}

async function loadGspasLibrary() {
    const lib = document.getElementById('tree-gspas-library');
    if (!lib) return;
    try {
        const list = await api('/erp/gspas?status=active');
        lib.innerHTML = list.map(g => `
            <div class="gspas-lib-item" draggable="true" ondragstart="handleGspasDragStart(event, '${g._id}', '${g.gspas_number}')">
                <div style="font-weight:600;font-size:12px">${g.gspas_number}</div>
                <div style="font-size:11px;color:#64748b">${truncate(g.process_title, 30)}</div>
            </div>
        `).join('');
    } catch (e) {
        lib.innerHTML = '<div style="color:#ef4444;font-size:11px">Error loading library</div>';
    }
}

function handleGspasDragStart(ev, id, num) {
    ev.dataTransfer.setData("gspas_id", id);
    ev.dataTransfer.setData("gspas_num", num);
}

async function handleGspasToStationDrop(ev, stationId) {
    ev.preventDefault();
    ev.currentTarget.classList.remove('hover');
    const gspasId = ev.dataTransfer.getData("gspas_id");
    const gspasNum = ev.dataTransfer.getData("gspas_num");
    
    if (!gspasId || !stationId) return;
    
    try {
        await api('/erp/tree/map', {
            method: 'POST',
            body: JSON.stringify({ station_id: stationId, gspas_id: gspasId })
        });
        showToast(`✓ Allotted ${gspasNum} to Station`, '🏭');
        loadAllottedGspas(stationId);
    } catch (e) {
        showToast(`Failed: ${e.message}`, '❌');
    }
}

async function loadAllottedGspas(stationId) {
    const container = document.getElementById(`tree-allotted-${stationId}`);
    if (!container) return;
    try {
        const maps = await api(`/erp/stations/${stationId}/gspas`);
        if (maps.length === 0) {
            container.innerHTML = '<div style="color:#334155;font-size:10px">No GSPAS allotted yet.</div>';
            return;
        }
        container.innerHTML = maps.map(m => `
            <div style="background:rgba(255,255,255,0.05);padding:6px 10px;border-radius:6px;margin-bottom:6px;font-size:11px;display:flex;justify-content:space-between;align-items:center">
                <span title="${m.process_title}"><strong>${m.gspas_number}</strong></span>
                <button onclick="unmapGspas('${m.id}', '${stationId}')" style="background:none;border:none;color:#94a3b8;cursor:pointer">✕</button>
            </div>
        `).join('');
    } catch (_) { }
}

async function unmapGspas(mapId, stationId) {
    if (!confirm('Unmap this GSPAS from station?')) return;
    try {
        await api(`/erp/tree/unmap/${mapId}`, { method: 'DELETE' });
        loadAllottedGspas(stationId);
    } catch (e) { showToast(e.message, '❌'); }
}

// ═══════════════════════════════════════════════════════════
//  APPROVAL QUEUE & ORPHANS (Features 7 & 8)
// ═══════════════════════════════════════════════════════════

async function loadApprovalsPanel() {
    state.loaded.approvals = true;
    loadApprovalQueue();
}

async function loadApprovalQueue() {
    const tbody = document.getElementById('aq-tbody-gspas');
    if (!tbody) return;
    const status = document.getElementById('aq-status-filter').value;
    
    try {
        const list = await api(`/erp/approval-queue?status=${status}`);
        const totalBadge = document.getElementById('aq-total-badge');
        if (totalBadge) totalBadge.textContent = list.length;
        if (list.length === 0) {
            tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;padding:30px;color:#64748b">No ${status} items in queue.</td></tr>`;
            return;
        }
        tbody.innerHTML = list.map(item => `
            <tr>
                <td><strong>${item.version_label}</strong></td>
                <td>${item.submitted_by}</td>
                <td style="font-size:11px">${fmtDate(item.submitted_at)}</td>
                <td>${truncate(item.notes, 30)}</td>
                <td><span class="wes-status-pill status-${item.status}">${item.status}</span></td>
                <td>${item.decision_by || '—'}</td>
                <td>${truncate(item.comments, 20)}</td>
                <td>
                    <button class="action-btn-mini btn-view" onclick="viewApprovalItem('${item.id}')"><i class="fa-solid fa-eye"></i></button>
                </td>
            </tr>
        `).join('');
    } catch (e) {
        tbody.innerHTML = `<tr><td colspan="8" style="color:red">Error: ${e.message}</td></tr>`;
    }
}

async function loadOrphansPanel() {
    state.loaded.orphans = true;
    loadOrphans();
}

async function loadOrphans() {
    const tbElems = document.getElementById('orphan-tbody-elems');
    const tbSteps = document.getElementById('orphan-tbody-steps');
    if (!tbElems || !tbSteps) return;
    
    tbElems.innerHTML = '<tr><td colspan="4"><div class="spinner-mini"></div> Scanning...</td></tr>';
    tbSteps.innerHTML = '<tr><td colspan="4"><div class="spinner-mini"></div> Scanning...</td></tr>';

    try {
        const data = await api('/erp/orphans/scan');
        const orphanTotal = document.getElementById('orphan-total');
        if (orphanTotal) orphanTotal.textContent = (data.orphaned_elements.length + data.orphaned_steps.length);
        
        const cntElems = document.getElementById('orphan-cnt-elems');
        if (cntElems) cntElems.textContent = `(${data.orphaned_elements.length})`;
        tbElems.innerHTML = data.orphaned_elements.map(e => `
            <tr>
                <td>${e.gspas_number}</td>
                <td>${e.elem_no}</td>
                <td>${truncate(e.elem_text, 40)}</td>
                <td><span class="meta-chip chip-station" style="background:rgba(239,68,68,0.1);color:#f87171">No Video</span></td>
            </tr>
        `).join('') || '<tr><td colspan="4" style="text-align:center;color:#10b981;padding:12px">✓ All elements have videos</td></tr>';

        const cntSteps = document.getElementById('orphan-cnt-steps');
        if (cntSteps) cntSteps.textContent = `(${data.orphaned_steps.length})`;
        tbSteps.innerHTML = data.orphaned_steps.map(s => `
            <tr>
                <td>${s.gspas_number || '—'}</td>
                <td>${s.elem_no || '—'}</td>
                <td>${truncate(s.title, 40)}</td>
                <td><span class="meta-chip chip-wes" style="background:rgba(239,68,68,0.1);color:#f87171">No Element</span></td>
            </tr>
        `).join('') || '<tr><td colspan="4" style="text-align:center;color:#10b981;padding:12px">✓ All steps mapped to elements</td></tr>';

    } catch (e) {
        tbElems.innerHTML = `<tr><td colspan="4" style="color:red">Error: ${e.message}</td></tr>`;
    }
}


// ==========================================
// VOLATILITY HEATMAP (PROACTIVE CHANGE)
// ==========================================
async function loadVolatilityHeatmap() {
    try {
        const res = await fetch('/admin/analytics/volatility', {
            headers: { 'Authorization': `Bearer ${localStorage.getItem('token')}` }
        });
        if(res.ok) {
            const data = await res.json();
            renderVolatility(data);
        }
    } catch(err) {
        console.error("Volatility error", err);
    }
}

function renderVolatility(data) {
    let container = document.getElementById('volatilityContainer');
    if(!container) {
        container = document.createElement('div');
        container.id = 'volatilityContainer';
        container.style.cssText = `grid-column: 1 / -1; margin-top: 20px; background: white; padding: 20px; border-radius: 8px; box-shadow: 0 1px 3px rgba(0,0,0,0.1);`;
        
        const ovGrid = document.querySelector('.overview-grid') || document.getElementById('panel-overview');
        if(ovGrid) ovGrid.appendChild(container);
    }
    
    if(data.length === 0) {
        container.innerHTML = `<h3>Process Volatility Heatmap</h3><div style="opacity:0.6; margin-top:10px;">No change requests tracked yet.</div>`;
        return;
    }
    
    let html = `<h3 style="margin-bottom:15px; font-weight:600; color:var(--text-main);">Process Volatility Heatmap</h3>`;
    html += `<table style="width:100%; border-collapse: collapse; text-align: left; font-size: 13px;">`;
    html += `<tr style="border-bottom: 1px solid var(--border); color: var(--text-muted);">
                <th style="padding: 10px;">GSPAS Number</th>
                <th style="padding: 10px;">Process Title</th>
                <th style="padding: 10px;">Change Count (Volatility)</th>
                <th style="padding: 10px;">Last Changed</th>
             </tr>`;
             
    data.forEach((row, i) => {
        const heatmapColor = row.change_count > 5 ? '#fee2e2' : (row.change_count > 2 ? '#fef9c3' : '#f8fafc');
        const countColor = row.change_count > 5 ? '#b91c1c' : (row.change_count > 2 ? '#a16207' : '#1e293b');
        
        html += `
        <tr style="border-bottom: 1px solid #f1f5f9; background: ${heatmapColor};">
            <td style="padding: 10px; font-weight: 500;">${row.gspas_number}</td>
            <td style="padding: 10px;">${row.process_title || 'Unknown'}</td>
            <td style="padding: 10px;"><span style="color: ${countColor}; font-weight: 700; font-size: 14px;">${row.change_count}</span></td>
            <td style="padding: 10px;">${new Date(row.last_change).toLocaleDateString()}</td>
        </tr>`;
    });
    
    html += `</table>`;
    container.innerHTML = html;
}

// Hook into init flow
const origInitOverview3 = window.loadOverview;
window.loadOverview = async function() {
    if(origInitOverview3) await origInitOverview3();
    loadVolatilityHeatmap();
};
