/* ---------------------------------------------------------------
   user.js — WES Training & Viewing System
   Connects to real backend via Station ? QPS ? WES cascade
   Preserves ALL original functionality:
   - Mode switching (training / viewing)
   - Profile modal with stats + history
   - Collapsible sections
   - WES sheet population (all fields)
   - Protection table + Working position
   - Video player with prev/next/mark complete
   - Progress tracking (auto + manual)
   - Language switching (6 languages)
   - Transcript modal
   - WES number direct retrieval
--------------------------------------------------------------- */

/* -- Config --------------------------------------- */

/* -- State ---------------------------------------- */
let wesSteps = [];
let currentVideoId = null;
let currentStepId = null;
let currentStepIndex = 0;
let totalStepsCount = 0;

let currentFullVideoPath = '';

let progressInterval = null;
let detectedLanguage = 'en';
let currentLanguage = 'en';
let transcriptTranslations = {};
let currentMode = 'training';
let trainingHistory = [];
let currentWESData = null;  // full element doc
let selectedStationId = null;
let selectedQPSId = null;
let selectedVideoId = null;
let _currentWESHasVideo = false;

// BUG 4 FIX: Track listener references to prevent ghost listener accumulation
let _progressListener = null;
let _modalProgressListener = null;

// Operator assignment filter state
let _isOperator = false;
let _operatorAssignments = [];
let _operatorDeadline = null;

/* -- Boot ----------------------------------------- */
document.addEventListener('DOMContentLoaded', function () {
    if (typeof requireAuth === 'function' && !requireAuth('user')) return;

    loadUserInfo();
    loadMyAssignments().then(function() { 
        loadLines(); 
    });
    initCollapsibles();
    initModeSync();
    initWESNumberRetrieval();
    initModalClose();
});

/* -----------------------------------------------
   AUTH HELPERS
----------------------------------------------- */
function getToken() {
    return localStorage.getItem('token') || '';
}

function getAuthHeader() {
    return 'Bearer ' + getToken();
}


/* -----------------------------------------------
   USER INFO + PROFILE MODAL
----------------------------------------------- */
function loadUserInfo() {
    const user = JSON.parse(localStorage.getItem('user') || '{}');
    _isOperator = !!(user.is_operator);
    setUserInitials(user);
    populateProfileModal(user);
}
/* -- Operator assignment filter --------------------------------- */
async function loadMyAssignments() {
    try {
        const resp = await apiFetch('/user/my-assignments');
        if (!resp.ok) return;
        const data = await resp.json();
        _isOperator = !!(data.is_operator);
        _operatorAssignments = data.assignments || [];
        _operatorDeadline = data.deadline || null;
        if (_isOperator && _operatorDeadline) { _showDeadlineBanner(_operatorDeadline); }
        
        // Keep legacy dropdown cascade visible; operator dashboard is no longer the default path.
        const menu = document.getElementById('stationCascadeMenu');
        if (menu) menu.style.display = 'flex';

        const dash = document.getElementById('operatorDashboard');
        if (dash) dash.style.display = 'none';
    } catch (e) { console.warn('Could not load assignments:', e); }
}

// Gap 4: Fetch /operator/my-processes and render expandable process cards
async function loadMyProcesses() {
    const grid = document.getElementById('opProcessGrid');
    const stEl = document.getElementById('opStationCode');
    const cntEl = document.getElementById('opProcessCount');
    if (!grid) return;
    try {
        const resp = await apiFetch('/operator/my-processes');
        if (!resp.ok) throw new Error('Failed to load processes');
        const data = await resp.json();
        if (stEl && data.station) stEl.textContent = `${data.station.station_code||'—'} — ${data.station.name||''}`;
        const procs = data.processes || [];
        if (cntEl) cntEl.textContent = `${procs.length} process(es)`;
        
        if (!procs.length) {
            grid.innerHTML = '<div style="grid-column:1/-1;background:#f8fafc;padding:32px;text-align:center;border-radius:12px;border:1px dashed #cbd5e1;color:#64748b">No active processes assigned to your station.</div>';
            return;
        }
        
        grid.innerHTML = procs.map((p,i) => {
            const hasVideo = !!p.wes_id;
            
            // Check dependencies
            const unmetDeps = (p.dependencies || []).filter(depNo => {
                const depProc = procs.find(pr => pr.gspas_number === depNo);
                return depProc && !depProc.is_completed;
            });
            const isLocked = unmetDeps.length > 0;
            
            const bd = hasVideo ? (isLocked ? `border:1px solid #94a3b8;opacity:0.7` : `border:1px solid #10b981;box-shadow:0 4px 12px rgba(16,185,129,0.1)`) : `border:1px dashed #cbd5e1;opacity:0.8`;
            const badge = isLocked ? `<span style="font-size:9px;background:#fef3c7;color:#d97706;padding:2px 6px;border-radius:4px;font-weight:700">LOCKED: PRE-REQ</span>` : (hasVideo ? `<span style="font-size:9px;background:#d1fae5;color:#059669;padding:2px 6px;border-radius:4px;font-weight:700">WES READY</span>` : `<span style="font-size:9px;background:#f1f5f9;color:#64748b;padding:2px 6px;border-radius:4px;font-weight:700">WES MISSING</span>`);
            
            let videoBtn;
            if (isLocked) {
                videoBtn = `<button disabled style="background:#64748b;color:#e2e8f0;border:none;border-radius:6px;padding:6px 12px;font-size:12px;font-weight:600;cursor:not-allowed;flex:1" title="Complete ${unmetDeps.join(', ')} first"><i class="fa-solid fa-lock"></i> LOCKED</button>`;
            } else if (hasVideo) {
                videoBtn = `<button onclick="operatorPlayWES('${p.wes_id}', '${p.gspas_number}')" style="background:#0284c7;color:white;border:none;border-radius:6px;padding:6px 12px;font-size:12px;font-weight:600;cursor:pointer;flex:1"><i class="fa-solid fa-play"></i> START WES</button>`;
            } else {
                videoBtn = `<button disabled style="background:#e2e8f0;color:#94a3b8;border:none;border-radius:6px;padding:6px 12px;font-size:12px;font-weight:600;cursor:not-allowed;flex:1">NO WES</button>`;
            }
            
            return `<div style="background:#fff;border-radius:12px;padding:16px;${bd};display:flex;flex-direction:column;transition:transform 0.2s">
                <div style="display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:8px">
                    <div style="display:flex;align-items:center;gap:6px">
                        <span style="font-size:11px;font-family:monospace;color:#64748b;font-weight:700">${p.gspas_number||'—'}</span>
                        ${p.is_local ? `<span style="font-size:9px;background:#f3e8ff;color:#a855f7;padding:1px 4px;border-radius:3px;font-weight:700">LOCAL</span>` : ''}
                        ${p.is_completed ? `<span style="color:#10b981;font-size:12px">?</span>` : ''}
                    </div>
                    ${badge}
                </div>
                <div style="font-size:14px;font-weight:700;color:#0f172a;margin-bottom:12px;line-height:1.3;flex:1">${p.process_title||'Unknown Process'}</div>
                <div style="display:flex;gap:8px">
                    ${videoBtn}
                    <button onclick="operatorToggleElements('${p.gspas_id}')" style="background:#f1f5f9;color:#475569;border:1px solid #cbd5e1;border-radius:6px;padding:6px 10px;font-size:12px;font-weight:600;cursor:pointer" title="Process Steps">?? v${p.rev||1}</button>
                </div>
                <div id="op-elems-${p.gspas_id}" style="display:none;margin-top:12px;padding-top:12px;border-top:1px solid #f1f5f9">
                    ${(p.elements||[]).map(e=>{
                        const deps = (e.dependencies||[]).length ? `<span style="font-size:9px;background:#fce7f3;color:#be185d;padding:1px 4px;border-radius:3px;font-weight:700">PRE: ${e.dependencies.join(',')}</span>` : '';
                        const done = e.is_done ? '<span style="color:#10b981;font-size:10px">? DONE</span>' : '';
                        return `<div style="display:flex;gap:8px;margin-bottom:6px;align-items:center ${e.is_done?'opacity:0.6':''}">
                            <span style="font-size:10px;font-family:monospace;color:#94a3b8;flex-shrink:0">${e.elem_no}</span>
                            <span style="font-size:11px;color:#475569;flex:1">${e.elem_text||''}</span>
                            ${deps} ${done}
                        </div>`;
                    }).join('')}
                </div>
            </div>`;
        }).join('');
    } catch(e) {
        grid.innerHTML = `<div style="grid-column:1/-1;color:#dc2626;padding:20px;text-align:center">Error loading processes: ${e.message}</div>`;
    }
}

// Gap 4 helper: expands the gspas element list inline
function operatorToggleElements(gspasId) {
    const el = document.getElementById(`op-elems-${gspasId}`);
    if (el) el.style.display = el.style.display === 'none' ? 'block' : 'none';
}

// Gap 4 helper: triggers WES load and hides the grid
async function operatorPlayWES(wesId, gspasNo) {
    document.getElementById('wesTemplate').style.display = 'none';
    clearVideoSection();
    showLoading();
    setText('gspasNo', gspasNo || '—');
    setText('wesNo', 'Loading...');
    try {
        // Fetch full process details to get element dependencies
        const resp = await apiFetch('/operator/my-processes');
        const data = await resp.json();
        const proc = (data.processes || []).find(p => p.gspas_number === gspasNo);
        _currentProcessElements = proc ? proc.elements : [];

        await loadVideoSteps(wesId);
        // Scroll down to the WES template
        document.getElementById('wesTemplate').scrollIntoView({behavior:'smooth', block:'start'});
    } catch(e) { console.error(e); } finally { hideLoading(); }
}


function _showDeadlineBanner(deadline) {
    let bar = document.getElementById('trainingDeadlineBanner');
    if (!bar) {
        bar = document.createElement('div');
        bar.id = 'trainingDeadlineBanner';
        bar.style.cssText = 'display:none;position:fixed;top:72px;left:0;right:0;z-index:800;background:linear-gradient(90deg,#f59e0b,#d97706);color:#1c1206;font-size:12px;font-weight:700;padding:8px 20px;justify-content:center;gap:8px;';
        document.body.appendChild(bar);
    }
    var d = new Date(deadline);
    var formatted = d.toLocaleDateString('en-GB', { day:'2-digit', month:'short', year:'numeric' });
    bar.textContent = 'Training Deadline: ' + formatted;
    bar.style.display = 'flex';
}

