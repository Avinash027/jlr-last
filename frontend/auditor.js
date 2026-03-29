console.log("Auditor Dashboard Script v3 Loading (Recovery Mode)...");
/* ═══════════════════════════════════════════════════════════════
   auditor.js — WES Auditor Dashboard
   Standardized Line → Station → QPS → WES cascade
   Provides Audit Decision flows (YES/NO) and APQP connectivity
═══════════════════════════════════════════════════════════════ */

/* ── State ──────────────────────────────────────── */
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
let currentMode = 'auditing'; // Auditors are always auditing
let trainingHistory = [];
let currentWESData = null; 
let selectedStationId = null;
let selectedQPSId = null;
let selectedVideoId = null;

let currentTicketNumber = '';
let currentVINNumber = '';

/* ── Boot ───────────────────────────────────────── */
document.addEventListener('DOMContentLoaded', function () {
    if (typeof requireAuth === 'function' && !requireAuth('auditor')) return;

    loadUserInfo();
    loadLines(); 
    initCollapsibles();
    initWESNumberRetrieval();
    initModalClose();
});

/* ═══════════════════════════════════════════════
   AUTH HELPERS
═══════════════════════════════════════════════ */
function getToken() { return localStorage.getItem('token') || ''; }
function getAuthHeader() { return 'Bearer ' + getToken(); }

/* ═══════════════════════════════════════════════
   USER INFO + PROFILE MODAL
═══════════════════════════════════════════════ */
function loadUserInfo() {
    const user = JSON.parse(localStorage.getItem('user') || '{}');
    setUserInitials(user);
    populateProfileModal(user);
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
        tbody.innerHTML = '<tr><td colspan="6" style="text-align:center;color:#9ca3af;padding:28px;">No audit history yet</td></tr>';
        return;
    }
    tbody.innerHTML = '';
    trainingHistory.forEach(function (h) {
        const pct = Math.round(h.progress || 0);
        const tr = document.createElement('tr');
        tr.innerHTML = `
            <td><strong style="font-size:11px;">${h.wesNumber || '—'}</strong></td>
            <td style="max-width:180px;white-space:normal;font-size:11px;color:#6b7280;">${h.description || '—'}</td>
            <td style="font-size:11px;">${h.station || '—'}</td>
            <td>
                <div style="display:flex;align-items:center;gap:8px;">
                    <div class="progress-bar-small" style="flex:1;"><div class="progress-fill-small" style="width:${pct}%"></div></div>
                    <span style="font-size:10px;color:#6b7280;min-width:28px;text-align:right;">${pct}%</span>
                </div>
            </td>
            <td><span class="status-badge status-completed">${capitalize(h.status || 'audited')}</span></td>
            <td style="font-size:11px;color:#9ca3af;">${h.lastUpdated || '—'}</td>
        `;
        tbody.appendChild(tr);
    });
}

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
}

/* ═══════════════════════════════════════════════
   STATIONS → QPS → WES CASCADE
═══════════════════════════════════════════════ */
async function loadLines() {
    const sel = document.getElementById('lineSelect');
    if (!sel) return;
    try {
        const resp = await apiFetch('/erp/lines');
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const lines = await resp.json();
        sel.innerHTML = '<option value="">Select Line...</option>';
        (Array.isArray(lines) ? lines : []).forEach(l => {
            const opt = document.createElement('option');
            opt.value = l.line_code || l.line_id;
            opt.textContent = (l.line_code || '') + ' — ' + (l.name || l.line_name || '');
            sel.appendChild(opt);
        });
    } catch (e) {
        sel.innerHTML = '<option value="">⚠ Error lines</option>';
        console.error('loadLines error:', e);
    }
}

async function onLineChange(e) {
    const lineCode = e.target.value;
    resetDropdown('stationSelect', 'Select Station...');
    resetDropdown('qpsSelect', 'Select station first...');
    resetDropdown('wesSelect', 'Select operator first...');
    hideWESTemplate();
    if (lineCode) loadStations(lineCode);
}

