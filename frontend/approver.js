/* ---------------------------------------------------------------
   approver.js — WES Approver Dashboard
   Connects to real backend via Station ? QPS ? WES cascade
   Provides Audit/Approval Review flows and APQP connectivity
--------------------------------------------------------------- */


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

// BUG 4 FIX: Track listener references to prevent ghost listener accumulation
let _progressListener = null;

/* -- Boot ----------------------------------------- */
document.addEventListener('DOMContentLoaded', function () {
    if (typeof requireAuth === 'function' && !requireAuth('approver')) return;

    loadUserInfo();
    loadLines(); // Load lines first
    initCollapsibles();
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

// Approvers are always in Review mode. No switching needed.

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
async function loadLines() {
    const sel = document.getElementById('lineSelect');
    if (!sel) return;

    try {
        const resp = await apiFetch('/erp/lines');
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const lines = await resp.json();

        sel.innerHTML = '<option value="">Select Line...</option>';
        (Array.isArray(lines) ? lines : []).forEach(function (l) {
            const opt = document.createElement('option');
            opt.value = l.line_code || l.line_id;
            opt.textContent = (l.line_code || '') + ' — ' + (l.line_name || '');
            sel.appendChild(opt);
        });
        sel.disabled = false;
        if (lines.length === 1) {
            sel.value = lines[0].line_code || lines[0].line_id;
            onLineChange({ target: sel });
        }
    } catch (e) {
        sel.innerHTML = '<option value="">? Error lines</option>';
        console.error('loadLines error:', e);
    }
}

async function onLineChange(e) {
    const lineCode = e.target.value;
    resetDropdown('stationSelect', 'Select Station...');
    resetDropdown('qpsSelect', 'Select station first...');
    resetDropdown('wesSelect', 'Select operator first...');
    hideWESTemplate();

    if (!lineCode) return;

    loadStations(lineCode);
}

async function loadStations(lineCode) {
    const sel = document.getElementById('stationSelect');
    if (!sel) return;

    sel.disabled = true;
    sel.innerHTML = '<option value="">Loading stations...</option>';

    try {
        const url = '/erp/stations' + (lineCode ? '?line_code=' + lineCode : '');
        const resp = await apiFetch(url);
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const stations = await resp.json();

        sel.innerHTML = '<option value="">Select Station...</option>';
        (Array.isArray(stations) ? stations : []).forEach(function (s) {
            const opt = document.createElement('option');
            opt.value = s.id;
            opt.textContent = s.station_number + ' — ' + s.station_name;
            opt.dataset.num = s.station_number;
            opt.dataset.name = s.station_name;
            sel.appendChild(opt);
        });
        sel.disabled = false;
        setText('stationDesc', stations.length + ' stations available');
    } catch (e) {
        sel.innerHTML = '<option value="">? Error stations</option>';
        console.error('loadStations error:', e);
    }
}

async function onStationChange(e) {
    const stationId = e.target.value;
    const opt = e.target.options[e.target.selectedIndex];
    selectedStationId = stationId;

    // Reset downstream
    resetDropdown('qpsSelect', 'Select QPS...');
    resetDropdown('wesSelect', 'Select operator first...');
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

        qpsSel.innerHTML = '<option value="">Select QPS...</option>';
        (Array.isArray(ops) ? ops : []).forEach(function (op) {
            const o = document.createElement('option');
            o.value = op.id;
            o.textContent = op.qps_id + ' — ' + op.name;
            o.dataset.qpsId = op.qps_id;
            o.dataset.name = op.name;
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
            o.value = w.id;
            o.textContent = (w.wes_number || w.id) + (w.description ? ' — ' + w.description.substring(0, 50) : '');
            o.dataset.wesNo = w.wes_number || '';
            o.dataset.desc = w.description || '';
            o.dataset.videoId = w.id;
            o.dataset.gspas = w.gspas_number || '';
            o.dataset.dept = w.department || '';
            o.dataset.area = w.area || '';
            o.dataset.model = w.model || '';
            o.dataset.care = w.care_point || '';
            wesSel.appendChild(o);
        });
        wesSel.disabled = false;
        setText('wesDesc', list.length + ' WES elements available');

    } catch (e) {
        wesSel.innerHTML = '<option value="">? Failed</option>';
        setText('wesDesc', 'Error loading WES');
        console.error('onQPSChange error:', e);
    }
}

async function onWESChange(e) {
    const videoId = e.target.value;
    const opt = e.target.options[e.target.selectedIndex];
    selectedVideoId = videoId;

    hideWESTemplate();
    clearVideoSection();

    if (!videoId) {
        setText('wesDesc', 'Select a WES');
        return;
    }

    // Populate WES sheet header immediately from dataset
    if (opt) {
        const qpsSel = document.getElementById('qpsSelect');
        const qpsOpt = qpsSel ? qpsSel.options[qpsSel.selectedIndex] : null;
        const stSel = document.getElementById('stationSelect');
        const stOpt = stSel ? stSel.options[stSel.selectedIndex] : null;

        setText('wesNo', opt.dataset.wesNo || '—');
        setText('qpsNo', qpsOpt ? (qpsOpt.dataset.qpsId || '—') : '—');
        setText('elementDesc', opt.dataset.desc || '—');
        setText('wesDate', new Date().toLocaleDateString('en-GB'));
        setText('department', opt.dataset.dept || 'Assembly');
        setText('area', opt.dataset.area || (stOpt ? stOpt.dataset.name : '—'));
        setText('model', opt.dataset.model || '—');
        setText('spec', 'All');
        setText('carePoint', opt.dataset.care || '—');
        setText('gspasNo', opt.dataset.gspas || '—');
        setText('wesDesc', 'Loaded: ' + (opt.dataset.wesNo || videoId));
    }

    showLoading();

    try {
        await loadVideoSteps(videoId);
    } finally {
        hideLoading();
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

        detectedLanguage = videoData.detected_language || 'en';
        currentLanguage = detectedLanguage;
        currentVideoId = videoId;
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

        // Load comments for each step
        await loadCommentsForSteps();

        // Render step rows
        renderWESTableToContainer('wesRows');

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
    renderWESTableToContainer('wesRows');
}

function renderWESTableToContainer(containerId) {
    const container = document.getElementById(containerId);
    if (!container) return;

    container.innerHTML = '';

    if (!wesSteps.length) {
        const emp = document.getElementById('emptyState');
        if (emp) emp.style.display = '';
        return;
    }

    // Hide empty states
    const el = document.getElementById('emptyState');
    if (el) el.style.display = 'none';

    const user = JSON.parse(localStorage.getItem('user'));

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
                <div class="what-section" style="display:flex;justify-content:space-between;align-items:flex-start;">
                    <div style="flex:1;padding-right:16px;">
                        <strong>WHAT</strong>
                        <p>${escHtml(step.what)}</p>
                    </div>
                    <button onclick="openAPQPFailuresForStep('${step.stepnumber}')" class="cp-btn" title="View Design/Process Risk (APQP/FMEA)">
                        <span style="font-size:16px;">???</span>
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

                <!-- APPROVER COMMENTS PORTION -->
                ${step.comments && step.comments.filter(c => c.approver_id === user.id).length > 0 ? `
                <div class="my-comments" style="margin-top: 14px; padding: 16px; background: linear-gradient(135deg, #f8fafc 0%, #f1f5f9 100%); border-radius: 10px;">
                    <h5 style="font-size: 13px; font-weight: 700; color: #475569; margin-bottom: 10px;">Your Previous Comments:</h5>
                    ${step.comments.filter(c => c.approver_id === user.id).map(c => `
                        <div class="comment-item-mine" style="background: white; padding: 12px; border-radius: 8px; margin-bottom: 10px; border-left: 4px solid #6366f1; box-shadow: 0 2px 8px rgba(0,0,0,0.04);">
                            <div style="font-size: 12px; color: #64748b; margin-bottom: 4px;">${new Date(c.created_at).toLocaleString()}</div>
                            <div style="font-size: 13px; color: #1e293b;">${escHtml(c.comment)}</div>
                            ${c.is_flagged ? '<span class="flag-badge" style="background:#fee2e2; color:#ef4444; padding:2px 6px; border-radius:4px; font-size:10px; font-weight:bold; margin-top:4px; display:inline-block;">?? FLAGGED</span>' : ''}
                        </div>
                    `).join('')}
                </div>
                ` : ''}
                <div class="comment-form" style="margin-top: 16px; padding: 20px; background: linear-gradient(135deg, #eff6ff 0%, #dbeafe 100%); border-radius: 12px; border: 2px solid #6366f1; box-shadow: 0 4px 16px rgba(99, 102, 241, 0.15);">
                    <textarea placeholder="Add your review comments here..." id="comment-${stepId}" style="width: 100%; padding: 14px; border: 2px solid #93c5fd; border-radius: 10px; font-size: 14px; font-family: inherit; resize: vertical; min-height: 80px; margin-bottom: 14px;"></textarea>
                    <div class="comment-form-actions" style="display: flex; justify-content: space-between; align-items: center;">
                        <label class="flag-checkbox" style="display: flex; align-items: center; gap: 8px; font-size: 14px; font-weight: 600; color: #334155;">
                            <input type="checkbox" id="flag-${stepId}" style="width: 18px; height: 18px; cursor: pointer; accent-color: #6366f1;">
                            <span>?? Flag this step for issues</span>
                        </label>
                        <button class="btn-submit-comment" onclick="submitComment('${stepId}')" style="padding: 12px 24px; background: linear-gradient(135deg, #6366f1, #4f46e5); color: white; border: none; border-radius: 10px; font-weight: 600; cursor: pointer; box-shadow: 0 4px 16px rgba(99, 102, 241, 0.35);">Submit Comment</button>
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

    videoEl.addEventListener('timeupdate', async function handler() {
        if (videoEl.duration && (videoEl.currentTime / videoEl.duration) >= 0.8) {
            if (!videoEl.dataset.marked80) {
                videoEl.dataset.marked80 = '1';
                await markStepCompleteById(stepId);
            }
            videoEl.removeEventListener('timeupdate', handler);
        }
    });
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

    // FIX: Only target the dropdowns that actually exist in this view
    const dropdowns = ['languageSelectCreator', 'languageSelectTraining', 'languageSelectViewing'];
    dropdowns.forEach(function (id) {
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
    renderWESTableToContainer('wesRows');

    // Update inline player description if it exists
    if (wesSteps[currentStepIndex]) {
        setText('stepDescription', wesSteps[currentStepIndex].what);
    }
}

function initLanguageTranslation() {
    const dropdowns = ['languageSelectCreator', 'languageSelectTraining', 'languageSelectViewing'];
    dropdowns.forEach(function (id) {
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
    jlrConfirm('Are you sure you want to logout?', 'Logout').then(function (ok) {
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
    showPageLoading('Loading WES data…');
}

function hideLoading() {
    const el = document.getElementById('loadingIndicator');
    if (el) el.classList.add('hidden');
    hidePageLoading();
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
   MODAL ALERT SYSTEM (replaces browser alerts)
----------------------------------------------- */
function jlrAlert(msg, type = 'info', title = null) {
    return new Promise(function (resolve) {
        const configs = {
            success: { icon: '?', bg: '#f0fdf4', border: '#22c55e', color: '#166534', defaultTitle: 'Success' },
            error: { icon: '?', bg: '#fff1f2', border: '#ef4444', color: '#9f1239', defaultTitle: 'Error' },
            warning: { icon: '??', bg: '#fffbeb', border: '#f59e0b', color: '#92400e', defaultTitle: 'Warning' },
            info: { icon: '??', bg: '#eff6ff', border: '#3b82f6', color: '#1e40af', defaultTitle: 'Info' },
        };
        const cfg = configs[type] || configs.info;
        const overlay = document.getElementById('jlrAlertOverlay');
        const iconEl = document.getElementById('jlrAlertIcon');
        const titleEl = document.getElementById('jlrAlertTitle');
        const msgEl = document.getElementById('jlrAlertMsg');
        const btnsEl = document.getElementById('jlrAlertBtns');
        const box = document.getElementById('jlrAlertBox');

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
        okBtn.onmouseout = () => okBtn.style.background = '#6366f1';
        okBtn.onclick = function () { overlay.style.display = 'none'; resolve(true); };
        btnsEl.appendChild(okBtn);

        overlay.style.display = 'flex';
        overlay.style.alignItems = 'center';
        overlay.style.justifyContent = 'center';
        okBtn.focus();
    });
}

function jlrConfirm(msg, title = 'Confirm Action') {
    return new Promise(function (resolve) {
        const overlay = document.getElementById('jlrAlertOverlay');
        const iconEl = document.getElementById('jlrAlertIcon');
        const titleEl = document.getElementById('jlrAlertTitle');
        const msgEl = document.getElementById('jlrAlertMsg');
        const btnsEl = document.getElementById('jlrAlertBtns');
        const box = document.getElementById('jlrAlertBox');

        iconEl.textContent = '?';
        iconEl.style.background = '#f0f9ff';
        titleEl.textContent = title;
        msgEl.textContent = msg;
        box.style.borderTop = '4px solid #6366f1';

        btnsEl.innerHTML = '';
        const cancelBtn = document.createElement('button');
        cancelBtn.textContent = 'Cancel';
        cancelBtn.style.cssText = 'padding:10px 24px;background:#f1f5f9;color:#475569;border:1.5px solid #e2e8f0;border-radius:8px;font-family:Inter,sans-serif;font-size:14px;font-weight:600;cursor:pointer;transition:all 0.2s;';
        cancelBtn.onclick = function () { overlay.style.display = 'none'; resolve(false); };

        const confirmBtn = document.createElement('button');
        confirmBtn.textContent = 'Confirm';
        confirmBtn.style.cssText = 'padding:10px 24px;background:#6366f1;color:white;border:none;border-radius:8px;font-family:Inter,sans-serif;font-size:14px;font-weight:600;cursor:pointer;transition:all 0.2s;';
        confirmBtn.onmouseover = () => confirmBtn.style.background = '#4f46e5';
        confirmBtn.onmouseout = () => confirmBtn.style.background = '#6366f1';
        confirmBtn.onclick = function () { overlay.style.display = 'none'; resolve(true); };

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
   PRINT PDF GENERATION (Repeating Headers)
   ----------------------------------------------- */
function generatePrintPDF() {
    const printArea = document.getElementById('wesPrintArea');
    if (!printArea) return;
    printArea.innerHTML = '';

    const sourceWes = document.querySelector('#wesTemplate .wes-container');
    if (!sourceWes) {
        jlrAlert("Please load a WES first.");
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



async function loadCommentsForSteps() {
    const user = JSON.parse(localStorage.getItem('user'));
    for (let step of wesSteps) {
        try {
            const response = await fetch(`${API_BASE}/steps/${step.id}/comments`, {
                headers: { 'Authorization': getAuthHeader() }
            });

            if (response.ok) {
                step.comments = await response.json();
            } else {
                step.comments = [];
            }
        } catch (error) {
            console.error('Error loading comments:', error);
            step.comments = [];
        }
    }
}

async function submitComment(stepId) {
    const commentText = document.getElementById(`comment-${stepId}`).value.trim();
    const isFlagged = document.getElementById(`flag-${stepId}`).checked;

    if (!commentText) {
        jlrAlert('Please enter a comment before submitting.', 'warning', 'Comment Required');
        return;
    }

    const submitBtn = document.querySelector(`button[onclick="submitComment('${stepId}')"]`);
    if (submitBtn) submitBtn.classList.add('btn-loading');

    try {
        const response = await fetch(`${API_BASE}/steps/${stepId}/comments`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'Authorization': getAuthHeader()
            },
            body: JSON.stringify({
                step_id: stepId,
                comment: commentText,
                is_flagged: isFlagged
            })
        });

        if (response.ok) {
            jlrAlert('Comment submitted successfully!', 'success');
            document.getElementById(`comment-${stepId}`).value = '';
            document.getElementById(`flag-${stepId}`).checked = false;
            loadVideoSteps(currentVideoId);
        } else {
            jlrAlert('Failed to submit comment. Please try again.', 'error');
        }
    } catch (error) {
        console.error('Error submitting comment:', error);
        jlrAlert('Error submitting comment. Please check your connection.', 'error');
    } finally {
        if (submitBtn) submitBtn.classList.remove('btn-loading');
    }
}

/* ---------------------------------------------------------------
   PENDING APPROVALS & HISTORY
--------------------------------------------------------------- */
let pendingData = { new: [], corrected: [], allotments: [] };
let currentPendingType = 'new';

function togglePendingPanel() {
    const panel = document.getElementById('pendingApprovalsPanel');
    if (panel.style.display === 'none') {
        panel.style.display = 'flex';
        loadPendingApprovals();
    } else {
        panel.style.display = 'none';
    }
}

async function loadPendingApprovals() {
    try {
        const listContainer = document.getElementById('pendingList');
        listContainer.innerHTML = '<div style="padding:20px; text-align:center; color:#6b7280; font-size:13px; font-weight:600;">? Loading pending queue...</div>';

        const [vResp, aResp] = await Promise.all([
            apiFetch('/videos/pending'),
            apiFetch('/erp/approval-queue?entity_type=gspas_routing&status=pending')
        ]);

        if (vResp.ok) {
            const vData = await vResp.json();
            pendingData.new = vData.new || [];
            pendingData.corrected = vData.corrected || [];
        }
        if (aResp.ok) {
            pendingData.allotments = await aResp.json();
        }
        renderPendingList();
    } catch (err) {
        console.error('Error loading pending:', err);
        listContainer.innerHTML = '<div style="padding:20px; text-align:center; color:#ef4444; font-size:13px; font-weight:600;">? Error loading queue.</div>';
    }
}

function showPendingType(type) {
    currentPendingType = type;
    const tabs = ['New', 'Corrected', 'Allotments'];
    tabs.forEach(t => {
        const el = document.getElementById('tab' + t);
        if (!el) return;
        el.style.borderBottom = (t.toLowerCase() === type) ? '3px solid #6366f1' : 'none';
        el.style.color = (t.toLowerCase() === type) ? '#111827' : '#6b7280';
    });
    renderPendingList();
}

function renderPendingList() {
    const listContainer = document.getElementById('pendingList');
    const items = pendingData[currentPendingType] || [];

    if (items.length === 0) {
        listContainer.innerHTML = `<div style="padding:40px; text-align:center; color:#9ca3af; font-size:13px; font-weight:500;">No ${currentPendingType} items pending approval.</div>`;
        return;
    }

    if (currentPendingType === 'allotments') {
        listContainer.innerHTML = items.map(item => `
            <div class="correction-item">
                <div class="correction-info">
                    <div class="correction-wes">
                        <span style="background:#fef3c7; color:#92400e; padding:2px 8px; border-radius:4px; font-size:10px;">ALLOTMENT</span>
                        ${item.label || 'Assignment'}
                    </div>
                    <div class="correction-desc">${item.notes || 'No notes provided'}</div>
                    <div class="correction-date">Submitted By: ${item.submitted_by} • ${new Date(item.submitted_at).toLocaleString()}</div>
                </div>
                <div style="display:flex; align-items:center; gap:10px;">
                    <button class="btn-view-correction" style="background:#10b981;" onclick="approveAllotment('${item._id}', '${item.label}')">Quick Approve</button>
                </div>
            </div>
        `).join('');
        return;
    }

    listContainer.innerHTML = items.map(item => `
        <div class="correction-item">
            <div class="correction-info">
                 <div class="correction-wes">
                    <span style="background:#e0e7ff; color:#4338ca; padding:2px 8px; border-radius:4px; font-size:10px;">${item.station_number}</span>
                    ${item.wes_number}
                </div>
                <div class="correction-desc">${item.description}</div>
                <div class="correction-date">Uploaded: ${new Date(item.uploaded_at).toLocaleString()}</div>
            </div>
            <div style="display:flex; align-items:center; gap:10px;">
                <button class="btn-history" onclick="viewHistory('${item.id}', '${item.wes_number}')">?? History</button>
                <button class="btn-view-correction" onclick="viewPending('${item.id}', '${item.wes_number}')">Review & Approve</button>
            </div>
        </div>
    `).join('');
}

async function approveAllotment(queueItemId, label) {
    const confirmed = await jlrConfirm(`Approve assignment: ${label}?`, 'Approve Allotment');
    if (!confirmed) return;
    try {
        const resp = await apiFetch(`/erp/approval-queue/${queueItemId}/approve`, {
            method: 'POST',
            body: JSON.stringify({ comments: 'Approved via Approver Dashboard' })
        });
        if (resp.ok) {
            jlrAlert('Allotment approved successfully!', 'success');
            loadPendingApprovals();
        } else {
            jlrAlert('Failed to approve allotment.', 'error');
        }
    } catch (err) {
        console.error('Allotment approval error:', err);
    }
}

async function viewPending(id, wesNumber) {
    // Scroll to top and hide panel 
    document.getElementById('pendingApprovalsPanel').style.display = 'none';
    window.scrollTo({ top: 0, behavior: 'smooth' });

    // Load the WES
    await loadVideoSteps(id);

    // Show the approve button
    const approveBtn = document.getElementById('approveBtn');
    if (approveBtn) {
        approveBtn.style.display = 'flex';
        approveBtn.dataset.videoId = id;
    }
}

async function approveCurrentVideo() {
    const btn = document.getElementById('approveBtn');
    const videoId = btn.dataset.videoId;
    if (!videoId) return;

    const confirmed = await jlrConfirm('Are you sure you want to approve this WES?', 'Approve WES');
    if (!confirmed) return;

    btn.classList.add('btn-loading');
    try {
        const resp = await apiFetch(`/videos/${videoId}/approve`, { method: 'POST' });
        if (resp.ok) {
            await jlrAlert('WES Approved successfully! The page will refresh.', 'success', 'WES Approved');
            btn.style.display = 'none';
            location.reload();
        } else {
            jlrAlert('Failed to approve WES. Please try again.', 'error');
        }
    } catch (err) {
        console.error('Approval error:', err);
    } finally {
        btn.classList.remove('btn-loading');
    }
}

async function viewHistory(videoId, wesNumber) {
    const modal = document.getElementById('historyModal');
    const timeline = document.getElementById('historyTimeline');
    const title = document.getElementById('historyWesNumber');

    title.textContent = wesNumber;
    timeline.innerHTML = '<div style="text-align:center; padding:20px;">Loading history...</div>';
    modal.style.display = 'block';

    try {
        const resp = await apiFetch(`/videos/${videoId}/history`);
        if (resp.ok) {
            const history = await resp.json();
            if (history.length === 0) {
                timeline.innerHTML = '<div style="text-align:center; padding:20px; color:#64748b;">No history recorded yet.</div>';
                return;
            }

            timeline.innerHTML = history.map(h => {
                const isEdit = h.type === 'edit';
                const borderColor = isEdit ? '#3b82f6' : '#f59e0b';
                const bgColor = isEdit ? '#eff6ff' : '#fffbeb';
                const icon = isEdit ? '??' : '??';

                let detailsHtml = '';
                if (isEdit && h.details) {
                    detailsHtml = '<div style="margin-top:8px; font-size:11px; color:#475569; display:flex; flex-direction:column; gap:4px;">';
                    for (const field in h.details) {
                        const change = h.details[field];
                        detailsHtml += `<div><strong>${field.toUpperCase()}:</strong> <span style="text-decoration:line-through; color:#94a3b8;">${change.old}</span> ? <span style="color:#059669;">${change.new}</span></div>`;
                    }
                    detailsHtml += '</div>';
                } else {
                    detailsHtml = `<div style="margin-top:4px; font-size:13px; color:#334155;">${h.details}</div>`;
                    if (!isEdit && h.addressed) {
                        detailsHtml += '<div style="margin-top:6px;"><span style="background:#dcfce7; color:#166534; padding:2px 8px; border-radius:10px; font-size:10px; font-weight:700;">? ADDRESSED</span></div>';
                    }
                }

                return `
                    <div style="background:${bgColor}; border-left: 4px solid ${borderColor}; padding:16px; border-radius:0 8px 8px 0; box-shadow:0 1px 2px rgba(0,0,0,0.05);">
                        <div style="display:flex; justify-content:space-between; align-items:flex-start;">
                            <div style="font-weight:700; font-size:13px; color:#1e293b; display:flex; align-items:center; gap:6px;">
                                <span>${icon}</span> ${h.user} <span style="font-weight:400; color:#64748b; font-size:11px;">[Step ${h.step_id.substring(h.step_id.length - 4)}]</span>
                            </div>
                            <div style="font-size:11px; color:#94a3b8;">${new Date(h.timestamp).toLocaleString()}</div>
                        </div>
                        ${detailsHtml}
                    </div>
                `;
            }).join('');
        } else {
            timeline.innerHTML = '<div style="text-align:center; padding:20px; color:#ef4444;">Failed to load history.</div>';
        }
    } catch (err) {
        console.error('History error:', err);
    }
}

function closeHistoryModal() {
    document.getElementById('historyModal').style.display = 'none';
}

/* -----------------------------------------------
   LATEST HELPERS & APQP INTEGRATION
----------------------------------------------- */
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
    closeBtn.className = 'nav-btn active';
    closeBtn.onclick = () => overlay.style.display = 'none';
    btnBox.appendChild(closeBtn);

    const colors = {
        success: { bg: '#dcfce7', text: '#166534', icon: '?' },
        error: { bg: '#fee2e2', text: '#991b1b', icon: '?' },
        warning: { bg: '#fffbeb', text: '#92400e', icon: '??' },
        info: { bg: '#e0e7ff', text: '#4338ca', icon: '??' }
    };
    const c = colors[type] || colors.info;
    iconEl.style.background = c.bg;
    iconEl.style.color = c.text;
    iconEl.innerHTML = c.icon;

    overlay.style.display = 'flex';
}

window.openAPQPFailuresForStep = async function (stepNum) {
    const modal = document.getElementById('apqpModal');
    const body = document.getElementById('apqpModalBody');
    if (modal) modal.style.display = 'block';
    body.innerHTML = '<div style="padding:40px; text-align:center; color:#6b7280; font-weight:600;">?? Loading failures for Step ' + stepNum + '...</div>';

    try {
        let failures = [];
        if (currentWESData && currentWESData.fmea) {
            failures = currentWESData.fmea.filter(f => String(f.elem_no) === String(stepNum));
        }

        if (!failures.length) {
            body.innerHTML = '<div style="padding:40px; text-align:center; color:#9ca3af; font-size:14px;">No failure modes documented in gspas for this step.</div>';
            return;
        }

        let html = '<table class="apqp-table"><thead><tr><th>ID</th><th>Failure Mode</th><th>Effect on Station</th><th>S</th><th>Action</th></tr></thead><tbody>';
        failures.forEach(f => {
            html += `<tr>
                <td><strong>${f.fmea_id || '-'}</strong></td>
                <td>${f.failure_mode}</td>
                <td>${(f.effects || []).join('; ')}</td>
                <td><span class="severity-badge">${f.sev || 8}</span></td>
                <td><button class="nav-btn active" style="font-size:10px; padding:4px 10px;" onclick="openAPQPControls('${f.fmea_id || f._id}', '${stepNum}')">Controls</button></td>
            </tr>`;
        });
        body.innerHTML = html + '</tbody></table>';
    } catch (e) { body.innerHTML = 'Error loading APQP data from session.'; }
}

window.openAPQPControls = async function (failureId, stepNum) {
    const body = document.getElementById('apqpModalBody');
    body.innerHTML = '<div style="padding:40px; text-align:center; color:#6b7280; font-weight:600;">?? Loading control plan...</div>';

    try {
        let controls = [];
        if (currentWESData && currentWESData.fmea) {
            const f = currentWESData.fmea.find(f => (f.fmea_id || f._id) === failureId);
            if (f) controls = f.controls || [];
        }

        let html = `<div style="margin-bottom:15px;"><button class="nav-btn" onclick="openAPQPFailuresForStep('${stepNum}')">? Back to Failures</button></div>`;
        html += `<table class="apqp-table"><thead><tr><th>Current Prevention Controls</th><th>Current Detection Controls</th><th>Freq</th><th>P</th><th>D</th><th>RPN</th></tr></thead><tbody>`;

        if (!controls.length) {
            html += '<tr><td colspan="6" style="text-align:center; padding:20px; color:#9ca3af;">No control plans assigned for this failure mode.</td></tr>';
        } else {
            controls.forEach(c => {
                html += `<tr>
                    <td>${c.prevention || '-'}</td>
                    <td>${c.detection || '-'}</td>
                    <td>${c.freq || '100%'}</td>
                    <td>${c.occ || 2}</td>
                    <td>${c.det || 3}</td>
                    <td style="font-weight:700;">${(c.occ || 2) * (c.det || 3) * 8}</td>
                </tr>`;
            });
        }
        body.innerHTML = html + '</tbody></table>';
    } catch (e) { body.innerHTML = 'Error loading control plan.'; }
}



// ==========================================
// PROACTIVE CHANGE UI (DIFFERENTIAL VIEW)
// ==========================================
// [CODE INJECTED CORRECTLY]
async function loadDifferentialApprovals() {
    try {
        const res = await fetch('/erp/approval-queue/differential', {
            headers: { 'Authorization': `Bearer ${localStorage.getItem('token')}` }
        });
        if(res.ok) {
            const items = await res.json();
            renderDifferentialQueue(items);
        }
    } catch(err) {
        console.error("Diff queue error", err);
    }
}

function renderDifferentialQueue(items) {
    let container = document.getElementById('diffQueueContainer');
    if(!container) {
        container = document.createElement('div');
        container.id = 'diffQueueContainer';
        container.style.cssText = `margin: 20px; padding: 20px; background: white; border-radius: 8px; box-shadow: 0 1px 3px rgba(0,0,0,0.1);`;
        
        const mainPanel = document.querySelector('.main-panel') || document.body;
        mainPanel.insertBefore(container, mainPanel.firstChild);
    }
    
    if(items.length === 0) {
        container.innerHTML = `<h3 style="color:#64748b; font-weight: 500; font-size:16px;">GSPAS Change Approvals (0)</h3>`;
        return;
    }
    
    let html = `<h3 style="font-weight: 600; margin-bottom: 15px; color: var(--text-main); font-size:16px;">?? Engineering Changes (GSPAS) needing Approval (${items.length})</h3><div style="display:flex; flex-direction:column; gap:15px;">`;
    
    items.forEach(item => {
        const diff = item.change_summary || {};
        const added = diff.added || [];
        const removed = diff.removed || [];
        const modified = diff.modified || [];
        
        let diffHtml = '';
        added.forEach(a => diffHtml += `<div style="background: #dcfce7; color: #166534; padding:5px; margin:2px; border-radius:3px;">+ [${a.elem_no}] ${a.text}</div>`);
        removed.forEach(r => diffHtml += `<div style="background: #fee2e2; color: #991b1b; padding:5px; margin:2px; border-radius:3px;">- [${r.elem_no}] ${r.text}</div>`);
        modified.forEach(m => diffHtml += `<div style="background: #fef9c3; color: #854d0e; padding:5px; margin:2px; border-radius:3px;">~ [${m.elem_no}]<br>  OLD: ${m.old_text}<br>  NEW: ${m.new_text}</div>`);
        
        html += `
        <div style="border: 1px solid var(--border); border-radius: 6px; padding: 15px;">
            <div style="display:flex; justify-content: space-between; margin-bottom: 10px;">
                <div style="font-weight:600;">WES Update Draft (Source GSPAS ID: ${item.entity_id})</div>
                <div style="font-size:12px; color:var(--text-muted);">Submitted: ${new Date(item.submitted_at).toLocaleString()}</div>
            </div>
            
            <div style="display: grid; grid-template-columns: 1fr; gap: 10px; background: #f8fafc; padding: 10px; border-radius:4px; font-family: monospace; font-size: 13px; margin-bottom: 15px;">
                ${diffHtml || '<i>No element changes detected.</i>'}
            </div>
            
            <div style="display: flex; gap: 10px; justify-content: flex-end;">
                <button onclick="submitDiffDecision('${item._id}', 'rejected', this)" style="background: white; border: 1px solid #ef4444; color: #ef4444; padding: 6px 12px; border-radius: 4px; cursor: pointer;">Reject</button>
                <button onclick="submitDiffDecision('${item._id}', 'approved', this)" style="background: #10b981; border: none; color: white; padding: 6px 12px; border-radius: 4px; cursor: pointer;">Approve & Activate</button>
            </div>
        </div>`;
    });
    
    html += `</div>`;
    container.innerHTML = html;
}

window.submitDiffDecision = async function(queueId, status, btnEl) {
    const origText = btnEl.textContent;
    btnEl.textContent = "Saving...";
    try {
        const res = await fetch(`/erp/approval-queue/${queueId}/decision`, {
            method: 'POST',
            headers: { 
                'Authorization': `Bearer ${localStorage.getItem('token')}`,
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ status: status })
        });
        if(res.ok) {
            alert(`Draft ${status} successfully.`);
            loadDifferentialApprovals();
        } else {
            const err = await res.json();
            alert("Error: " + err.detail);
            btnEl.textContent = origText;
        }
    } catch(err) {
        console.error(err);
        btnEl.textContent = origText;
    }
};

// Hook into init flow
const origInitApprover = window.onload;
window.onload = function() {
    if(origInitApprover) origInitApprover();
    loadDifferentialApprovals();
};