function _isStationAllowed(stationId) {
    if (!_isOperator) return true;
    if (currentMode === 'viewing') return true;
    if (_operatorAssignments.length === 0) return true;
    return _operatorAssignments.some(function(a) { return a.station_id === stationId; });
}

function _isQPSAllowed(stationId, qpsId) {
    if (!_isOperator) return true;
    if (currentMode === 'viewing') return true;
    if (_operatorAssignments.length === 0) return true;
    return _operatorAssignments.some(function(a) { return a.station_id === stationId && a.qps_id === qpsId; });
}

function setUserInitials(user) {
    user = user || JSON.parse(localStorage.getItem('user') || '{}');
    const initials = user.full_name
        ? user.full_name.split(' ').map(n => n[0]).join('').toUpperCase().substring(0, 2)
        : (user.username || 'U').substring(0, 2).toUpperCase();

    const avatar = document.getElementById('userAvatar');
    if (avatar) avatar.textContent = initials;

    const avatarLarge = document.getElementById('profileAvatarLarge');
    if (avatarLarge) avatarLarge.textContent = initials;
}

function populateProfileModal(user) {
    setText('profilePNO', user.pno || user.username || '—');
    setText('profileName', user.full_name || user.username || '—');
    setText('profileBloodGroup', user.blood_group || '—');
    // Today's date in the sidebar
    const today = new Date();
    setText('profileDate', today.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }));
    updateProfileStats();
}

function openProfileModal() {
    document.getElementById('profileModal').style.display = 'block';
    updateProfileStats();
    renderTrainingHistory();
}

function updateProfileStats() {
    const total = trainingHistory.length;
    const completed = trainingHistory.filter(h => h.status === 'completed').length;
    // Overall progress = average progress across all sessions (accurate weighted %)
    const avgPct = total > 0
        ? Math.round(trainingHistory.reduce((sum, h) => sum + (h.progress || 0), 0) / total)
        : 0;

    setText('totalWES', total);
    setText('completedWES', completed);
    setText('overallProgress', avgPct + '%');
}

function renderTrainingHistory() {
    const tbody = document.getElementById('trainingHistoryBody');
    if (!tbody) return;

    if (!trainingHistory.length) {
        tbody.innerHTML = '<tr><td colspan="6" style="text-align:center;color:#9ca3af;padding:28px;">No training history yet</td></tr>';
        return;
    }

    tbody.innerHTML = '';
    trainingHistory.forEach(function (h) {
        const pct = Math.round(h.progress || 0);
        const fillClass = pct >= 100 ? '' : pct >= 50 ? 'medium' : 'low';
        const badgeClass = h.status === 'completed' ? 'status-completed'
            : h.status === 'in-progress' ? 'status-in-progress'
                : 'status-not-started';

        const tr = document.createElement('tr');
        tr.innerHTML = `
            <td><strong style="font-size:11px;">${h.wesNumber || '—'}</strong></td>
            <td style="max-width:180px;white-space:normal;font-size:11px;color:#6b7280;">${h.description || '—'}</td>
            <td style="font-size:11px;">${h.station || '—'}</td>
            <td>
                <div style="display:flex;align-items:center;gap:8px;">
                    <div class="progress-bar-small" style="flex:1;">
                        <div class="progress-fill-small ${fillClass}" style="width:${pct}%"></div>
                    </div>
                    <span style="font-size:10px;color:#6b7280;min-width:28px;text-align:right;">${pct}%</span>
                </div>
            </td>
            <td><span class="status-badge ${badgeClass}">${capitalize(h.status || 'not-started')}</span></td>
            <td style="font-size:11px;color:#9ca3af;">${h.lastUpdated || '—'}</td>
        `;
        tbody.appendChild(tr);
    });
}

/* -----------------------------------------------
   MODE SWITCHING
----------------------------------------------- */
function switchMode(mode) {
    currentMode = mode;
    // Reload station dropdown so operator filter applies correctly
    if (_isOperator) { loadStations(); }

    const trainBtn = document.getElementById('trainBtn');
    const viewBtn = document.getElementById('viewBtn');
    const modeBadge = document.getElementById('modeBadge');
    const viewingSection = document.getElementById('viewingSection');
    const videoSection = document.getElementById('videoSection');
    const progressCard = document.getElementById('progressCard');

    if (mode === 'training') {
        document.body.classList.add('training-mode');
        document.body.classList.remove('viewing-mode');

        trainBtn.classList.add('active');
        viewBtn.classList.remove('active');

        if (modeBadge) {
            modeBadge.textContent = 'TRAINING MODE';
            modeBadge.className = 'mode-badge training-badge';
        }

        // Show progress card, hide viewing section
        if (progressCard) progressCard.style.display = 'block';
        if (viewingSection) viewingSection.style.display = 'none';
        if (videoSection) videoSection.style.display = (_currentWESHasVideo && wesSteps.length > 0) ? 'block' : 'none';

        renderWESTableToContainer('wesRowsTraining');

    } else {
        document.body.classList.add('viewing-mode');
        document.body.classList.remove('training-mode');

        viewBtn.classList.add('active');
        trainBtn.classList.remove('active');

        if (modeBadge) {
            modeBadge.textContent = 'VIEWING MODE';
            modeBadge.className = 'mode-badge viewing-badge';
        }

        // Hide both extra cards — render steps directly into the main WES header card
        if (progressCard) progressCard.style.display = 'none';
        if (viewingSection) viewingSection.style.display = 'none';
        if (videoSection) videoSection.style.display = 'none';

        renderWESTableToContainer('wesRowsTraining');
    }
}

function initModeSync() {
    const observer = new MutationObserver(function () {
        const isTraining = document.body.classList.contains('training-mode');
        currentMode = isTraining ? 'training' : 'viewing';
    });
    observer.observe(document.body, { attributes: true });
}

/* -----------------------------------------------
   COLLAPSIBLE SECTIONS
----------------------------------------------- */
function initCollapsibles() {
    const wesToggle = document.getElementById('wesHeaderToggle');
    if (wesToggle) {
        wesToggle.addEventListener('click', function () {
            const content = document.getElementById('wesContent');
            const icon = this.querySelector('.collapse-icon');
            content.classList.toggle('hidden');
            if (icon) icon.classList.toggle('collapsed');
        });
    }

    const progressToggle = document.getElementById('progressHeaderToggle');
    if (progressToggle) {
        progressToggle.addEventListener('click', function () {
            const content = document.getElementById('progressContent');
            const icon = this.querySelector('.collapse-icon');
            content.classList.toggle('hidden');
            if (icon) icon.classList.toggle('collapsed');
        });
    }
}

/* -----------------------------------------------
   LINE ? STATIONS ? QPS ? WES CASCADE
----------------------------------------------- */
async function loadLines() {
    const sel = document.getElementById('lineSelect');
    if (!sel) return;
    try {
        const resp = await apiFetch('/erp/lines');
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const lines = await resp.json();
        sel.innerHTML = '<option value="">Select a line...</option>';
        (Array.isArray(lines) ? lines : []).forEach(function(l) {
            const opt = document.createElement('option');
            opt.value = l.line_code;
            opt.textContent = l.line_code + ' — ' + (l.name || '');
            sel.appendChild(opt);
        });
        sel.disabled = false;
    } catch (e) {
        sel.innerHTML = '<option value="">? Error</option>';
        console.error('loadLines error:', e);
    }
}

async function onLineChange(e) {
    const lineCode = e.target.value;
    resetDropdown('stationSelect', 'Select station...');
    resetDropdown('qpsSelect', 'Select station first...');
    resetDropdown('wesSelect', 'Select operator first...');
    
    if (!lineCode) return;

    const sel = document.getElementById('stationSelect');
    sel.disabled = true;
    sel.innerHTML = '<option value="">Loading stations...</option>';

    try {
        const resp = await apiFetch('/erp/stations?line_code=' + lineCode);
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const stations = await resp.json();

        sel.innerHTML = '<option value="">Select a station...</option>';
        (Array.isArray(stations) ? stations : []).filter(function(s) { return _isStationAllowed(s.id || s._id); }).forEach(function (s) {
            const opt = document.createElement('option');
            opt.value = s.id || s._id;
            // Use station_code or station_number and name correctly
            opt.textContent = (s.station_code || s.station_number || 'STN') + ' — ' + (s.name || s.station_name || '—');
            opt.dataset.num = s.station_number || '';
            opt.dataset.name = s.name || s.station_name || '';
            opt.dataset.line = s.line_code || '';
            sel.appendChild(opt);
        });
        sel.disabled = false;
        setText('stationDesc', (Array.isArray(stations) ? stations : []).filter(function(s) { return _isStationAllowed(s.id || s._id); }).length + ' stations at ' + lineCode);

    } catch (e) {
        sel.innerHTML = '<option value="">? Failed</option>';
        console.error('onLineChange error:', e);
    }
}

async function loadStations() {
    // Rebuild station/qps/wes list when mode changes (training/viewing filters differ).
    const lineSel = document.getElementById('lineSelect');
    const stationSel = document.getElementById('stationSelect');
    const qpsSel = document.getElementById('qpsSelect');
    if (!lineSel || !lineSel.value) return;

    const prevStation = stationSel ? stationSel.value : '';
    const prevQps = qpsSel ? qpsSel.value : '';

    await onLineChange({ target: lineSel });

    if (prevStation && stationSel && Array.from(stationSel.options).some(o => o.value === prevStation)) {
        stationSel.value = prevStation;
        await onStationChange({ target: stationSel });
    }
    if (prevQps && qpsSel && Array.from(qpsSel.options).some(o => o.value === prevQps)) {
        qpsSel.value = prevQps;
        await onQPSChange({ target: qpsSel });
    }
}