async function loadStations(lineCode) {
    const sel = document.getElementById('stationSelect');
    if (!sel) return;
    sel.innerHTML = '<option value="">Loading stations...</option>';
    try {
        const url = '/erp/stations' + (lineCode ? '?line_code=' + lineCode : '');
        const resp = await apiFetch(url);
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const stations = await resp.json();
        sel.innerHTML = '<option value="">Select Station...</option>';
        (Array.isArray(stations) ? stations : []).forEach(s => {
            const opt = document.createElement('option');
            opt.value = s.id || s._id;
            opt.textContent = (s.station_code || s.station_number || 'STN') + ' — ' + (s.name || s.station_name || '—');
            opt.dataset.num = s.station_code || s.station_number || '';
            opt.dataset.name = s.name || s.station_name || '';
            sel.appendChild(opt);
        });
        sel.disabled = false;
    } catch (e) {
        sel.innerHTML = '<option value="">⚠ Error stations</option>';
    }
}

async function onStationChange(e) {
    const stationId = e.target.value;
    selectedStationId = stationId;
    resetDropdown('qpsSelect', 'Select operator...');
    resetDropdown('wesSelect', 'Select operator first...');
    hideWESTemplate();
    if (!stationId) return;

    const qpsSel = document.getElementById('qpsSelect');
    qpsSel.innerHTML = '<option value="">Loading operators...</option>';
    try {
        const resp = await apiFetch('/erp/stations/' + stationId + '/operators');
        const ops = await resp.json();
        qpsSel.innerHTML = '<option value="">Select Operator...</option>';
        (Array.isArray(ops) ? ops : []).forEach(op => {
            const o = document.createElement('option');
            o.value = op.id || op._id;
            o.textContent = (op.qps_id || 'QPS') + ' — ' + (op.name || op.operator_name || '—');
            o.dataset.qpsId = op.qps_id || '';
            o.dataset.name = op.name || op.operator_name || '';
            qpsSel.appendChild(o);
        });
        qpsSel.disabled = false;
    } catch (e) { qpsSel.innerHTML = '<option value="">⚠ Failed</option>'; }
}

async function onQPSChange(e) {
    const opId = e.target.value;
    selectedQPSId = opId;
    resetDropdown('wesSelect', 'Select WES...');
    hideWESTemplate();
    if (!opId) return;

    const wesSel = document.getElementById('wesSelect');
    wesSel.innerHTML = '<option value="">Loading WES...</option>';
    try {
        const resp = await apiFetch('/erp/operators/' + opId + '/wes');
        const list = await resp.json();
        wesSel.innerHTML = '<option value="">Select WES...</option>';
        (Array.isArray(list) ? list : []).forEach(w => {
            const o = document.createElement('option');
            o.value = w.id;
            o.textContent = (w.wes_number || w.id) + (w.description ? ' — ' + w.description.substring(0, 50) : '');
            o.dataset.wesNo = w.wes_number || '';
            o.dataset.desc = w.description || '';
            o.dataset.gspas = w.gspas_number || '';
            o.dataset.dept = w.department || '';
            o.dataset.area = w.area || '';
            o.dataset.model = w.model || '';
            o.dataset.care = w.care_point || '';
            wesSel.appendChild(o);
        });
        wesSel.disabled = false;
    } catch (e) { wesSel.innerHTML = '<option value="">⚠ Failed</option>'; }
}

async function onWESChange(e) {
    const videoId = e.target.value;
    const opt = e.target.options[e.target.selectedIndex];
    if (!videoId) { hideWESTemplate(); return; }
    
    if (opt) {
        setText('wesNo', opt.dataset.wesNo || '—');
        setText('qpsNo', document.getElementById('qpsSelect').options[document.getElementById('qpsSelect').selectedIndex]?.dataset.qpsId || '—');
        setText('elementDesc', opt.dataset.desc || '—');
        setText('wesDate', new Date().toLocaleDateString('en-GB'));
        setText('department', opt.dataset.dept || 'Assembly');
        setText('area', opt.dataset.area || '—');
        setText('model', opt.dataset.model || '—');
        setText('carePoint', opt.dataset.care || '—');
        setText('gspasNo', opt.dataset.gspas || '—');
    }

    showLoading();
    try { await loadVideoSteps(videoId); } finally { hideLoading(); }
}

function handleProceed() {
    const ticket = document.getElementById('ticketNumberInput').value.trim();
    const vin = document.getElementById('vinNumberInput').value.trim();
    if (!ticket || !vin) {
        jlrAlert('❌ Error: Both Ticket Number and VIN Number are compulsory.');
        return;
    }
    currentTicketNumber = ticket; currentVINNumber = vin;
    document.getElementById('ticketNumberInput').disabled = true;
    document.getElementById('vinNumberInput').disabled = true;
    document.getElementById('lineSelect').disabled = false;
    const btn = document.getElementById('proceedBtn');
    if (btn) { btn.textContent = '✅ UNLOCKED'; btn.style.background = '#10b981'; btn.disabled = true; }
}

/* ═══════════════════════════════════════════════
   LOAD VIDEO STEPS
   ═══════════════════════════════════════════════ */
async function loadVideoSteps(videoId) {
    try {
        const resp = await apiFetch('/videos/' + videoId);
        const videoData = await resp.json();
        currentWESData = videoData;
        detectedLanguage = videoData.detected_language || 'en';
        currentLanguage = detectedLanguage;
        currentVideoId = videoId;
        currentFullVideoPath = videoData.video_path ? (API_BASE + '/' + videoData.video_path.replace(/^\//, '')) : '';

        // Standard enrichment (tools, protection, etc)
        enrichWESSheetFromVideoData(videoData);

        wesSteps = (videoData.steps || []).map((step, i) => {
            const whatDict = toDict(step.what);
            const howDict = toDict(step.how);
            const whyDict = toDict(step.why);
            return {
                id: step._id || step.id || '',
                stepnumber: step.step_number || (i + 1),
                duration: (step.end_time - step.start_time) || 30,
                start_time: step.start_time || 0,
                end_time: step.end_time || 30,
                thumbnailpath: step.thumbnail_path || '',
                segmentvideopath: step.segment_video_path || '',
                whatTranslations: whatDict,
                howTranslations: howDict,
                whyTranslations: whyDict,
                what: pickLang(whatDict, currentLanguage, detectedLanguage),
                how: pickLang(howDict, currentLanguage, detectedLanguage),
                why: pickLang(whyDict, currentLanguage, detectedLanguage),
                icons: Array.isArray(step.icons) ? step.icons : [],
                audit_status: step.audit_status || null,
                comments: [] 
            };
        });

        await loadCommentsForSteps();
        showWESTemplate();
        renderWESTableToContainer('wesRows');
        setupVideoSection();
    } catch (e) {
        console.error('loadVideoSteps error:', e);
    }
}

function enrichWESSheetFromVideoData(videoData) {
    setText('toolContent', (videoData.tools_required || []).join(', ') || 'Torque Wrench 25Nm');
    setText('attachmentContent', 'Standard Bit');
    setText('nomContent', '25');
    setText('varContent', '±2');
    loadProtectionTable([
        { no: '1', desc: 'Safety Gloves', required: true },
        { no: '2', desc: 'Safety Glasses', required: true },
        { no: '3', desc: 'Safety Shoes', required: true },
        { no: '4', desc: 'Ear Protection', required: false },
        { no: '5', desc: 'Hi-Vis Vest', required: true },
        { no: '6', desc: 'Hard Hat', required: false },
    ]);
    loadWorkingPosition({ code: 'S', positions: [{ id: 'A', type: 'stand' }] });
}

function renderWESTableToContainer(containerId) {
    const container = document.getElementById(containerId);
    if (!container) return;
    container.innerHTML = '';
    
    wesSteps.forEach((step, index) => {
        const row = document.createElement('div');
        row.className = 'wes-row';
        const stepId = step.id;
        const fallbackSvg = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 400 300'%3E%3Crect fill='%23e2e8f0' width='400' height='300'/%3E%3C/svg%3E";
        const thumbSrc = step.thumbnailpath ? (API_BASE + '/' + step.thumbnailpath.replace(/^\//, '')) : fallbackSvg;

        row.innerHTML = `
            <div class="process-number">
                <div class="process-step-label">STEP ${step.stepnumber}</div>
                <div class="process-step-icon-col">
                    <div class="wes-icon-container" style="flex-direction:column;gap:4px;">
                        ${(step.icons.length ? step.icons : ['knack']).map(icon => `<div class="icon-${icon}"></div>`).join('')}
                    </div>
                </div>
            </div>
            <div class="content-section">
                <div class="what-section" style="display:flex;justify-content:space-between;align-items:flex-start;">
                    <div style="flex:1;padding-right:16px;"><strong>WHAT</strong><p>${escHtml(step.what)}</p></div>
                    <button onclick="openAPQPFailuresForStep('${step.stepnumber}')" class="cp-btn">
                        <i class="fa-solid fa-shield-halved"></i><span>Control<br>Plan</span>
                    </button>
                </div>
                <div class="how-why-grid">
                    <div class="how-section"><strong>HOW</strong><p>${escHtml(step.how)}</p></div>
                    <div class="why-section"><strong>WHY</strong><p>${escHtml(step.why)}</p></div>
                </div>

                <div class="audit-decision-bar" id="audit-bar-${stepId}">
                    <span>Audit Decision:</span>
                    <button id="audit-yes-${stepId}" onclick="auditStepYes('${stepId}')">✅ OK</button>
                    <button id="audit-no-${stepId}" onclick="auditStepNo('${stepId}')">❌ NOT OK</button>
                    <span id="audit-status-${stepId}" class="audit-status-label ${step.audit_status === 'approved' ? 'status-approved' : (step.comments.length ? 'status-flagged' : 'status-pending')}">
                        ${step.audit_status === 'approved' ? '✅ Approved' : (step.comments.length ? '🚩 Flagged' : 'Pending')}
                    </span>
                </div>

                <div id="audit-comment-box-${stepId}" style="display:none;margin-top:12px;padding:15px;background:#fff7ed;border-radius:8px;border:1px solid #fdba74;">
                    <p style="font-size:12px;font-weight:700;margin-bottom:8px;">Please describe the issue:</p>
                    <textarea id="audit-comment-text-${stepId}" style="width:100%;height:60px;padding:8px;border-radius:6px;border:1px solid #cbd5e1;"></textarea>
                    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:10px;">
                        <button onclick="cancelAuditNo('${stepId}')">Cancel</button>
                        <button onclick="submitAuditComment('${stepId}')" style="background:#ef4444;color:#fff;">Submit</button>
                    </div>
                </div>
                
                ${step.comments.length ? `
                <div style="margin:10px;padding:10px;background:#fef2f2;border-radius:8px;font-size:12px;border:1px solid #fecaca;">
                    <h5 style="color:#991b1b;margin-bottom:5px;">Recent Comments:</h5>
                    ${step.comments.map(c => `<div><strong>${new Date(c.created_at).toLocaleDateString()}:</strong> ${escHtml(c.comment)}</div>`).join('')}
                </div>` : ''}
            </div>
            <div class="video-thumbnail-container" onclick="playStepVideo('${stepId}', '${step.segmentvideopath}', ${index})">
                <img src="${thumbSrc}" class="video-thumbnail">
                <div class="play-overlay"><div class="play-icon">▶</div></div>
                <div class="thumbnail-caption">${Math.round(step.duration)}s</div>
            </div>
        `;
        container.appendChild(row);
    });
}

/* ═══════════════════════════════════════════════
   AUDIT DECISION HANDLERS
   ═══════════════════════════════════════════════ */
async function auditStepYes(stepId) {
    try {
        const resp = await apiFetch('/steps/' + stepId + '/audit', { method: 'POST' });
        if (resp.ok) {
            jlrAlert('Step marked as OK', 'success');
            const statusEl = document.getElementById('audit-status-' + stepId);
            if (statusEl) {
                statusEl.textContent = '✅ Approved';
                statusEl.className = 'audit-status-label status-approved';
            }
        }
    } catch (e) {
        jlrAlert('Error saving audit', 'error');
    }
}

function auditStepNo(stepId) {
    document.getElementById('audit-comment-box-' + stepId).style.display = 'block';
}

function cancelAuditNo(stepId) {
    document.getElementById('audit-comment-box-' + stepId).style.display = 'none';
}

async function submitAuditComment(stepId) {
    const text = document.getElementById('audit-comment-text-' + stepId).value.trim();
    if (!text) return;
    try {
        const resp = await apiFetch('/steps/' + stepId + '/comments', {
            method: 'POST',
            body: JSON.stringify({ step_id: stepId, comment: text, is_flagged: true })
        });
        if (resp.ok) {
            jlrAlert('Step marked as NOT OK', 'warning');
            cancelAuditNo(stepId);
            await loadVideoSteps(currentVideoId);
        }
    } catch (e) {
        jlrAlert('Error submitting comment', 'error');
    }
}

/* ═══════════════════════════════════════════════
   MODAL HELPERS
   ═══════════════════════════════════════════════ */
function showWESTemplate() { document.getElementById('wesTemplate').style.display = 'block'; }
function hideWESTemplate() { document.getElementById('wesTemplate').style.display = 'none'; }
function showLoading() { showPageLoading(); }
function hideLoading() { hidePageLoading(); }
function resetDropdown(id, placeholder) {
    const s = document.getElementById(id); if (s) { s.innerHTML = `<option value="">${placeholder}</option>`; s.disabled = true; }
}
function setText(id, val) { const e = document.getElementById(id); if (e) e.textContent = val || '—'; }
function escHtml(s) { return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }
function capitalize(s) { return s ? s.charAt(0).toUpperCase() + s.slice(1) : ''; }
function toDict(v) { return (v && typeof v === 'object' && !Array.isArray(v)) ? v : { en: String(v || '—') }; }
function pickLang(dict, lang, fallback) { return dict[lang] || dict[fallback] || dict['en'] || '—'; }

function initModalClose() {
    window.onclick = e => { if (e.target.id === 'profileModal') e.target.style.display = 'none'; };
}

async function loadCommentsForSteps() {
    for (const step of wesSteps) {
        try {
            const resp = await apiFetch(`/steps/${step.id}/comments`);
            if (resp.ok) step.comments = await resp.json();
        } catch (e) {
            console.error('loadCommentsForSteps error:', e);
            step.comments = [];
        }
    }
}

function handleLogout() {
    if (typeof logout === 'function') logout();
    else {
        localStorage.removeItem('token');
        localStorage.removeItem('user');
        window.location.href = '/login';
    }
}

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
            showPageLoading('🔍 Fetching WES by number...');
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
            hidePageLoading();
        }
    });

    input.addEventListener('keypress', function (e) {
        if (e.key === 'Enter') btn.click();
    });
}