async function onStationChange(e) {
    const stationId = e.target.value;
    const opt = e.target.options[e.target.selectedIndex];
    selectedStationId = stationId;

    // Reset downstream
    resetDropdown('qpsSelect', 'Select QPS...');
    resetDropdown('wesSelect', 'Select QPS first...');
    setText('qpsDesc', 'Loading operators...');
    setText('wesDesc', 'Select an operator first');
    hideWESTemplate();

    if (!stationId) {
        setText('stationDesc', 'Select a station');
        return;
    }

    setText('stationDesc', 'Selected: ' + (opt ? opt.textContent : stationId));

    const qpsSel = document.getElementById('qpsSelect');
    qpsSel.disabled = true;
    qpsSel.innerHTML = '<option value="">Loading operators...</option>';

    try {
        const resp = await apiFetch('/erp/stations/' + stationId + '/operators');
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const ops = await resp.json();

        qpsSel.innerHTML = '<option value="">Select operator...</option>';
        (Array.isArray(ops) ? ops : []).filter(function(op) { return _isQPSAllowed(stationId, op.qps_id); }).forEach(function (op) {
            const o = document.createElement('option');
            o.value = op.id || op._id;
            // Handle name variation: name or operator_name
            const opName = op.name || op.operator_name || 'Unknown Operator';
            o.textContent = (op.qps_id || 'QPS') + ' — ' + opName;
            o.dataset.qpsId = op.qps_id || '';
            o.dataset.name = opName;
            qpsSel.appendChild(o);
        });
        qpsSel.disabled = false;
        setText('qpsDesc', ops.length + ' operators at this station');

    } catch (e) {
        qpsSel.innerHTML = '<option value="">? Failed</option>';
        setText('qpsDesc', 'Error loading operators');
        console.error('onStationChange error:', e);
    }
}

async function onQPSChange(e) {
    const operatorId = e.target.value;
    const opt = e.target.options[e.target.selectedIndex];
    selectedQPSId = operatorId;

    resetDropdown('wesSelect', 'Select WES...');
    setText('wesDesc', 'Loading WES list...');
    hideWESTemplate();

    if (!operatorId) {
        setText('qpsDesc', 'Select an operator');
        return;
    }

    setText('qpsDesc', 'Selected: ' + (opt ? opt.textContent : operatorId));

    const wesSel = document.getElementById('wesSelect');
    wesSel.disabled = true;
    wesSel.innerHTML = '<option value="">Loading WES...</option>';

    try {
        const resp = await apiFetch('/erp/operators/' + operatorId + '/wes');
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const list = await resp.json();

        wesSel.innerHTML = '<option value="">Select WES...</option>';
        (Array.isArray(list) ? list : []).forEach(function (w) {
            const o = document.createElement('option');
            const hasVideo = !!w.has_video;
            const baseLabel = (w.wes_number || w.gspas_number || w.id);
            const descLabel = w.description ? (' - ' + w.description.substring(0, 50)) : '';

            o.value = w.id;
            o.textContent = hasVideo
                ? (baseLabel + descLabel)
                : (baseLabel + descLabel + ' [Video Pending]');
            o.dataset.wesNo = w.wes_number || '';
            o.dataset.desc = w.description || '';
            o.dataset.videoId = w.video_id || '';
            o.dataset.hasVideo = hasVideo ? '1' : '0';
            o.dataset.isVirtual = w.is_virtual ? '1' : '0';
            o.dataset.gspas = w.gspas_number || '';
            o.dataset.gspasId = w.gspas_id || '';
            o.dataset.dept = w.department || '';
            o.dataset.area = w.area || '';
            o.dataset.model = w.model || '';
            o.dataset.care = w.care_point || '';
            wesSel.appendChild(o);
        });
        wesSel.disabled = false;
        setText('wesDesc', list.length + ' WES option(s) available');

    } catch (e) {
        console.error('onQPSChange error:', e);
        // Fallback for intermittent /erp/operators/{id}/wes failures:
        // derive WES options from /operator/my-processes.
        try {
            const pResp = await apiFetch('/operator/my-processes');
            if (!pResp.ok) throw new Error('Fallback HTTP ' + pResp.status);
            const pdata = await pResp.json();
            const procs = Array.isArray(pdata.processes) ? pdata.processes : [];

            wesSel.innerHTML = '<option value="">Select WES...</option>';
            procs.forEach(function (p) {
                const hasVideo = !!p.wes_id;
                const o = document.createElement('option');
                o.value = hasVideo ? String(p.wes_id) : ('virtual:' + String(p.gspas_id || ''));
                o.textContent = hasVideo
                    ? ((p.gspas_number || o.value) + ' - ' + (p.process_title || ''))
                    : ((p.gspas_number || o.value) + ' - ' + (p.process_title || '') + ' [Video Pending]');
                o.dataset.wesNo = p.gspas_number || '';
                o.dataset.desc = p.process_title || '';
                o.dataset.videoId = hasVideo ? String(p.wes_id) : '';
                o.dataset.hasVideo = hasVideo ? '1' : '0';
                o.dataset.isVirtual = hasVideo ? '0' : '1';
                o.dataset.gspas = p.gspas_number || '';
                o.dataset.gspasId = p.gspas_id || '';
                o.dataset.dept = '';
                o.dataset.area = (pdata.station && pdata.station.name) ? pdata.station.name : '';
                o.dataset.model = '';
                o.dataset.care = '';
                wesSel.appendChild(o);
            });
            wesSel.disabled = false;
            setText('wesDesc', procs.length + ' WES option(s) available (fallback)');
            return;
        } catch (fallbackErr) {
            console.error('onQPSChange fallback error:', fallbackErr);
            wesSel.innerHTML = '<option value="">? Failed</option>';
            setText('wesDesc', 'Error loading WES');
        }
    }
}

async function onWESChange(e) {
    const selectedId = e.target.value;
    const opt = e.target.options[e.target.selectedIndex];
    selectedVideoId = selectedId;

    hideWESTemplate();
    clearVideoSection();

    if (!selectedId) {
        setText('wesDesc', 'Select a WES');
        return;
    }

    // Populate WES sheet header immediately from dataset
    if (opt) {
        const qpsSel = document.getElementById('qpsSelect');
        const qpsOpt = qpsSel ? qpsSel.options[qpsSel.selectedIndex] : null;
        const stSel = document.getElementById('stationSelect');
        const stOpt = stSel ? stSel.options[stSel.selectedIndex] : null;

        setText('wesNo', opt.dataset.wesNo || '-');
        setText('qpsNo', qpsOpt ? (qpsOpt.dataset.qpsId || '-') : '-');
        setText('elementDesc', opt.dataset.desc || '-');
        setText('wesDate', new Date().toLocaleDateString('en-GB'));
        setText('department', opt.dataset.dept || 'Assembly');
        setText('area', opt.dataset.area || (stOpt ? stOpt.dataset.name : '-'));
        setText('model', opt.dataset.model || '-');
        setText('spec', 'All');
        setText('carePoint', opt.dataset.care || '-');
        setText('gspasNo', opt.dataset.gspas || '-');
        setText('wesDesc', 'Loaded: ' + (opt.dataset.wesNo || selectedId));
    }

    showLoading();

    try {
        const hasVideo = !!(opt && opt.dataset.hasVideo === '1' && opt.dataset.videoId);
        if (hasVideo) {
            await loadVideoSteps(opt.dataset.videoId);
        } else {
            await loadVirtualWESSteps(opt ? opt.dataset.gspasId : '');
        }
    } finally {
        hideLoading();
    }
}

async function loadVirtualWESSteps(gspasId) {
    if (!gspasId) {
        showEmptyStates();
        return;
    }
    try {
        const resp = await apiFetch('/erp/gspas/' + gspasId + '/elements');
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const elements = await resp.json();

        detectedLanguage = 'en';
        currentLanguage = 'en';
        currentVideoId = null;
        _currentWESHasVideo = false;
        currentFullVideoPath = '';

        wesSteps = (Array.isArray(elements) ? elements : []).map(function (elem, i) {
            const elemNo = elem.elem_no || elem.element_number || String(i + 1).padStart(4, '0');
            const elemText = elem.elem_text || elem.element_text || '';
            const whatDict = { en: elemText };
            return {
                id: 'virtual-' + gspasId + '-' + i,
                stepnumber: elemNo,
                duration: 0,
                start_time: 0,
                end_time: 0,
                segmentvideopath: '',
                thumbnailpath: '',
                whatTranslations: whatDict,
                howTranslations: { en: '' },
                whyTranslations: { en: '' },
                what: elemText,
                how: '',
                why: '',
                icons: []
            };
        });

        totalStepsCount = wesSteps.length;
        currentStepIndex = 0;
        currentWESData = { steps: wesSteps };

        showWESTemplate();
        hideEmptyStates();
        renderWESTableToContainer('wesRowsTraining');
        renderWESTableToContainer('wesRowsViewing');

        const vs = document.getElementById('videoSection');
        if (vs) vs.style.display = 'none';
        const tBtn = document.getElementById('viewTranscriptBtn');
        if (tBtn) tBtn.style.display = 'none';
        setText('wesDesc', 'WES structure loaded. Video pending upload by creator.');
    } catch (e) {
        console.error('loadVirtualWESSteps error:', e);
        showEmptyStates();
    }
}