/* ═══════════════════════════════════════════════
   APQP / PFMEA INTEGRATION
   ═══════════════════════════════════════════════ */
window.openAPQPFailuresForStep = async function(stepNum) {
    const modal = document.getElementById('apqpModal');
    const body = document.getElementById('apqpModalBody');
    if (modal) modal.style.display = 'block';
    body.innerHTML = 'Loading failures...';

    try {
        let failures = [];
        if (currentWESData && currentWESData.fmea) {
            failures = currentWESData.fmea.filter(f => String(f.elem_no) === String(stepNum));
        }

        if (!failures.length) {
            body.innerHTML = 'No failure modes found for this step.';
            return;
        }

        let html = '<table class="apqp-table"><thead><tr><th>ID</th><th>Failure Mode</th><th>Effect</th><th>Action</th></tr></thead><tbody>';
        failures.forEach(f => {
            html += `<tr>
                <td>${f.fmea_id || '-'}</td>
                <td>${f.failure_mode}</td>
                <td>${(f.effects || []).join('; ')}</td>
                <td><button onclick="openAPQPControls('${f.fmea_id || f._id}', true, '${stepNum}')">Controls</button></td>
            </tr>`;
        });
        body.innerHTML = html + '</tbody></table>';
    } catch (e) { body.innerHTML = 'Error loading APQP data.'; }
}