/* -----------------------------------------------
   LOAD VIDEO STEPS
----------------------------------------------- */
async function loadVideoSteps(videoId) {
    try {
        const resp = await apiFetch('/videos/' + videoId);
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const videoData = await resp.json();
        currentWESData = videoData; // Cache full metadata (FMEA, CP, etc.)

        detectedLanguage = videoData.detected_language || 'en';
        currentLanguage = detectedLanguage;
        currentVideoId = videoId;
        _currentWESHasVideo = true;
        // Store the full video path for the player
        currentFullVideoPath = videoData.video_path
            ? (API_BASE + '/' + videoData.video_path.replace(/^\//, ''))
            : '';


        // Sync language selectors
        ['languageSelectTraining', 'languageSelectViewing', 'languageSelectViewingMode'].forEach(function (id) {
            const el = document.getElementById(id);
            if (el) el.value = currentLanguage;
        });

        // Enrich WES sheet with any extra fields from video doc
        enrichWESSheetFromVideoData(videoData);

        // Normalise steps
        wesSteps = (videoData.steps || []).map(function (step, i) {
            const whatDict = toDict(step.what);
            const howDict = toDict(step.how);
            const whyDict = toDict(step.why);
            return {
                id: step._id || step.id || '',
                stepnumber: step.step_number || (i + 1),
                duration: (step.end_time - step.start_time) || 30,
                start_time: step.start_time || 0,
                end_time: step.end_time || 30,
                segmentvideopath: step.segment_video_path || '',
                thumbnailpath: step.thumbnail_path || '',
                whatTranslations: whatDict,
                howTranslations: howDict,
                whyTranslations: whyDict,
                what: pickLang(whatDict, currentLanguage, detectedLanguage),
                how: pickLang(howDict, currentLanguage, detectedLanguage),
                why: pickLang(whyDict, currentLanguage, detectedLanguage),
                icons: Array.isArray(step.icons) ? step.icons : [],
            };

        });

        totalStepsCount = wesSteps.length;
        currentStepIndex = 0;

        // Show WES template
        showWESTemplate();
        hideEmptyStates();

        // Render step rows
        renderWESTableToContainer('wesRowsTraining');
        renderWESTableToContainer('wesRowsViewing');

        // Setup video player
        if (wesSteps.length > 0) {
            setupVideoSection(wesSteps[0]);
        }

        // Load progress from backend
        await loadProgress();

        // Show transcript button
        const tBtn = document.getElementById('viewTranscriptBtn');
        if (tBtn) tBtn.style.display = 'inline-block';

        // Update training history entry
        updateHistoryEntry(videoId, videoData);

    } catch (e) {
        console.error('loadVideoSteps error:', e);
        showEmptyStates();
    }
}

function enrichWESSheetFromVideoData(videoData) {
    if (videoData.tools_required && Array.isArray(videoData.tools_required)) {
        setText('toolContent', videoData.tools_required.join(', '));
    }
    if (videoData.gspas_number) setText('gspasNo', videoData.gspas_number);
    if (videoData.department) setText('department', videoData.department);
    if (videoData.area) setText('area', videoData.area);
    if (videoData.model) setText('model', videoData.model);
    if (videoData.care_point) setText('carePoint', videoData.care_point);

    // Default protection table
    loadProtectionTable([
        { no: '1', desc: 'Safety Gloves', required: true },
        { no: '2', desc: 'Safety Glasses', required: true },
        { no: '3', desc: 'Safety Shoes', required: true },
        { no: '4', desc: 'Ear Protection', required: false },
        { no: '5', desc: 'Hi-Vis Vest', required: true },
        { no: '6', desc: 'Hard Hat', required: false },
    ]);

    // Default working position
    loadWorkingPosition({
        code: 'S',
        positions: [
            { id: 'A', type: 'stand' }, { id: 'B', type: 'stand' },
            { id: 'C', type: 'sit' }, { id: 'D', type: 'crouch' },
        ]
    });

    // Tool / Attachment / NOM / VAR defaults
    if (!document.getElementById('toolContent').textContent.trim() ||
        document.getElementById('toolContent').textContent === '—') {
        setText('toolContent', 'Torque Wrench 25Nm');
        setText('attachmentContent', 'Standard Bit');
        setText('nomContent', '25');
        setText('varContent', '±2');
    }
}

/* -----------------------------------------------
   RENDER WES TABLE ROWS
----------------------------------------------- */
function renderWESTable() {
    const isTraining = document.body.classList.contains('training-mode');
    renderWESTableToContainer(isTraining ? 'wesRowsTraining' : 'wesRowsViewing');
}

function renderWESTableToContainer(containerId) {
    const container = document.getElementById(containerId);
    if (!container) return;

    container.innerHTML = '';

    if (!wesSteps.length) {
        const empId = containerId === 'wesRowsTraining' ? 'emptyStateTraining' : 'emptyStateViewing';
        const emp = document.getElementById(empId);
        if (emp) emp.style.display = '';
        return;
    }

    // Hide empty states
    ['emptyStateTraining', 'emptyStateViewing'].forEach(function (id) {
        const el = document.getElementById(id);
        if (el) el.style.display = 'none';
    });

    wesSteps.forEach(function (step, index) {
        const row = document.createElement('div');
        row.className = 'wes-row';
        row.style.animationDelay = (index * 0.1) + 's';
        row.style.position = 'relative';

        const fallbackSvg = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 400 300'%3E%3Crect fill='%23e2e8f0' width='400' height='300'/%3E%3Ctext x='50%25' y='50%25' font-family='Arial' font-size='18' fill='%2364748b' text-anchor='middle' dy='.3em'%3EStep " + step.stepnumber + "%3C/text%3E%3C/svg%3E";
        const thumbSrc = step.thumbnailpath ? (API_BASE + '/' + step.thumbnailpath.replace(/^\//, '')) : fallbackSvg;
        const stepId = step.id ? step.id.replace(/'/g, '') : '';
        const vidPath = step.segmentvideopath ? step.segmentvideopath.replace(/'/g, '') : '';

        // -- Render icons set by creator (stacked vertically) --
        const ICON_MAP = {
            safety: '<span class="cross" title="Safety">+</span>',
            quality: '<div class="diamond" title="Quality"></div>',
            knack: '<div class="icon-oval" title="Knack"></div>',
            env: '<span class="icon-box" title="Environment">E</span>',
            critical: '<div class="icon-tri" title="Critical">&#9661;<span style="font-size:7px;position:absolute;top:3px;left:4px;">c</span></div>',
        };
        const stepIcons = Array.isArray(step.icons) && step.icons.length ? step.icons : ['knack'];
        const iconsHtml = stepIcons.map(k => `<div style="margin:3px 0;">${ICON_MAP[k] || ''}</div>`).join('');

        row.innerHTML = `
            <div class="process-number">
                <div class="process-step-label">STEP ${step.stepnumber}</div>
                <div class="process-step-icon-col" style="flex-direction:column;gap:2px;padding:6px 2px;">
                    <div class="wes-icon-container" style="flex-direction:column;gap:2px;">${iconsHtml}</div>
                </div>
            </div>
            <div class="content-section">
                <div class="what-section" style="display: flex; justify-content: space-between; align-items: flex-start; padding-right: 12px;">
                    <div style="flex: 1; padding-right: 16px;">
                        <strong>WHAT</strong>
                        <p style="margin: 0;">${escHtml(step.what)}</p>
                    </div>
                    <button onclick="openAPQPFailuresForStep('${escHtml(step.stepnumber)}')" class="cp-btn" style="flex-shrink: 0; width: 56px; height: 56px; background: #0284c7; color: #fff; border: none; border-radius: 8px; font-size: 10px; font-weight: 700; cursor: pointer; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; gap: 4px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); line-height: 1.2; transition: all 0.2s; margin-top: 2px;" onmouseover="this.style.background='#0b6291'; this.style.transform='scale(1.03)'" onmouseout="this.style.background='#0284c7'; this.style.transform='scale(1)'">
                        <i class="fa-solid fa-shield-halved" style="font-size: 11px;"></i>
                        <span>Control<br>Plan</span>
                    </button>
                </div>
                <div class="how-why-grid">
                    <div class="how-section">
                        <strong>HOW</strong>
                        <p>${escHtml(step.how)}</p>
                    </div>
                    <div class="why-section">
                        <strong>WHY</strong>
                        <p>${escHtml(step.why)}</p>
                    </div>
                </div>
            </div>
            <div class="video-thumbnail-container" onclick="playStepVideo('${stepId}', '${vidPath}', ${index})">
                <img src="${thumbSrc}" alt="Step ${step.stepnumber}" class="video-thumbnail"
                     onerror="this.src='${fallbackSvg}'">
                <div class="play-overlay">
                    <div class="play-icon">?</div>
                </div>
                <div class="thumbnail-caption">${Math.round(step.duration)}s</div>
            </div>
        `;

        container.appendChild(row);
    });
}

/* -----------------------------------------------
   VIDEO PLAYER (inline, inside progress section)
----------------------------------------------- */
let _stepTagListener = null;

/* Build the clickable step list in the sidebar */
function buildStepSidebar() {
    const list = document.getElementById('sidebarStepsList');
    if (!list) return;
    list.innerHTML = '';
    wesSteps.forEach(function (s, i) {
        const btn = document.createElement('button');
        btn.className = 'step-jump-btn';
        btn.id = 'sidebar-step-' + i;
        btn.title = 'STEP ' + s.stepnumber + (s.what ? ' — ' + s.what : '');
        btn.innerHTML = '<strong>STEP ' + s.stepnumber + '</strong>'
            + (s.what ? '<br><span style="font-weight:400;font-size:10px;opacity:.75;">'
                + s.what.substring(0, 28) + '</span>' : '');
        btn.onclick = function () { jumpToStep(s.start_time, i); };
        list.appendChild(btn);
    });
}

function jumpToStep(startTime, idx) {
    const vp = document.getElementById('videoPlayer');
    if (!vp) return;
    vp.currentTime = startTime;
    vp.play().catch(function () { });
    setSidebarActive(idx);
}

function setSidebarActive(idx) {
    document.querySelectorAll('.step-jump-btn').forEach(function (b, i) {
        b.classList.toggle('active', i === idx);
    });
}

function toggleStepSidebar() {
    const sb = document.getElementById('stepSidebar');
    if (sb) sb.classList.toggle('collapsed');
}

function setupVideoSection(step) {
    const videoSection = document.getElementById('videoSection');
    const videoPlayer = document.getElementById('videoPlayer');
    const nowBar = document.getElementById('stepNowBar');
    const nowNum = document.getElementById('stepNowNum');
    const nowWhat = document.getElementById('stepNowWhat');

    if (!videoSection) return;

    // Load the FULL uploaded video
    if (videoPlayer && currentFullVideoPath) {
        const source = videoPlayer.querySelector('source');
        if (source) source.src = currentFullVideoPath;
        videoPlayer.load();
    }

    // Populate step sidebar
    buildStepSidebar();

    // Remove any stale timeupdate listener
    if (_stepTagListener && videoPlayer) {
        videoPlayer.removeEventListener('timeupdate', _stepTagListener);
        _stepTagListener = null;
    }

    if (videoPlayer && wesSteps.length) {
        let lastStepNum = -1;
        let lastMatched = null;

        _stepTagListener = function () {
            const t = videoPlayer.currentTime;
            let matched = null;
            let matchedIdx = -1;

            for (let i = 0; i < wesSteps.length; i++) {
                const s = wesSteps[i];
                if (t >= s.start_time && t < s.end_time) {
                    matched = s; matchedIdx = i; break;
                }
            }

            if (matched) {
                lastMatched = matched;
                const num = matched.stepnumber;
                if (num !== lastStepNum) {
                    if (nowNum) nowNum.textContent = 'STEP ' + num;
                    if (nowWhat) nowWhat.textContent = matched.what || '';
                    lastStepNum = num;
                    setSidebarActive(matchedIdx);
                }
                if (nowBar) nowBar.style.display = 'flex';
            } else if (lastMatched) {
                if (nowBar) nowBar.style.display = 'flex'; // hold during gap
            } else {
                if (nowBar) nowBar.style.display = 'none';
            }
        };

        videoPlayer.addEventListener('timeupdate', _stepTagListener);
    }

    videoSection.style.display = 'block';
}



function updateVideoPlayerForStep(idx) {
    if (!wesSteps.length) return;
    idx = Math.max(0, Math.min(idx, wesSteps.length - 1));
    currentStepIndex = idx;
    const step = wesSteps[idx];
    currentStepId = step.id;

    const videoPlayer = document.getElementById('videoPlayer');
    if (videoPlayer && step.segmentvideopath) {
        const src = API_BASE + '/' + step.segmentvideopath.replace(/^\//, '');
        const source = videoPlayer.querySelector('source');
        if (source) source.src = src;
        videoPlayer.load();
    }

    setText('currentStep', idx + 1);
    setText('stepDescription', step.what);

    const prevBtn = document.getElementById('prevStepBtn');
    const nextBtn = document.getElementById('nextStepBtn');
    if (prevBtn) prevBtn.disabled = (idx === 0);
    if (nextBtn) nextBtn.disabled = (idx === wesSteps.length - 1);

    startProgressTracking(step);
}

function previousStep() {
    if (currentStepIndex > 0) {
        updateVideoPlayerForStep(currentStepIndex - 1);
    }
}

function nextStep() {
    if (currentStepIndex < wesSteps.length - 1) {
        updateVideoPlayerForStep(currentStepIndex + 1);
    }
}

/* -----------------------------------------------
   STEP VIDEO MODAL (thumbnail click)
----------------------------------------------- */
function playStepVideo(stepId, videoPath, index) {
    if (!videoPath) {
        jlrAlert('Video is not uploaded yet for this WES step.');
        return;
    }
    currentStepId = stepId;
    currentStepIndex = index || 0;

    const modal = document.getElementById('videoModal');
    const video = document.getElementById('modalVideo');
    if (!modal || !video) return;

    const src = videoPath ? (API_BASE + '/' + videoPath.replace(/^\//, '')) : '';
    video.src = src;
    modal.style.display = 'block';
    if (src) video.play().catch(function () { });

    // Track progress
    startModalProgressTracking(stepId, video);
}

function closeVideoModal() {
    const modal = document.getElementById('videoModal');
    const video = document.getElementById('modalVideo');
    if (video) { video.pause(); video.src = ''; }
    if (modal) modal.style.display = 'none';
}

function startModalProgressTracking(stepId, videoEl) {
    videoEl.addEventListener('ended', async function handler() {
        await markStepCompleteById(stepId);
        videoEl.removeEventListener('ended', handler);
    });

    // BUG 4 FIX: Remove the previous ghost listener before adding a new one
    if (_modalProgressListener) {
        videoEl.removeEventListener('timeupdate', _modalProgressListener);
    }

    videoEl.dataset.marked80 = '';
    _modalProgressListener = async function handler() {
        if (videoEl.duration && (videoEl.currentTime / videoEl.duration) >= 0.8) {
            if (!videoEl.dataset.marked80) {
                videoEl.dataset.marked80 = '1';
                await markStepCompleteById(stepId);
            }
            videoEl.removeEventListener('timeupdate', _modalProgressListener);
            _modalProgressListener = null;
        }
    };
    videoEl.addEventListener('timeupdate', _modalProgressListener);
}

/* -----------------------------------------------
   PROGRESS TRACKING
----------------------------------------------- */
function startProgressTracking(step) {
    if (progressInterval) clearInterval(progressInterval);
    const videoEl = document.getElementById('videoPlayer');
    if (!videoEl) return;

    videoEl.dataset.marked80 = '';

    // BUG 4 FIX: Remove the previous ghost listener before adding a new one
    if (_progressListener) {
        videoEl.removeEventListener('timeupdate', _progressListener);
    }

    _progressListener = async function handler() {
        if (videoEl.duration && (videoEl.currentTime / videoEl.duration) >= 0.8) {
            if (!videoEl.dataset.marked80) {
                videoEl.dataset.marked80 = '1';
                await markStepCompleteById(step.id);
            }
            videoEl.removeEventListener('timeupdate', _progressListener);
            _progressListener = null;
        }
    };

    videoEl.addEventListener('timeupdate', _progressListener);
}

async function markStepComplete() {
    if (currentMode !== 'training') {
        jlrAlert('Progress can only be saved in TRAINING mode');
        return;
    }
    if (!currentStepId) return;
    await markStepCompleteById(currentStepId);

    if (currentStepIndex < wesSteps.length - 1) {
        updateVideoPlayerForStep(currentStepIndex + 1);
    }
}

async function markStepCompleteById(stepId) {
    if (!stepId || !currentVideoId) return;

    // -- Dependency Check --------------------------------------
    if (typeof _currentProcessElements !== 'undefined' && _currentProcessElements.length > 0) {
        // Find the step's element No
        const stepDoc = (currentWESData.steps || []).find(s => (s._id || s.id) === stepId);
        if (stepDoc && stepDoc.elem_no) {
            const myElem = _currentProcessElements.find(e => e.elem_no === stepDoc.elem_no);
            if (myElem && (myElem.dependencies || []).length > 0) {
                const unmet = myElem.dependencies.filter(dNo => {
                    const dElem = _currentProcessElements.find(e => e.elem_no === dNo);
                    return dElem && !dElem.is_done;
                });
                if (unmet.length > 0) {
                    jlrAlert('Cannot complete! Prerequisite steps missing: ' + unmet.join(', '));
                    return;
                }
                // Mark locally as done
                myElem.is_done = true;
            }
        }
    }
    // ----------------------------------------------------------

    try {
        const resp = await apiFetch('/progress/complete', {
            method: 'POST',
            body: JSON.stringify({ video_id: currentVideoId, step_id: stepId })
        });
        if (resp.ok) {
            // Mark row visually
            ['wesRowsTraining', 'wesRowsViewing'].forEach(function (cId) {
                const container = document.getElementById(cId);
                if (!container) return;
                const rows = container.querySelectorAll('.wes-row');
                rows.forEach(function (row, idx) {
                    if (wesSteps[idx] && wesSteps[idx].id === stepId) {
                        row.classList.add('step-completed');
                    }
                });
            });
            await loadProgress();
            updateHistoryProgress();
        }
    } catch (e) {
        console.error('markStepCompleteById error:', e);
    }
}

async function loadProgress() {
    if (!currentVideoId) return;
    try {
        const resp = await apiFetch('/progress/video/' + currentVideoId);
        if (!resp.ok) return;
        const data = await resp.json();
        updateProgressDisplay(
            data.completion_percentage || 0,
            data.completed_steps || 0,
            data.total_steps || 0
        );
    } catch (e) {
        console.error('loadProgress error:', e);
    }
}

function updateProgressDisplay(pct, completed, total) {
    const fill = document.getElementById('progressFill');
    const text = document.getElementById('progressText');
    if (fill) fill.style.width = pct + '%';
    if (text) text.textContent = Math.round(pct) + '%';
}

/* -----------------------------------------------
   TRAINING HISTORY
----------------------------------------------- */
function updateHistoryEntry(videoId, videoData) {
    const wesNo = videoData.wes_number || videoId;
    const desc = videoData.description || '';
    const station = videoData.station_number || '';

    const existing = trainingHistory.findIndex(h => h.videoId === videoId);
    const entry = {
        videoId: videoId,
        wesNumber: wesNo,
        description: desc,
        station: station,
        progress: 0,
        status: 'in-progress',
        lastUpdated: new Date().toISOString().split('T')[0],
        completedSteps: []
    };

    if (existing >= 0) {
        trainingHistory[existing] = Object.assign(trainingHistory[existing], { wesNumber: wesNo, description: desc });
    } else {
        trainingHistory.push(entry);
    }
    updateProfileStats();
}

function updateHistoryProgress() {
    const fill = document.getElementById('progressFill');
    if (!fill || !currentVideoId) return;
    const pct = parseFloat(fill.style.width) || 0;
    const entry = trainingHistory.find(h => h.videoId === currentVideoId);
    if (entry) {
        entry.progress = Math.round(pct);
        entry.status = pct >= 100 ? 'completed' : 'in-progress';
        entry.lastUpdated = new Date().toISOString().split('T')[0];
    }
    updateProfileStats();
}

/* -----------------------------------------------
   LANGUAGE
----------------------------------------------- */
function updateLanguage(lang, source) {
    currentLanguage = lang;

    // Sync all language selectors
    ['languageSelectTraining', 'languageSelectViewing', 'languageSelectViewingMode'].forEach(function (id) {
        const el = document.getElementById(id);
        if (el && el.value !== lang) el.value = lang;
    });

    // Re-apply translations to all steps
    wesSteps.forEach(function (step) {
        step.what = pickLang(step.whatTranslations, lang, detectedLanguage);
        step.how = pickLang(step.howTranslations, lang, detectedLanguage);
        step.why = pickLang(step.whyTranslations, lang, detectedLanguage);
    });

    // Re-render tables
    renderWESTableToContainer('wesRowsTraining');
    renderWESTableToContainer('wesRowsViewing');

    // Update inline player description
    if (wesSteps[currentStepIndex]) {
        setText('stepDescription', wesSteps[currentStepIndex].what);
    }
}

function initLanguageTranslation() {
    ['languageSelectTraining', 'languageSelectViewing', 'languageSelectViewingMode'].forEach(function (id) {
        const el = document.getElementById(id);
        if (el) el.addEventListener('change', function () { updateLanguage(this.value, id); });
    });
}

/* -----------------------------------------------
   TRANSCRIPT
----------------------------------------------- */
async function viewTranscript() {
    if (!currentVideoId) return;
    const modal = document.getElementById('transcriptModal');
    const content = document.getElementById('transcriptContent');
    if (!modal || !content) return;

    content.innerHTML = '<p>Loading...</p>';
    modal.style.display = 'block';

    try {
        const resp = await apiFetch('/videos/' + currentVideoId + '/transcript');
        if (!resp.ok) {
            content.innerHTML = '<p>No transcript available</p>';
            return;
        }
        const data = await resp.json();
        transcriptTranslations = data.translations || {};
        const text = transcriptTranslations[currentLanguage]
            || transcriptTranslations[detectedLanguage]
            || data.transcript
            || '';
        displayTranscript(text);
    } catch (e) {
        content.innerHTML = '<p>Error loading transcript</p>';
    }
}

function displayTranscript(text) {
    const content = document.getElementById('transcriptContent');
    if (!content) return;
    content.innerHTML = (text || '').split('\n')
        .map(function (line) { return '<p>' + escHtml(line) + '</p>'; })
        .join('');
}

function closeTranscriptModal() {
    const modal = document.getElementById('transcriptModal');
    if (modal) modal.style.display = 'none';
}

function downloadTranscript() {
    const content = document.getElementById('transcriptContent');
    if (!content) return;
    const text = content.innerText;
    const a = document.createElement('a');
    a.href = 'data:text/plain;charset=utf-8,' + encodeURIComponent(text);
    a.download = 'transcript_' + currentLanguage + '.txt';
    a.click();
}

/* -----------------------------------------------
   WES NUMBER DIRECT RETRIEVAL
----------------------------------------------- */
function initWESNumberRetrieval() {
    const input = document.getElementById('loadWesInput');
    const btn = document.getElementById('loadWesBtn');
    const err = document.getElementById('loadWesError');

    if (!btn || !input) return;

    btn.addEventListener('click', async function () {
        const wesNumber = input.value.trim();
        if (!wesNumber) {
            if (err) { err.textContent = 'Please enter a WES number'; err.style.display = 'block'; }
            return;
        }
        try {
            showLoading();
            const resp = await apiFetch('/videos/by-wes/' + wesNumber);
            if (resp.ok) {
                const data = await resp.json();
                if (err) err.style.display = 'none';
                input.value = '';
                await loadVideoSteps(data.id);
            } else {
                const error = await resp.json().catch(function () { return {}; });
                if (err) { err.textContent = error.detail || 'WES not found'; err.style.display = 'block'; }
            }
        } catch (e) {
            if (err) { err.textContent = 'Error loading WES'; err.style.display = 'block'; }
        } finally {
            hideLoading();
        }
    });

    input.addEventListener('keypress', function (e) {
        if (e.key === 'Enter') btn.click();
    });
}

/* -----------------------------------------------
   PROTECTION TABLE
----------------------------------------------- */
function loadProtectionTable(protectionData) {
    const table = document.getElementById('protectionTable');
    if (!table) return;

    table.innerHTML = `
        <div class="prot-cell prot-header-cell">No</div>
        <div class="prot-cell prot-header-cell">Description</div>
        <div class="prot-cell prot-header-cell">No</div>
        <div class="prot-cell prot-header-cell">Description</div>
    `;

    for (let i = 0; i < protectionData.length; i += 2) {
        const item1 = protectionData[i];
        const item2 = protectionData[i + 1] || { no: '', desc: '', required: false };
        table.innerHTML += `
            <div class="prot-cell">${item1.no}</div>
            <div class="prot-cell prot-desc ${item1.required ? 'yellow-bg' : ''}">${item1.desc}</div>
            <div class="prot-cell">${item2.no}</div>
            <div class="prot-cell prot-desc ${item2.required ? 'yellow-bg' : ''}">${item2.desc}</div>
        `;
    }
}

/* -----------------------------------------------
   WORKING POSITION
----------------------------------------------- */
function loadWorkingPosition(positionData) {
    setText('workingCode', positionData.code || '—');
    const grid = document.getElementById('workingGrid');
    if (!grid) return;
    grid.innerHTML = '';
    (positionData.positions || []).forEach(function (pos) {
        const box = document.createElement('div');
        box.className = 'pos-box ' + (pos.type || 'stand') + '-box';
        box.textContent = pos.id;
        grid.appendChild(box);
    });
}

/* -----------------------------------------------
   LOGOUT
----------------------------------------------- */
function handleLogout() {
    jlrConfirm('Are you sure you want to logout?').then(function(ok) {
        if (!ok) return;
        if (typeof logout === 'function') logout();
    });
}

/* -----------------------------------------------
   UI HELPERS
----------------------------------------------- */
function showWESTemplate() {
    const el = document.getElementById('wesTemplate');
    if (el) el.style.display = 'block';
}

function hideWESTemplate() {
    const el = document.getElementById('wesTemplate');
    if (el) el.style.display = 'none';
    clearVideoSection();
}

function clearVideoSection() {
    wesSteps = [];
    currentVideoId = null;
    _currentWESHasVideo = false;
    currentStepId = null;
    currentStepIndex = 0;
    totalStepsCount = 0;
    if (progressInterval) { clearInterval(progressInterval); progressInterval = null; }

    const vs = document.getElementById('videoSection');
    if (vs) vs.style.display = 'none';

    const pFill = document.getElementById('progressFill');
    const pText = document.getElementById('progressText');
    if (pFill) pFill.style.width = '0%';
    if (pText) pText.textContent = '0%';

    ['wesRowsTraining', 'wesRowsViewing'].forEach(function (id) {
        const el = document.getElementById(id);
        if (el) el.innerHTML = '';
    });

    const tBtn = document.getElementById('viewTranscriptBtn');
    if (tBtn) tBtn.style.display = 'none';
}

function hideEmptyStates() {
    ['emptyStateTraining', 'emptyStateViewing'].forEach(function (id) {
        const el = document.getElementById(id);
        if (el) el.style.display = 'none';
    });
}

function showEmptyStates() {
    ['emptyStateTraining', 'emptyStateViewing'].forEach(function (id) {
        const el = document.getElementById(id);
        if (el) el.style.display = '';
    });
}

function showLoading() {
    const el = document.getElementById('loadingIndicator');
    if (el) el.classList.remove('hidden');
}

function hideLoading() {
    const el = document.getElementById('loadingIndicator');
    if (el) el.classList.add('hidden');
}

function resetDropdown(id, placeholder) {
    const sel = document.getElementById(id);
    if (!sel) return;
    sel.innerHTML = '<option value="">' + placeholder + '</option>';
    sel.disabled = true;
}

function setText(id, val) {
    const el = document.getElementById(id);
    if (el) el.textContent = val;
}

function escHtml(s) {
    return String(s || '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
}

function capitalize(s) {
    return s ? s.replace(/-/g, ' ').replace(/\b\w/g, function (c) { return c.toUpperCase(); }) : '';
}

function toDict(v) {
    if (v && typeof v === 'object' && !Array.isArray(v)) return v;
    return { en: String(v || '—') };
}

function pickLang(dict, lang, fallback) {
    if (!dict) return '—';
    return dict[lang] || dict[fallback] || dict['en'] || Object.values(dict)[0] || '—';
}

function initModalClose() {
    window.addEventListener('click', function (e) {
        const profileModal = document.getElementById('profileModal');
        if (e.target === profileModal) profileModal.style.display = 'none';
    });
}

/* -----------------------------------------------
   PRINT PDF GENERATION (Repeating Headers)
   ----------------------------------------------- */
function generatePrintPDF() {
    const printArea = document.getElementById('wesPrintArea');
    if (!printArea) return;
    printArea.innerHTML = '';

    const sourceWes = document.querySelector('#wesTemplate .wes-container');
    if (!sourceWes) {
        jlrAlert('Please load a WES first.');
        return;
    }

    const masterTable = document.createElement('table');
    masterTable.className = 'print-master-table';

    // THEAD
    const thead = document.createElement('thead');
    thead.className = 'print-header';

    // 1. Brand
    const tr1 = document.createElement('tr');
    const td1 = document.createElement('td');
    const brand = sourceWes.querySelector('.brand-header').cloneNode(true);
    brand.style.display = 'flex'; // Let it flex, it's inside td
    td1.appendChild(brand);
    tr1.appendChild(td1);
    thead.appendChild(tr1);

    // 2. Master Info
    const tr2 = document.createElement('tr');
    const td2 = document.createElement('td');

    // We convert the master-wrapper flexbox into a 100% width table so Chrome repeats it
    const infoTable = document.createElement('table');
    infoTable.style.width = '100%';
    infoTable.style.borderCollapse = 'collapse';
    infoTable.style.tableLayout = 'fixed';

    const ir = document.createElement('tr');

    const leftPart = document.createElement('td');
    leftPart.style.width = '60%';
    leftPart.style.verticalAlign = 'top';
    leftPart.style.padding = '0';
    const leftClone = sourceWes.querySelector('.left-half').cloneNode(true);
    leftClone.style.borderBottom = 'none'; // The outer table handles borders
    leftPart.appendChild(leftClone);

    const rightPart = document.createElement('td');
    rightPart.style.width = '40%';
    rightPart.style.verticalAlign = 'top';
    rightPart.style.padding = '0';
    const rightClone = sourceWes.querySelector('.right-half').cloneNode(true);
    rightPart.appendChild(rightClone);

    ir.appendChild(leftPart);
    ir.appendChild(rightPart);
    infoTable.appendChild(ir);

    td2.appendChild(infoTable);
    tr2.appendChild(td2);
    thead.appendChild(tr2);

    // 3. Column Headers
    const tr3 = document.createElement('tr');
    const td3 = document.createElement('td');
    const cols = sourceWes.querySelector('.wes-column-headers').cloneNode(true);
    td3.appendChild(cols);
    tr3.appendChild(td3);
    thead.appendChild(tr3);

    masterTable.appendChild(thead);

    // TBODY
    const tbody = document.createElement('tbody');
    const stepRows = document.querySelectorAll('#wesRowsTraining .wes-row');

    if (stepRows.length === 0) {
        const tr = document.createElement('tr');
        const td = document.createElement('td');
        td.textContent = "No steps found.";
        td.style.padding = '20px';
        tr.appendChild(td);
        tbody.appendChild(tr);
    } else {
        stepRows.forEach(row => {
            const tr = document.createElement('tr');
            const td = document.createElement('td');
            td.style.padding = '0';

            const rowClone = row.cloneNode(true);
            rowClone.style.animation = 'none';
            rowClone.style.opacity = '1';
            rowClone.style.transform = 'none';

            td.appendChild(rowClone);
            tr.appendChild(td);
            tbody.appendChild(tr);
        });
    }

    masterTable.appendChild(tbody);
    printArea.appendChild(masterTable);

    setTimeout(() => {
        window.print();
    }, 600);
}


/* ---------------------------------------------------------------
   MODAL ALERT SYSTEM (replaces browser alerts)
--------------------------------------------------------------- */
function jlrAlert(msg, type = 'info', title = null) {
    return new Promise(function(resolve) {
        const configs = {
            success: { icon: '?', bg: '#f0fdf4', border: '#22c55e', defaultTitle: 'Success' },
            error:   { icon: '?', bg: '#fff1f2', border: '#ef4444', defaultTitle: 'Error' },
            warning: { icon: '??', bg: '#fffbeb', border: '#f59e0b', defaultTitle: 'Warning' },
            info:    { icon: '??', bg: '#eff6ff', border: '#3b82f6', defaultTitle: 'Info' },
        };
        const cfg = configs[type] || configs.info;
        const overlay = document.getElementById('jlrAlertOverlay');
        const iconEl  = document.getElementById('jlrAlertIcon');
        const titleEl = document.getElementById('jlrAlertTitle');
        const msgEl   = document.getElementById('jlrAlertMsg');
        const btnsEl  = document.getElementById('jlrAlertBtns');
        const box     = document.getElementById('jlrAlertBox');
        iconEl.textContent = cfg.icon;
        iconEl.style.background = cfg.bg;
        titleEl.textContent = title || cfg.defaultTitle;
        msgEl.textContent = msg;
        box.style.borderTop = '4px solid ' + cfg.border;
        btnsEl.innerHTML = '';
        const okBtn = document.createElement('button');
        okBtn.textContent = 'OK';
        okBtn.style.cssText = 'padding:10px 28px;background:#6366f1;color:white;border:none;border-radius:8px;font-family:Inter,sans-serif;font-size:14px;font-weight:600;cursor:pointer;transition:all 0.2s;';
        okBtn.onmouseover = () => okBtn.style.background = '#4f46e5';
        okBtn.onmouseout  = () => okBtn.style.background = '#6366f1';
        okBtn.onclick = function() { overlay.style.display = 'none'; resolve(true); };
        btnsEl.appendChild(okBtn);
        overlay.style.display = 'flex';
        overlay.style.alignItems = 'center';
        overlay.style.justifyContent = 'center';
        okBtn.focus();
    });
}

function jlrConfirm(msg, title = 'Confirm Action') {
    return new Promise(function(resolve) {
        const overlay = document.getElementById('jlrAlertOverlay');
        const iconEl  = document.getElementById('jlrAlertIcon');
        const titleEl = document.getElementById('jlrAlertTitle');
        const msgEl   = document.getElementById('jlrAlertMsg');
        const btnsEl  = document.getElementById('jlrAlertBtns');
        const box     = document.getElementById('jlrAlertBox');
        iconEl.textContent = '?';
        iconEl.style.background = '#f0f9ff';
        titleEl.textContent = title;
        msgEl.textContent = msg;
        box.style.borderTop = '4px solid #6366f1';
        btnsEl.innerHTML = '';
        const cancelBtn = document.createElement('button');
        cancelBtn.textContent = 'Cancel';
        cancelBtn.style.cssText = 'padding:10px 24px;background:#f1f5f9;color:#475569;border:1.5px solid #e2e8f0;border-radius:8px;font-family:Inter,sans-serif;font-size:14px;font-weight:600;cursor:pointer;';
        cancelBtn.onclick = function() { overlay.style.display = 'none'; resolve(false); };
        const confirmBtn = document.createElement('button');
        confirmBtn.textContent = 'Confirm';
        confirmBtn.style.cssText = 'padding:10px 24px;background:#6366f1;color:white;border:none;border-radius:8px;font-family:Inter,sans-serif;font-size:14px;font-weight:600;cursor:pointer;';
        confirmBtn.onmouseover = () => confirmBtn.style.background = '#4f46e5';
        confirmBtn.onmouseout  = () => confirmBtn.style.background = '#6366f1';
        confirmBtn.onclick = function() { overlay.style.display = 'none'; resolve(true); };
        btnsEl.appendChild(cancelBtn);
        btnsEl.appendChild(confirmBtn);
        overlay.style.display = 'flex';
        overlay.style.alignItems = 'center';
        overlay.style.justifyContent = 'center';
        cancelBtn.focus();
    });
}

function showPageLoading(text = 'Loading WES data…') {
    const ov = document.getElementById('pageLoadingOverlay');
    const tx = document.getElementById('overlayText');
    if (tx) tx.textContent = text;
    if (ov) ov.classList.add('visible');
}

function hidePageLoading() {
    const ov = document.getElementById('pageLoadingOverlay');
    if (ov) ov.classList.remove('visible');
}

/* -----------------------------------------------
   APQP CONTROL PLAN INTEGRATION (MODAL GRID)
----------------------------------------------- */
window._currentStepFailures = []; // cache for backtracking

window.openAPQPFailuresForStep = async function(stepNum) {
    if(!selectedStationId) { 
        alert("Please select a Station layout configuration first."); 
        return; 
    }
    
    const modal = document.getElementById('apqpModal');
    const title = document.getElementById('apqpModalTitle');
    const sub = document.getElementById('apqpModalSub');
    const body = document.getElementById('apqpModalBody');

    if(modal) modal.style.display = 'block';
    if(title) title.innerHTML = '?? Failure Modes (PFMEA)';
    if(sub) sub.textContent = `Station Profile | Step ${stepNum}`;
    if(body) body.innerHTML = '<div style="color:#64748b;text-align:center;padding:32px;"><i class="fa-solid fa-circle-notch fa-spin text-2xl mr-2"></i> Loading failure database...</div>';

    try {
        let failures = [];
        
        // Priority 1: Use gspas FMEA data if it exists in the cached WES data
        if (currentWESData && currentWESData.fmea && currentWESData.fmea.length > 0) {
            // Map gspas FMEA to the table format
            failures = currentWESData.fmea
                .filter(f => String(f.elem_no) === String(stepNum))
                .map(f => ({
                    PFMEA_ID: f.fmea_id || f._id,
                    Failure_Mode: f.failure_mode || "Unknown",
                    Effect: (f.effects || []).join("; "),
                    Severity: f.severity || 0,
                    SC: f.rpn > 50 ? "YES" : "No", // Simulated Criticality logic
                    _isgspas: true // Flag to indicate source
                }));
        }

        // Priority 2: Fallback to workbook fetch if no gspas data found for this step
        if (failures.length === 0) {
            const failResp = await fetch(`/apqp/failure-modes-by-step?station_id=${selectedStationId}&step=${stepNum}`);
            failures = await failResp.json();
        }

        window._currentStepFailures = failures; // cache
        
        if (!failures || failures.length === 0) {
            if(body) body.innerHTML = `<div style="color:#64748b;text-align:center;padding:32px;"><i class="fa-solid fa-triangle-exclamation mr-1"></i> No matching Risk Data (FMEA/Control Plan) found for Step ${stepNum}.</div>`;
            return;
        }

        renderFailureModesTable();
    } catch (err) {
        console.error("Risk data fetch error:", err);
        if(body) body.innerHTML = `<div style="color:#b91c1c;text-align:center;padding:32px;">Failed connecting to process safety database.</div>`;
    }
}

function renderFailureModesTable() {
    const body = document.getElementById('apqpModalBody');
    const title = document.getElementById('apqpModalTitle');
    if(title) title.innerHTML = '?? Failure Modes (PFMEA)';
    
    const failures = window._currentStepFailures;

    let html = `
        <table style="width:100%; border-collapse:collapse; background:#fff; border-radius:12px; overflow:hidden; border:1px solid #e2e8f0; font-size:13px; box-shadow:0 4px 6px -1px rgba(0,0,0,0.05);">
            <thead style="background:#f1f5f9; color:#475569;">
                <tr>
                    <th style="padding:14px 16px; text-align:left; font-weight:600; font-size:12px; letter-spacing:0.03em; border-bottom:1px solid #e2e8f0; width:40%;">Failure Mode</th>
                    <th style="padding:14px 16px; text-align:left; font-weight:600; font-size:12px; border-bottom:1px solid #e2e8f0; width:40%;">Effect</th>
                    <th style="padding:14px; text-align:center; font-weight:600; font-size:12px; border-bottom:1px solid #e2e8f0; width:10%;">Severity</th>
                    <th style="padding:14px; text-align:center; font-weight:600; font-size:12px; border-bottom:1px solid #e2e8f0; width:10%;">SC</th>
                </tr>
            </thead>
            <tbody>
    `;

    html += failures.map(f => {
        return `
            <tr onclick="toggleAPQPControls('${f.PFMEA_ID}')" style="cursor:pointer; border-bottom:1px solid #f1f5f9; transition:background 0.2s;" onmouseover="this.style.background='#f8fafc'" onmouseout="this.style.background='#fff'">
                <td style="padding:14px 16px; font-weight:700; color:#0284c7; display:flex; align-items:center; gap:8px;">
                    <i id="caret-${f.PFMEA_ID}" class="fa-solid fa-chevron-right" style="transition:transform 0.2s; font-size:11px; color:#64748b;"></i>
                    <span>${f.Failure_Mode}</span>
                </td>
                <td style="padding:14px 16px; color:#475569;">${f.Effect}</td>
                <td style="padding:14px; text-align:center; font-weight:600; color:#334155;">${f.Severity}</td>
                <td style="padding:14px; text-align:center; font-weight:700; color:${f.SC==='YES'?'#b91c1c':'#64748b'}">${f.SC || 'No'}</td>
            </tr>
            <!-- Accordion Drawer Row -->
            <tr id="drawer-${f.PFMEA_ID}" style="display:none; background:#f8fafc;">
                <td colspan="5" style="padding:16px; border-bottom:1px solid #e2e8f0;">
                    <div id="controls-list-${f.PFMEA_ID}">
                        <!-- Control Plan tables get rendered inline -->
                    </div>
                </td>
            </tr>
        `;
    }).join('');

    html += `</tbody></table>`;
    if(body) body.innerHTML = html;
}

window.toggleAPQPControls = async function(pfmeaId) {
    const drawer = document.getElementById(`drawer-${pfmeaId}`);
    const caret = document.getElementById(`caret-${pfmeaId}`);
    const list = document.getElementById(`controls-list-${pfmeaId}`);

    if(!drawer || !caret || !list) return;

    if (drawer.style.display === 'none') {
        drawer.style.display = 'table-row';
        caret.style.transform = 'rotate(90deg)';
        
        if (list.innerHTML.trim() === '' || list.innerHTML.includes('<!-- Control Plan tables')) {
            list.innerHTML = '<div style="color:#059669; font-size:12px; padding:12px;"><i class="fa-solid fa-circle-notch fa-spin mr-1"></i> Loading Control Plans Grid...</div>';
            
            try {
                let controls = [];

                // Priority 1: gspas Control Plan cache
                if (currentWESData && currentWESData.control_plan) {
                    controls = currentWESData.control_plan
                        .filter(c => String(c.fmea_id) === String(pfmeaId))
                        .map(c => ({
                            Characteristic: c.operation_description || "—",
                            Specification: c.specification_tolerance || "—",
                            Device: c.control || "—",
                            Method: c.evaluation_measurement_method || "—",
                            Frequency: c.sample_frequency || "—",
                            Sample_Size: c.sample_size || "—",
                            Reaction_Plan: "Check SOP",
                            Owner: "Operator",
                            Efficacy: "Verified"
                        }));
                }

                // Priority 2: Workbook fetch fallback
                if (controls.length === 0) {
                    const resp = await fetch(`/apqp/controls/${pfmeaId}`);
                    controls = await resp.json();
                }

                if (controls.length === 0) {
                    list.innerHTML = `<div style="color:#64748b; font-size:12px; padding:12px;"><i class="fa-solid fa-circle-info mr-1"></i> No mitigation procedures defined for this problem row.</div>`;
                    return;
                }

                let html = `
                    <div style="background:#fff; border:1px solid #e2e8f0; border-radius:8px; overflow:hidden; box-shadow:0 2px 4px rgba(0,0,0,0.04);">
                        <table style="width:100%; border-collapse:collapse; font-size:12px; min-width:850px;">
                            <thead style="background:#ecfdf5; color:#065f46;">
                                <tr>
                                    <th style="padding:10px; border-right:1px solid #e2e8f0; text-align:left; font-weight:700;">Characteristic</th>
                                    <th style="padding:10px; border-right:1px solid #e2e8f0; text-align:left; font-weight:700;">Specification</th>
                                    <th style="padding:10px; border-right:1px solid #e2e8f0; text-align:left; font-weight:700;">Device / Tool</th>
                                    <th style="padding:10px; border-right:1px solid #e2e8f0; text-align:left; font-weight:700;">Method</th>
                                    <th style="padding:10px; border-right:1px solid #e2e8f0; text-align:center; font-weight:700;">Freq</th>
                                    <th style="padding:10px; border-right:1px solid #e2e8f0; text-align:center; font-weight:700;">Sample</th>
                                    <th style="padding:10px; border-right:1px solid #e2e8f0; text-align:left; font-weight:700;">Reaction Plan</th>
                                    <th style="padding:10px; border-right:1px solid #e2e8f0; text-align:center; font-weight:700;">Owner</th>
                                    <th style="padding:10px; text-align:center; font-weight:700;">Efficacy</th>
                                </tr>
                            </thead>
                            <tbody>
                `;

                html += controls.map(c => `
                    <tr style="border-top:1px solid #e2e8f0;">
                        <td style="padding:10px; border-right:1px solid #e2e8f0; font-weight:600; color:#1e293b; background:#f9fbfa;">${c.Characteristic}</td>
                        <td style="padding:10px; border-right:1px solid #e2e8f0; font-family:monospace; color:#065f46;">${c.Specification}</td>
                        <td style="padding:10px; border-right:1px solid #e2e8f0; color:#475569;">${c.Device || 'Visual'}</td>
                        <td style="padding:10px; border-right:1px solid #e2e8f0; color:#475569;">${c.Method}</td>
                        <td style="padding:10px; border-right:1px solid #e2e8f0; text-align:center; color:#334155;">${c.Frequency}</td>
                        <td style="padding:10px; border-right:1px solid #e2e8f0; text-align:center; color:#334155;">${c.Sample_Size}</td>
                        <td style="padding:10px; border-right:1px solid #e2e8f0; color:#9f1239; font-weight:500; background:#fff1f2;">${c.Reaction || 'No explicit reaction'}</td>
                        <td style="padding:10px; border-right:1px solid #e2e8f0; text-align:center; color:#475569;">${c.Responsibility || 'Operator'}</td>
                        <td style="padding:10px; text-align:center; font-weight:700; color:#059669;">${c.Effectiveness || '—'}</td>
                    </tr>
                `).join('');

                html += `</tbody></table></div>`;
                list.innerHTML = html;
            } catch (err) {
                list.innerHTML = `<div style="color:#ef4444; font-size:12px; padding:12px;">Failed connecting to Control Plan source.</div>`;
            }
        }
    } else {
        drawer.style.display = 'none';
        caret.style.transform = 'rotate(0deg)';
    }
}

window.closeAPQPModal = function() {
    const modal = document.getElementById('apqpModal');
    if(modal) modal.style.display = 'none';
}



// ==========================================
// OPERATOR TASK CENTER (Proactive Change MGMT)
// ==========================================
let taskPollingInterval = null;

async function loadOperatorTasks() {
    const list = document.getElementById('taskListContainer');
    const badge = document.getElementById('taskCountBadge');
    
    try {
        const res = await fetch('/operator/tasks', {
            headers: { 'Authorization': `Bearer ${localStorage.getItem('token')}` }
        });
        if (!res.ok) return;
        
        const tasks = await res.json();
        
        // Update Badge
        if (tasks.length > 0) {
            badge.textContent = tasks.length;
            badge.style.display = 'flex';
            // If sidebar is closed, maybe pulse the button?
        } else {
            badge.style.display = 'none';
        }

        if (tasks.length === 0) {
            list.innerHTML = `
                <div style="text-align:center; padding:60px 20px; color:var(--text-muted)">
                    <div style="font-size:40px; margin-bottom:15px; opacity:0.3;"><i class="fa-solid fa-check-circle"></i></div>
                    <div style="font-weight:700; color:var(--text-main)">All caught up!</div>
                    <div style="font-size:12px; margin-top:5px">No pending process updates for your station.</div>
                </div>`;
            return;
        }

        list.innerHTML = tasks.map(t => `
            <div class="task-item" id="task-${t._id}">
                <div class="task-meta">${t.type.replace('_', ' ')} • ${fmtTaskDate(t.created_at)}</div>
                <div class="task-title">${t.description}</div>
                <div class="task-desc">Engineering has updated the process GSPAS structure. Please review the new steps and update your workspace accordingly.</div>
                <button onclick="completeTask('${t._id}')" class="video-btn" style="width:100%; padding:8px; font-size:12px; background:#10b981">
                    <i class="fa-solid fa-check"></i> Mark as Understood
                </button>
            </div>
        `).join('');

    } catch (err) {
        console.error("Task fetch error:", err);
    }
}

function toggleTaskSidebar() {
    const sidebar = document.getElementById('taskSidebar');
    sidebar.classList.toggle('active');
    if (sidebar.classList.contains('active')) {
        loadOperatorTasks();
    }
}

window.completeTask = async function(taskId) {
    const btn = document.querySelector(`#task-${taskId} button`);
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<i class="fa-solid fa-circle-notch fa-spin"></i> Processing...';
    }
    
    try {
        const res = await fetch(`/operator/tasks/${taskId}/complete`, {
            method: 'POST',
            headers: { 
                'Authorization': `Bearer ${localStorage.getItem('token')}`,
                'Content-Type': 'application/json'
            }
        });
        
        if (res.ok) {
            const item = document.getElementById(`task-${taskId}`);
            item.style.opacity = '0.5';
            item.style.transform = 'scale(0.95)';
            setTimeout(() => {
                loadOperatorTasks();
            }, 300);
        } else {
            throw new Error("Failed to complete");
        }
    } catch (err) {
        jlrAlert("Failed to complete task. Please try again.", "error");
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '<i class="fa-solid fa-check"></i> Mark as Understood';
        }
    }
};

function fmtTaskDate(iso) {
    if (!iso) return 'Recent';
    const d = new Date(iso);
    return d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short' });
}

// Global Initialization
(function initProactiveChangeLogic() {
    window.addEventListener('load', () => {
        loadOperatorTasks();
        // Poll every 2 minutes
        taskPollingInterval = setInterval(loadOperatorTasks, 120000);
    });
})();