window.openAPQPControls = async function(failureId, isGSPAS, stepNum) {
    const body = document.getElementById('apqpModalBody');
    body.innerHTML = 'Loading controls...';
    try {
        let controls = [];
        if (currentWESData && currentWESData.fmea) {
            const f = currentWESData.fmea.find(f => (f.fmea_id || f._id) === failureId);
            if (f) controls = f.controls || [];
        }
        let html = `<button onclick="openAPQPFailuresForStep('${stepNum}')">⬅ Back</button><table class="apqp-table"><thead><tr><th>Prevention</th><th>Detection</th><th>Freq</th></tr></thead><tbody>`;
        controls.forEach(c => {
            html += `<tr><td>${c.prevention}</td><td>${c.detection}</td><td>${c.freq}</td></tr>`;
        });
        body.innerHTML = html + '</tbody></table>';
    } catch (e) { body.innerHTML = 'Error loading control plan.'; }
}

function jlrAlert(title, type = 'info', msg = '') {
    const overlay = document.getElementById('jlrAlertOverlay');
    const titleEl = document.getElementById('jlrAlertTitle');
    const msgEl = document.getElementById('jlrAlertMsg');
    const iconEl = document.getElementById('jlrAlertIcon');
    const btnBox = document.getElementById('jlrAlertBtns');

    if (!overlay) { alert(title + ': ' + msg); return; }

    titleEl.textContent = title;
    msgEl.textContent = msg;
    btnBox.innerHTML = '';

    const closeBtn = document.createElement('button');
    closeBtn.textContent = 'Dismiss';
    closeBtn.style.cssText = 'padding:10px 24px; background:#f1f5f9; color:#475569; border:none; border-radius:10px; font-weight:700; cursor:pointer; font-size:13px;';
    closeBtn.onclick = () => overlay.style.display = 'none';
    btnBox.appendChild(closeBtn);

    const colors = {
        success: { bg: '#dcfce7', text: '#166534', icon: 'fa-check' },
        error: { bg: '#fee2e2', text: '#991b1b', icon: 'fa-xmark' },
        warning: { bg: '#fffbeb', text: '#92400e', icon: 'fa-exclamation' },
        info: { bg: '#e0e7ff', text: '#4338ca', icon: 'fa-info' }
    };
    const c = colors[type] || colors.info;
    iconEl.style.background = c.bg;
    iconEl.style.color = c.text;
    iconEl.innerHTML = `<i class="fa-solid ${c.icon}"></i>`;

    overlay.style.display = 'flex';
}

function showPageLoading(text = 'Loading...') {
    const overlay = document.getElementById('pageLoadingOverlay');
    const txt = document.getElementById('overlayText');
    if (overlay) {
        if (txt) txt.textContent = text;
        overlay.classList.add('visible');
    }
}

function hidePageLoading() {
    const overlay = document.getElementById('pageLoadingOverlay');
    if (overlay) overlay.classList.remove('visible');
}

function loadProtectionTable(data) {
    const t = document.getElementById('protectionTable');
    if (!t) return;
    t.innerHTML = data.map(i => `<div class="prot-cell">${i.no}</div><div class="prot-cell ${i.required ? 'yellow-bg' : ''}">${i.desc}</div>`).join('');
}
function loadWorkingPosition(data) {
    setText('workingCode', data.code);
}
function setupVideoSection() { /* Implement player setup if needed */ }
function playStepVideo(id, path, idx) {
    const modal = document.getElementById('videoModal');
    const v = document.getElementById('modalVideo');
    const title = document.getElementById('modalStepTitle');
    if (modal && v) {
        v.src = API_BASE + '/' + path.replace(/^\//, '');
        if (title) title.textContent = 'Step ' + (idx + 1);
        modal.style.display = 'block';
        v.play();
    }
}

function closeVideoModal() {
    const m = document.getElementById('videoModal');
    const v = document.getElementById('modalVideo');
    if (m) m.style.display = 'none';
    if (v) { v.pause(); v.src = ''; }
}

function viewTranscript() {
    const modal = document.getElementById('transcriptModal');
    const content = document.getElementById('transcriptContent');
    if (!modal || !content) return;
    
    // We expect currentLanguage and currentWESData to be set
    const text = (currentWESData && currentWESData.transcript) || 'No transcript available.';
    content.innerHTML = `<p>${escHtml(text)}</p>`;
    modal.style.display = 'block';
}

function closeTranscriptModal() {
    const m = document.getElementById('transcriptModal');
    if (m) m.style.display = 'none';
}

function downloadTranscript() {
    const text = (currentWESData && currentWESData.transcript) || 'No transcript available.';
    const blob = new Blob([text], { type: 'text/plain' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `WES_${currentWESData?.wes_number || 'transcript'}.txt`;
    a.click();
}

function generatePrintPDF() { window.print(); }
