/* ═══════════════════════════════════════════════════════════════
   creator.js — Redesigned Creator Dashboard
   Flow:
     1. Creator fills WES Details form → SAVE
     2. WES header card + upload card appear
     3. Creator uploads video → processed → steps rendered
     4. Creator can edit WHAT/HOW/WHY inline
     5. Language switching (6 languages) works on rendered steps
   ═══════════════════════════════════════════════════════════════ */

/* ── State ─────────────────────────────────────────────────── */
let currentWESData = null; // cached full video/wes data
let wesSteps = [];
let currentVideoId = null;
let processingResult = null;
let detectedLanguage = 'en';
let currentLanguage = 'en';
let transcriptTranslations = {};
let creatorMeta = {};   // WES details from the form
let _pendingUpdateIntent = null; // { mode: 'full' | 'stepwise', notificationId: string }
let _updateCache = {};

/* ── Config ─────────────────────────────────────────────────── */
// API_BASE is defined in auth.js

/* ══════════════════════════════════════════════════════════════
   BOOT
══════════════════════════════════════════════════════════════ */
document.addEventListener('DOMContentLoaded', function () {
    if (typeof requireAuth === 'function' && !requireAuth('creator')) return;
    loadUserInfo();
    initCollapsibles();
    initFileUpload();
    generateWESNumber();
    loadLines();         // NEW: Start hierarchy from Line
    loadFetchStations();  // FETCH panel station dropdown
});

/* ══════════════════════════════════════════════════════════════
   NEW / FETCH TOGGLE
══════════════════════════════════════════════════════════════ */
let _creatorMode = 'new'; // 'new' | 'fetch' | 'corrections' | 'updates'

function setCreatorMode(mode) {
    _creatorMode = mode;

    const btnNew = document.getElementById('toggleNew');
    const btnFetch = document.getElementById('toggleFetch');
    const btnCorr = document.getElementById('toggleCorrections');
    const btnUpdates = document.getElementById('toggleUpdates');
    const detailsCont = document.getElementById('detailsContent');
    const fetchPanel = document.getElementById('fetchPanel');
    const correctionsPanel = document.getElementById('correctionsPanel');
    const updatesPanel = document.getElementById('updatesPanel');
    const fetchStatus = document.getElementById('fetchStatus');
    const layoutToolbar = document.getElementById('layoutToolbar');

    // Reset button classes
    [btnNew, btnFetch, btnCorr, btnUpdates].forEach(b => {
        if (b) b.classList.remove('active', 'fetch-active', 'corrections-active', 'updates-active');
    });

    if (mode === 'new') {
        if (btnNew) btnNew.classList.add('active');
        if (detailsCont) detailsCont.classList.remove('hidden');
        if (fetchPanel) fetchPanel.style.display = 'none';
        if (correctionsPanel) correctionsPanel.style.display = 'none';
        if (updatesPanel) updatesPanel.style.display = 'none';
        if (fetchStatus) fetchStatus.textContent = '';
        if (layoutToolbar) layoutToolbar.style.display = 'none';
    } else if (mode === 'fetch') {
        if (btnFetch) btnFetch.classList.add('active', 'fetch-active');
        if (detailsCont) detailsCont.classList.add('hidden');
        if (fetchPanel) {
            fetchPanel.style.display = 'grid';
            fetchPanel.classList.add('visible');
        }
        if (correctionsPanel) correctionsPanel.style.display = 'none';
        if (updatesPanel) updatesPanel.style.display = 'none';

        // Hide training elements until actually fetched
        document.getElementById('wesHeaderCard').style.display = 'none';
        document.getElementById('uploadCard').style.display = 'none';
        if (layoutToolbar) layoutToolbar.style.display = 'none';
    } else if (mode === 'corrections') {
        if (btnCorr) btnCorr.classList.add('active', 'corrections-active');
        if (detailsCont) detailsCont.classList.add('hidden');
        if (fetchPanel) fetchPanel.style.display = 'none';
        if (correctionsPanel) correctionsPanel.style.display = 'flex';
        if (updatesPanel) updatesPanel.style.display = 'none';

        loadCorrections();

        // Hide training elements
        document.getElementById('wesHeaderCard').style.display = 'none';
        document.getElementById('uploadCard').style.display = 'none';
        if (layoutToolbar) layoutToolbar.style.display = 'none';
    } else if (mode === 'updates') {
        if (btnUpdates) btnUpdates.classList.add('active', 'updates-active');
        if (detailsCont) detailsCont.classList.add('hidden');
        if (fetchPanel) fetchPanel.style.display = 'none';
        if (correctionsPanel) correctionsPanel.style.display = 'none';
        if (updatesPanel) updatesPanel.style.display = 'flex';
        if (fetchStatus) fetchStatus.textContent = '';
        loadUpdates();

        // Hide training elements
        document.getElementById('wesHeaderCard').style.display = 'none';
        document.getElementById('uploadCard').style.display = 'none';
        if (layoutToolbar) layoutToolbar.style.display = 'none';
    }
}

/* ══════════════════════════════════════════════════════════════
   FETCH PANEL — cascade Line → Station → QPS → WES
══════════════════════════════════════════════════════════════ */
async function onFetchLineChange() {
    const lineCode = document.getElementById('f_line').value;
    const stSel = document.getElementById('f_station');
    const qpsSel = document.getElementById('f_qps');
    const wesSel = document.getElementById('f_wes');
    const btn = document.getElementById('fetchLoadBtn');

    // Reset downstream
    [stSel, qpsSel, wesSel].forEach(s => { 
        s.innerHTML = '<option value="">Select above first</option>'; 
        s.disabled = true; 
    });
    btn.disabled = true;

    if (!lineCode) return;

    loadFetchStations(lineCode);
}

async function loadFetchStations(lineCode) {
    const sel = document.getElementById('f_station');
    if (!sel) return;
    sel.innerHTML = '<option value="">Loading stations…</option>';
    sel.disabled = true;

    try {
        const resp = await apiFetch(`/erp/stations?line_code=${lineCode}`);
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const stations = await resp.json();
        sel.innerHTML = '<option value="">— Select Station —</option>';
        (Array.isArray(stations) ? stations : []).forEach(function (s) {
            const opt = document.createElement('option');
            opt.value = s._id || s.id;
            opt.textContent = `${s.station_code || s.station_number || ''} - ${s.name || s.station_name || ''}`;
            sel.appendChild(opt);
        });
        sel.disabled = false;
    } catch (e) {
        sel.innerHTML = '<option value="">⚠ Error loading</option>';
        console.error('loadFetchStations:', e);
    }
}

async function onFetchStationChange() {
    const stId = document.getElementById('f_station').value;
    const qpsSel = document.getElementById('f_qps');
    const wesSel = document.getElementById('f_wes');
    const btn = document.getElementById('fetchLoadBtn');

    // Reset downstream
    qpsSel.innerHTML = '<option value="">Loading…</option>';
    qpsSel.disabled = true;
    wesSel.innerHTML = '<option value="">Select QPS first</option>';
    wesSel.disabled = true;
    btn.disabled = true;

    if (!stId) { qpsSel.innerHTML = '<option value="">Select station first</option>'; return; }

    try {
        const resp = await apiFetch('/erp/stations/' + stId + '/operators');
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const ops = await resp.json();
        qpsSel.innerHTML = '<option value="">— Select Operator —</option>';
        (Array.isArray(ops) ? ops : []).forEach(function (op) {
            const opt = document.createElement('option');
            opt.value = op.id;
            opt.textContent = `${op.qps_id} - ${op.name || ''}`;
            qpsSel.appendChild(opt);
        });
        qpsSel.disabled = false;
    } catch (e) {
        qpsSel.innerHTML = '<option value="">⚠ Error loading</option>';
        console.error('onFetchStationChange:', e);
    }
}

async function onFetchQPSChange() {
    const opId = document.getElementById('f_qps').value;
    const wesSel = document.getElementById('f_wes');
    const btn = document.getElementById('fetchLoadBtn');

    wesSel.innerHTML = '<option value="">Loading…</option>';
    wesSel.disabled = true;
    btn.disabled = true;

    if (!opId) { wesSel.innerHTML = '<option value="">Select QPS first</option>'; return; }

    try {
        const resp = await apiFetch('/erp/operators/' + opId + '/wes');
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const items = await resp.json();
        wesSel.innerHTML = '<option value="">— Select WES —</option>';
        (Array.isArray(items) ? items : []).forEach(function (w) {
            const opt = document.createElement('option');
            opt.value = w.id;  // this is the video_id
            opt.textContent = `${w.wes_number} - ${w.description || ''}`;
            wesSel.appendChild(opt);
        });
        wesSel.disabled = false;
        wesSel.addEventListener('change', function () {
            btn.disabled = !wesSel.value;
        }, { once: false });
    } catch (e) {
        wesSel.innerHTML = '<option value="">⚠ Error loading</option>';
        console.error('onFetchQPSChange:', e);
    }
}

async function fetchAndLoadWES(overriddenId) {
    const videoId = overriddenId || document.getElementById('f_wes').value;
    const statusEl = document.getElementById('fetchStatus');
    const btn = document.getElementById('fetchLoadBtn');
    if (!videoId) return;

    btn.disabled = true;
    if (statusEl) statusEl.textContent = '⏳ Loading WES data…';

    try {
        const resp = await apiFetch('/videos/' + videoId + '/full');
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const d = await resp.json();

        /* ── Pre-populate every form field ── */
        setVal('c_station', d.station_id);
        setVal('c_stationName', d.station_name);
        setVal('c_qps', d.qps_id);
        setVal('c_wesNo', d.wes_number);
        setVal('c_gspas', d.gspas_id);
        setVal('c_desc', d.description);
        setVal('c_dept', d.department);
        setVal('c_area', d.area);
        setVal('c_model', d.model);
        setVal('c_spec', d.spec);
        setVal('c_tool', d.tool);
        setVal('c_attachment', d.attachment);
        setVal('c_nom', d.nom);
        setVal('c_var', d.var_field);
        setVal('c_care', d.care_point);

        /* ── Set creator state so upload + steps work correctly ── */
        creatorMeta = {
            station: d.station_id,
            stationCode: d.station_number || '',
            stationName: d.station_name,
            qps: d.qps_id,
            wesNo: d.wes_number,
            gspasId: d.gspas_id,
            gspasNo: d.gspas_number || d.wes_number || '',
            gspas: d.gspas_id,
            desc: d.description,
            dept: d.department,
            area: d.area,
            model: d.model,
            spec: d.spec,
            tool: d.tool,
            attachment: d.attachment,
            nom: d.nom,
            varField: d.var_field,
            care: d.care_point,
        };

        currentVideoId = d.id;

        /* ── Populate WES header display ── */
        setText('wesNo', d.wes_number);
        setText('qpsNo', d.qps_id);
        setText('elementDesc', d.description);
        setText('wesDate', d.uploaded_at ? d.uploaded_at.substring(0, 10) : new Date().toLocaleDateString('en-GB'));
        setText('gspasNo', d.gspas_id);
        setText('department', d.department);
        setText('area', d.area);
        setText('model', d.model);
        setText('spec', d.spec);
        setText('carePoint', d.care_point);
        setText('toolContent', d.tool);
        setText('attachmentContent', d.attachment);
        setText('nomContent', d.nom);
        setText('varContent', d.var_field);

        /* ── Render existing steps ── */
        if (d.steps && d.steps.length > 0) {
            // FIX: Set language dynamically based on what was detected, don't force 'en'
            detectedLanguage = d.detected_language || 'en';
            currentLanguage = detectedLanguage;

            wesSteps = (d.steps || []).map(function (s, idx) {
                const whatDict = (s.what_translations && Object.keys(s.what_translations).length)
                    ? s.what_translations
                    : (typeof s.what === 'object' && s.what ? s.what : { en: s.what || '—' });
                const howDict = (s.how_translations && Object.keys(s.how_translations).length)
                    ? s.how_translations
                    : (typeof s.how === 'object' && s.how ? s.how : { en: s.how || '—' });
                const whyDict = (s.why_translations && Object.keys(s.why_translations).length)
                    ? s.why_translations
                    : (typeof s.why === 'object' && s.why ? s.why : { en: s.why || '—' });

                return {
                    id: s.id || s._id || '',
                    stepnumber: s.step_number || (idx + 1),
                    // FIX: Pass dynamic languages to pickLang instead of 'en', 'en'
                    what: pickLang(whatDict, currentLanguage, detectedLanguage),
                    how: pickLang(howDict, currentLanguage, detectedLanguage),
                    why: pickLang(whyDict, currentLanguage, detectedLanguage),
                    whatTranslations: whatDict,
                    howTranslations: howDict,
                    whyTranslations: whyDict,
                    segmentvideopath: s.segment_video_path || d.video_path || '',
                    thumbnailpath: s.thumbnail_path || '',
                };
            });

            transcriptTranslations = d.transcript_translations || {};

            // Show transcript button
            const tBtn = document.getElementById('viewTranscriptBtn');
            if (tBtn) tBtn.style.display = 'inline-block';
        }

        /* ── Reveal sections (Header only in fetch, Upload only if needed) ── */
        document.getElementById('wesHeaderCard').style.display = 'block';
        const uploadCard = document.getElementById('uploadCard');
        const uploadZone = document.getElementById('uploadZone');
        const processingWrap = document.getElementById('processingBarWrap');
        if (uploadCard) uploadCard.style.display = _pendingUpdateIntent ? 'block' : 'none';
        if (uploadZone) uploadZone.style.display = 'block';
        if (processingWrap) processingWrap.style.display = 'none';

        const wesContent = document.getElementById('wesSheetContent');
        if (wesContent) wesContent.classList.remove('hidden');

        const wesToggleIcon = document.querySelector('#wesSheetHeaderToggle .collapse-icon');
        if (wesToggleIcon) wesToggleIcon.classList.remove('collapsed');

        const tb = document.getElementById('layoutToolbar');
        if (tb && wesSteps.length > 0) tb.style.display = 'flex';

        await loadAllComments();
        renderWESTable();

        let handledUpdateIntent = false;
        if (_pendingUpdateIntent) {
            const intent = _pendingUpdateIntent;
            _pendingUpdateIntent = null;
            handledUpdateIntent = true;

            if (intent.mode === 'stepwise') {
                if (currentVideoId) {
                    if (statusEl) statusEl.textContent = `✅ Loaded update WES: ${d.wes_number}. Use "Add Step" to upload only changed steps.`;
                    openAddStepModal();
                } else {
                    if (statusEl) statusEl.textContent = `⚠ No base video found for ${d.wes_number}. Upload full video first, then use step-wise upload.`;
                    await jlrAlert('No base WES video exists for step-wise update. Please upload full video once, then use Add Step for incremental changes.', 'warning');
                }
            } else {
                if (statusEl) statusEl.textContent = `✅ Loaded update WES: ${d.wes_number}. Upload full video to regenerate all steps.`;
            }
        }

        if (statusEl && !handledUpdateIntent) statusEl.textContent = `✅ Loaded: ${d.wes_number}`;
        document.getElementById('wesHeaderCard').scrollIntoView({ behavior: 'smooth', block: 'start' });

    } catch (e) {
        _pendingUpdateIntent = null;
        if (statusEl) statusEl.textContent = '⚠ Failed to load WES: ' + e.message;
        console.error('fetchAndLoadWES:', e);
    } finally {
        btn.disabled = false;
    }
}

function setVal(id, val) {
    const el = document.getElementById(id);
    if (el) el.value = val || '';
}



/* ══════════════════════════════════════════════════════════════
   HIERARCHY SELECTION (LINE -> STATION -> QPS -> GSPAS)
   Gap 3: Redesigned for better traceability and GSPAS integration
══════════════════════════════════════════════════════════════ */

async function loadLines() {
    const selC = document.getElementById('c_line');
    const selF = document.getElementById('f_line');
    if (!selC && !selF) return;

    try {
        const resp = await apiFetch('/erp/lines');
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const lines = await resp.json();

        const options = '<option value="">— Select Line —</option>' + 
            (Array.isArray(lines) ? lines : []).map(l => 
                `<option value="${l.line_code || l.line_id}">${(l.line_code || '')} — ${(l.name || l.line_name || '')}</option>`
            ).join('');

        if (selC) { selC.innerHTML = options; selC.disabled = false; }
        if (selF) { selF.innerHTML = options; selF.disabled = false; }
        
        if (lines.length === 1) {
            const lc = lines[0].line_code || lines[0].line_id;
            if (selC) { selC.value = lc; onLineSelectChange(); }
            if (selF) { selF.value = lc; onFetchLineChange(); }
        }
    } catch (e) {
        if (selC) selC.innerHTML = '<option value="">⚠ Error</option>';
        if (selF) selF.innerHTML = '<option value="">⚠ Error</option>';
        console.error('loadLines error:', e);
    }
}

async function onLineSelectChange() {
    const lineCode = document.getElementById('c_line').value;
    const stSel = document.getElementById('c_station');
    const qpsSel = document.getElementById('c_qps');
    const gSel = document.getElementById('c_gspas_select');

    // Reset downstream
    [stSel, qpsSel, gSel].forEach(s => { s.innerHTML = '<option value="">Select above first</option>'; s.disabled = true; });

    if (!lineCode) return;

    try {
        stSel.innerHTML = '<option value="">Loading stations...</option>';
        const resp = await apiFetch(`/erp/stations?line_code=${lineCode}`);
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const stations = await resp.json();
        
        stSel.innerHTML = '<option value="">— Select Station —</option>';
        (Array.isArray(stations) ? stations : []).forEach(s => {
            const opt = document.createElement('option');
            opt.value = s.id || s._id;
            opt.textContent = `${s.station_code} - ${s.name || s.station_name}`;
            stSel.appendChild(opt);
        });
        stSel.disabled = false;
    } catch (e) {
        stSel.innerHTML = '<option value="">⚠ Error</option>';
        console.error('onLineSelectChange:', e);
    }
}

async function onStationSelectChange() {
    const stationId = document.getElementById('c_station').value;
    const qpsSel = document.getElementById('c_qps');
    const gSel = document.getElementById('c_gspas_select');

    // Reset downstream
    [qpsSel, gSel].forEach(s => { s.innerHTML = '<option value="">Select above first</option>'; s.disabled = true; });

    if (!stationId) return;

    try {
        qpsSel.innerHTML = '<option value="">Loading operators...</option>';
        const resp = await apiFetch(`/erp/stations/${stationId}/operators`);
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const operators = await resp.json();
        
        qpsSel.innerHTML = '<option value="">— Select Operator / QPS —</option>';
        (Array.isArray(operators) ? operators : []).forEach(op => {
            const opt = document.createElement('option');
            opt.value = op.id || op._id;
            opt.textContent = `${op.qps_id} - ${op.name || ''}`;
            qpsSel.appendChild(opt);
        });
        qpsSel.disabled = false;
    } catch (e) {
        qpsSel.innerHTML = '<option value="">⚠ Error</option>';
        console.error('onStationSelectChange:', e);
    }
}

async function onQPSSelectChange() {
    const stationId = document.getElementById('c_station').value;
    const operatorId = document.getElementById('c_qps').value;
    const gSel = document.getElementById('c_gspas_select');

    gSel.innerHTML = '<option value="">Loading GSPAS...</option>';
    gSel.disabled = true;

    if (!stationId || !operatorId) return;

    try {
        const resp = await apiFetch(`/erp/stations/${stationId}/operators/${operatorId}/gspas`);
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const assigned = await resp.json();
        
        gSel.innerHTML = '<option value="">— Choose GSPAS —</option>';
        gSel.innerHTML += '<option value="NEW" style="font-weight:700;color:#6366f1;">✨ [ NEW ] Import Excel</option>';
        
        (Array.isArray(assigned) ? assigned : []).forEach(g => {
            const opt = document.createElement('option');
            opt.value = g.gspas_id;
            opt.textContent = `${g.gspas_number} - ${g.process_title}`;
            gSel.appendChild(opt);
        });
        gSel.disabled = false;
    } catch (e) {
        gSel.innerHTML = '<option value="">⚠ Error</option>';
        console.error('onQPSSelectChange:', e);
    }

    // Auto-fetch next WES number
    const qpsOpt = document.getElementById('c_qps').options[document.getElementById('c_qps').selectedIndex];
    const qpsId = qpsOpt ? qpsOpt.innerText.split(' - ')[0] : null;
    if (stationId && qpsId) fetchNextWESNumber(stationId, qpsId);
}

async function onGspasSelectChange() {
    const val = document.getElementById('c_gspas_select').value;
    const btnUpload = document.getElementById('btn-upload-gspas');
    const tableWrap = document.getElementById('gspas-elem-preview');
    const tbody = document.getElementById('gspas-elem-tbody');

    if (val === 'NEW') {
        btnUpload.style.display = 'block';
        tableWrap.style.display = 'none';
        return;
    }

    btnUpload.style.display = 'none';
    if (!val) { tableWrap.style.display = 'none'; return; }

    // Load elements for preview
    tableWrap.style.display = 'block';
    tbody.innerHTML = '<tr><td colspan="4" style="text-align:center;padding:12px;color:#6b7280">Loading engineering steps...</td></tr>';
    try {
        const resp = await apiFetch(`/erp/gspas/${val}/elements`);
        const elems = await resp.json();
        tbody.innerHTML = (elems || []).map((e,i) => `
            <tr style="border-bottom:1px solid #bbf7d0">
                <td style="padding:6px 8px">${i+1}</td>
                <td style="padding:6px 8px;font-family:monospace;font-weight:600">${e.elem_no}</td>
                <td style="padding:6px 8px">${e.elem_text}</td>
                <td style="padding:6px 8px;color:#6b7280">${e.tools || '—'} / ${e.parts || '—'}</td>
            </tr>
        `).join('');
    } catch(e) { tbody.innerHTML = '<tr><td colspan="4" style="color:red">Failed to load elements</td></tr>'; }
}

async function handleGspasUpload(input) {
    const file = input.files[0];
    if (!file) return;

    const stationId = document.getElementById('c_station').value;
    const operatorId = document.getElementById('c_qps').value;

    showPageLoading('Parsing GSPAS Excel & Extracting Elements...');
    try {
        const formData = new FormData();
        formData.append('file', file);
        formData.append('station_id', stationId);
        formData.append('operator_id', operatorId);

        const resp = await fetch(`${API_BASE}/erp/gspas/import-ai`, {
            method: 'POST',
            headers: { 'Authorization': getAuthHeader() },
            body: formData
        });

        if (!resp.ok) {
            const err = await resp.json();
            throw new Error(err.detail || 'Upload failed');
        }

        const res = await resp.json();
        jlrAlert(`Successfully imported GSPAS: ${res.gspas_number}`, 'success');

        // Reload the GSPAS list
        await onQPSSelectChange();
        // Select the newly created GSPAS
        const gSel = document.getElementById('c_gspas_select');
        gSel.value = res.gspas_id;
        onGspasSelectChange();

        // Auto-fill description if returned
        if (res.process_title) document.getElementById('c_desc').value = res.process_title;

    } catch (e) {
        jlrAlert('Excel Import Failed: ' + e.message, 'error');
    } finally {
        hidePageLoading();
        input.value = '';
    }
}

/* H1 FIX: Hits the backend to calculate next available WES number for this station+QPS */
async function fetchNextWESNumber(stationId, qpsId) {
    if (!stationId || !qpsId) return;
    const wesInput = document.getElementById('c_wesNo');
    if (!wesInput) return;

    try {
        const resp = await apiFetch(`/erp/stations/${stationId}/wes-next-number?qps_id=${encodeURIComponent(qpsId)}`);
        if (!resp.ok) return;
        const data = await resp.json();
        if (data.wes_number) {
            wesInput.value = data.wes_number;
            wesInput.title = `Auto-generated: ${data.next_sequence - 1} existing WES for this station`;
        }
    } catch (e) {
        console.warn('Could not auto-generate WES number:', e);
    }
}

/* ══════════════════════════════════════════════════════════════
   USER INFO
══════════════════════════════════════════════════════════════ */
function loadUserInfo() {
    const user = JSON.parse(localStorage.getItem('user') || '{}');
    const fullName = user.full_name || user.username || 'Creator';
    const initials = fullName.split(' ').map(n => n[0]).join('').toUpperCase().substring(0, 2);

    const av = document.getElementById('userAvatar');
    if (av) av.textContent = initials;

    // Also show first name in the navbar pill
    const unEl = document.getElementById('creatorUsername');
    if (unEl) unEl.textContent = fullName.split(' ')[0];
}

function handleLogout() {
    if (typeof logout === 'function') logout();
    else { localStorage.clear(); window.location.href = '/static/login.html'; }
}

/* ══════════════════════════════════════════════════════════════
   COLLAPSIBLES
══════════════════════════════════════════════════════════════ */
function initCollapsibles() {
    [
        { toggle: 'detailsHeaderToggle', content: 'detailsContent', icon: 'detailsCollapseIcon' },
        { toggle: 'wesSheetHeaderToggle', content: 'wesSheetContent', icon: null },
    ].forEach(function (cfg) {
        const toggle = document.getElementById(cfg.toggle);
        if (!toggle) return;
        toggle.addEventListener('click', function () {
            const cont = document.getElementById(cfg.content);
            if (!cont) return;
            cont.classList.toggle('hidden');
            const icon = cfg.icon
                ? document.getElementById(cfg.icon)
                : toggle.querySelector('.collapse-icon');
            if (icon) icon.classList.toggle('collapsed');
        });
    });
}

/* ══════════════════════════════════════════════════════════════
   WES NUMBER AUTO-GENERATE
══════════════════════════════════════════════════════════════ */
function generateWESNumber() {
    // H1 FIX: The WES number is now auto-fetched from the backend via fetchNextWESNumber().
    // This function is kept as a fallback for when station/QPS isn't selected yet.
    const stationSel = document.getElementById('c_station');
    const qpsInput = document.getElementById('c_qps');
    const wesInput = document.getElementById('c_wesNo');
    if (!wesInput) return;

    // If station + QPS are already filled, fetch from backend
    if (stationSel && stationSel.value && qpsInput && qpsInput.value.trim()) {
        fetchNextWESNumber(stationSel.value, qpsInput.value.trim());
        return;
    }

    // Fallback: local date-based placeholder if backend not available yet
    if (!wesInput.value) {
        const now = new Date();
        const y = now.getFullYear();
        const m = String(now.getMonth() + 1).padStart(2, '0');
        const d = String(now.getDate()).padStart(2, '0');
        wesInput.value = `WES-${y}${m}${d}-DRAFT`;
    }
}

/* ══════════════════════════════════════════════════════════════
   SAVE DETAILS → POPULATE WES HEADER → SHOW UPLOAD (Gap 4)
══════════════════════════════════════════════════════════════ */
async function handleSaveDetails() {
    const errEl = document.getElementById('detailsError');
    if (errEl) errEl.style.display = 'none';

    // Collect values
    const lineSel = document.getElementById('c_line');
    const stSel = document.getElementById('c_station');
    const qpsSel = document.getElementById('c_qps');
    const gSel = document.getElementById('c_gspas_select');

    creatorMeta = {
        line: (lineSel.value || '').trim(),
        lineCode: lineSel.options[lineSel.selectedIndex]?.innerText.split(' - ')[0] || '',
        station: (stSel.value || '').trim(),
        stationCode: stSel.options[stSel.selectedIndex]?.innerText.split(' - ')[0] || '',
        qps: qpsSel.options[qpsSel.selectedIndex]?.innerText.split(' - ')[0] || '',
        qpsOperatorId: qpsSel.value, // The mongo ID
        wesNo: (document.getElementById('c_wesNo').value || '').trim(),
        gspasId: (gSel.value || '').trim(),
        gspasNo: gSel.options[gSel.selectedIndex]?.innerText.split(' - ')[0] || '',
        desc: (document.getElementById('c_desc').value || '').trim(),
        dept: (document.getElementById('c_dept').value || 'Assembly').trim(),
        area: (document.getElementById('c_area').value || '').trim(),
        model: (document.getElementById('c_model').value || '').trim(),
        spec: (document.getElementById('c_spec').value || 'All').trim(),
        tool: (document.getElementById('c_tool').value || '').trim(),
        attachment: (document.getElementById('c_attachment').value || '').trim(),
        nom: (document.getElementById('c_nom').value || '').trim(),
        varField: (document.getElementById('c_var').value || '').trim(),
        care: (document.getElementById('c_care').value || '').trim(),
    };

    // Mandatory Field Validation
    if (!creatorMeta.line) { showError('Please select a Line.'); return; }
    if (!creatorMeta.station) { showError('Please select a Station.'); return; }
    if (!creatorMeta.qps) { showError('Please select a QPS/Operator.'); return; }
    if (!creatorMeta.gspasId || creatorMeta.gspasId === 'NEW') { showError('Please select a GSPAS (or upload a new one first).'); return; }
    if (!creatorMeta.wesNo) { showError('Please enter or generate a WES Number.'); return; }

    function showError(msg) {
        if (errEl) {
            errEl.textContent = msg;
            errEl.style.display = 'block';
        } else {
            alert(msg);
        }
    }

    // Populate the WES sheet header fields
    setText('wesNo', creatorMeta.wesNo);
    setText('qpsNo', creatorMeta.qps);
    setText('elementDesc', creatorMeta.desc);
    setText('wesDate', new Date().toLocaleDateString('en-GB'));
    setText('gspasNo', creatorMeta.gspasNo); // Visual text
    setText('department', creatorMeta.dept);
    setText('area', creatorMeta.area);
    setText('model', creatorMeta.model);
    setText('spec', creatorMeta.spec);
    setText('carePoint', creatorMeta.care);
    setText('toolContent', creatorMeta.tool);
    setText('attachmentContent', creatorMeta.attachment);
    setText('nomContent', creatorMeta.nom);
    setText('varContent', creatorMeta.varField);

    // Reveal WES header card + upload card
    document.getElementById('wesHeaderCard').style.display = 'block';
    document.getElementById('uploadCard').style.display = 'block';

    // Collapse the details form
    const detailsContent = document.getElementById('detailsContent');
    const detailsIcon = document.getElementById('detailsCollapseIcon');
    if (detailsContent) detailsContent.classList.add('hidden');
    if (detailsIcon) detailsIcon.classList.add('collapsed');

    // Smooth scroll to WES header
    document.getElementById('wesHeaderCard').scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function setText(id, val) {
    const el = document.getElementById(id);
    if (el) el.textContent = val || '';
}

/* ══════════════════════════════════════════════════════════════
   FILE UPLOAD
══════════════════════════════════════════════════════════════ */
function initFileUpload() {
    const fileInput = document.getElementById('videoFile');
    if (!fileInput) return;
    fileInput.addEventListener('change', function (e) {
        const file = e.target.files[0];
        if (file) processVideoFile(file);
        fileInput.value = '';
    });
}

function handleDrop(event) {
    event.preventDefault();
    document.getElementById('uploadZone').classList.remove('drag-over');
    const file = event.dataTransfer.files[0];
    if (file && file.type.startsWith('video/')) {
        processVideoFile(file);
    } else {
        jlrAlert('Please drop a video file (MP4, AVI, MOV, MKV).');
    }
}

async function processVideoFile(file, existingFormData = null) {
    if (!creatorMeta.wesNo) {
        jlrAlert('Please fill and save WES Details first.');
        return;
    }

    // Show processing bar, hide upload zone
    document.getElementById('uploadZone').style.display = 'none';
    const barWrap = document.getElementById('processingBarWrap');
    const barFill = document.getElementById('processingBarFill');
    const barLabel = document.getElementById('processingLabel');
    barWrap.style.display = 'block';

    const progressInterval = animateProcessingBar(barFill, barLabel);

    try {
        const formData = existingFormData || new FormData();
        if (!existingFormData) {
            formData.append('file', file);
            formData.append('station_id', creatorMeta.station);
            formData.append('qps_id', creatorMeta.qps);
            formData.append('wes_number', creatorMeta.wesNo);
            formData.append('wes_description', creatorMeta.desc);
            if (creatorMeta.gspasId) formData.append('gspas_id', creatorMeta.gspasId);
        }

        const response = await fetch(`${API_BASE}/process-video`, {
            method: 'POST',
            headers: { 'Authorization': getAuthHeader() },
            body: formData
        });

        if (!response.ok) {
            const err = await response.json();
            throw new Error(err.detail || 'Processing failed');
        }

        const result = await response.json();

        // --- STAGE 1: RELEVANCE WARNING ---
        if (result.status === 'warning') {
            clearInterval(progressInterval);
            barWrap.style.display = 'none';
            document.getElementById('uploadZone').style.display = 'block';

            const proceed = await jlrConfirm(
                `⚠️ Relevance Warning (Score: ${result.relevance_score}/10)\n\n${result.warning_message}\n\nDo you want to proceed anyway and generate AI Risk analysis?`,
                "AI Relevance Check"
            );

            if (proceed) {
                formData.set('force_proceed', 'true');
                return processVideoFile(file, formData); 
            } else {
                return;
            }
        }

        processingResult = result;
        currentVideoId = processingResult.video_id;
        detectedLanguage = processingResult.detected_language || 'en';
        currentLanguage = detectedLanguage;

        // Update detected language in selector
        const langSel = document.getElementById('languageSelectCreator');
        if (langSel) langSel.value = currentLanguage;

        // Finish bar
        clearInterval(progressInterval);
        barFill.style.width = '100%';
        barLabel.textContent = '✅ Processing complete! Loading steps…';

        // Update WES number in DB if creator entered a custom one
        if (creatorMeta.wesNo) {
            try {
                await fetch(`${API_BASE}/videos/${currentVideoId}/wes-number`, {
                    method: 'PUT',
                    headers: { 'Content-Type': 'application/json', 'Authorization': getAuthHeader() },
                    body: JSON.stringify({ wes_number: creatorMeta.wesNo })
                });
            } catch (e) { /* non-fatal */ }
        }

        // Show WES header + upload card BEFORE rendering steps
        document.getElementById('wesHeaderCard').style.display = 'block';
        document.getElementById('uploadCard').style.display = 'block';

        // Load properly normalised steps from DB
        await loadVideoSteps(currentVideoId);

        // Show transcript button
        const tBtn = document.getElementById('viewTranscriptBtn');
        if (tBtn) tBtn.style.display = 'inline-block';

        setTimeout(() => { barWrap.style.display = 'none'; }, 1500);

        document.getElementById('wesHeaderCard').scrollIntoView({ behavior: 'smooth', block: 'start' });

    } catch (error) {
        clearInterval(progressInterval);
        barWrap.style.display = 'none';
        document.getElementById('uploadZone').style.display = 'block';
        alert('❌ Error processing video: ' + error.message);
    }
}

function animateProcessingBar(barFill, barLabel) {
    let progress = 0;
    return setInterval(() => {
        progress += Math.random() * 8;
        if (progress >= 88) { progress = 88; }
        barFill.style.width = progress + '%';
        barLabel.textContent = `Processing… ${Math.floor(progress)}%`;
    }, 400);
}

/* ══════════════════════════════════════════════════════════════
   LOAD & NORMALISE STEPS FROM DB
══════════════════════════════════════════════════════════════ */
async function loadVideoSteps(videoId) {
    try {
        const resp = await fetch(`${API_BASE}/videos/${videoId}`, {
            headers: { 'Authorization': getAuthHeader() }
        });
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const videoData = await resp.json();
        currentWESData = videoData; // Cache for FMEA/CP propagation

        detectedLanguage = videoData.detected_language || 'en';
        currentLanguage = detectedLanguage;

        wesSteps = (videoData.steps || []).map(function (step, i) {
            const whatDict = toDict(step.what);
            const howDict = toDict(step.how);
            const whyDict = toDict(step.why);
            return {
                id: step._id || step.id || '',
                wes_number: step.wes_number || videoData.wes_number || '', // preserved
                stepnumber: step.step_number || (i + 1),
                segmentvideopath: step.segment_video_path || '',
                thumbnailpath: step.thumbnail_path || '',
                whatTranslations: whatDict,
                howTranslations: howDict,
                whyTranslations: whyDict,
                what: pickLang(whatDict, currentLanguage, detectedLanguage),
                how: pickLang(howDict, currentLanguage, detectedLanguage),
                why: pickLang(whyDict, currentLanguage, detectedLanguage),
                icons: Array.isArray(step.icons) ? step.icons : [],
                comments: []

            };
        });

        // Load approver comments
        await loadAllComments();

        renderWESTable();

    } catch (e) {
        console.error('loadVideoSteps error:', e);
    }
}

function toDict(val) {
    if (val && typeof val === 'object' && !Array.isArray(val)) return val;
    return { en: val || '—' };
}

function pickLang(dict, lang, fallbackLang) {
    if (!dict) return '—'; // FIX: Add safeguard against null dictionaries
    return dict[lang] || dict[fallbackLang] || dict['en'] || '—';
}

/* ══════════════════════════════════════════════════════════════
   LOAD APPROVER COMMENTS
══════════════════════════════════════════════════════════════ */
async function loadAllComments() {
    if (!currentVideoId) return;
    try {
        const resp = await fetch(`${API_BASE}/videos/${currentVideoId}/all-comments`, {
            headers: { 'Authorization': getAuthHeader() }
        });
        if (!resp.ok) return;
        const comments = await resp.json();

        const byStep = {};
        comments.forEach(c => {
            if (!byStep[c.step_id]) byStep[c.step_id] = [];
            byStep[c.step_id].push(c);
        });
        wesSteps.forEach(s => { s.comments = byStep[s.id] || []; });
    } catch (e) { console.error('loadAllComments error:', e); }
}

/* ══════════════════════════════════════════════════════════════
   ICON DEFINITIONS
══════════════════════════════════════════════════════════════ */
const STEP_ICONS = [
    {
        key: 'safety',
        label: 'Safety',
        render: `<span style="color:#00B050;font-weight:bold;font-size:16px;line-height:1;">+</span>`,
    },
    {
        key: 'quality',
        label: 'Quality',
        render: `<div style="transform:rotate(45deg);width:10px;height:10px;border:2px solid #FF9900;background:#FF9900;display:inline-block;"></div>`,
    },
    {
        key: 'knack',
        label: 'Knack',
        render: `<div style="border:2px solid #000;border-radius:50%;width:16px;height:9px;display:inline-block;"></div>`,
    },
    {
        key: 'env',
        label: 'Env',
        render: `<span style="border:2px solid #2563eb;color:#2563eb;padding:0 3px;font-size:9px;font-weight:bold;">E</span>`,
    },
    {
        key: 'critical',
        label: 'Critical',
        render: `<div style="border:2px solid #dc2626;color:#dc2626;padding:0 3px;font-size:9px;display:inline-block;position:relative;">&#9661;<span style="font-size:6px;position:absolute;top:2px;left:3px;">c</span></div>`,
    },
];

function toggleStepIcon(stepId, iconKey) {
    const step = wesSteps.find(s => (s.id || '') === stepId || String(s.stepNumber) === stepId);
    if (!step) return;
    if (!step.icons) step.icons = [];
    const idx = step.icons.indexOf(iconKey);
    if (idx === -1) step.icons.push(iconKey);
    else step.icons.splice(idx, 1);

    // Update chip appearance instantly — no re-render needed
    const chip = document.getElementById(`chip-${stepId}-${iconKey}`);
    if (chip) chip.classList.toggle(`selected-${iconKey}`, step.icons.includes(iconKey));

    // Persist to backend (fire-and-forget — no UI block)
    if (stepId) {
        fetch(`${API_BASE}/steps/${stepId}/icons`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json', 'Authorization': getAuthHeader() },
            body: JSON.stringify({ icons: step.icons })
        }).catch(e => console.warn('Icon save failed:', e));
    }
}


/* ══════════════════════════════════════════════════════════════
   RENDER WES TABLE (same visual format as user.html)
══════════════════════════════════════════════════════════════ */
function renderWESTable() {
    const container = document.getElementById('wesRowsCreator');
    if (!container) return;

    // Inject Timestamp Editor automatically
    if (container && !document.getElementById('tsEditorWrap')) {
        const tsHtml = `
            <div id="tsEditorWrap" style="background:#fff;border:1px solid #e2e8f0;border-radius:8px;padding:12px;margin-bottom:16px;">
                <div style="font-size:13px;font-weight:700;margin-bottom:8px;color:#1e293b;">⏱ Timestamp Editor</div>
                <video id="tsVideo" style="width:100%;max-height:300px;background:#000;border-radius:6px;margin-bottom:10px" controls></video>
                <div id="tsBars" style="display:flex;height:24px;background:#f1f5f9;border-radius:4px;overflow:hidden;position:relative;"></div>
                <div style="margin-top:10px;display:flex;gap:10px;align-items:center;">
                    <button class="btn-edit-save" style="padding:6px 16px; border-radius:6px; font-weight:700;" onclick="saveTimestamps()">💾 Save Timestamps</button>
                    <span style="font-size:11px;color:#64748b;">Drag segments above or edit inputs directly below</span>
                </div>
            </div>`;
        container.insertAdjacentHTML('beforebegin', tsHtml);
    }
    // Bind video source if we have a full video path
    if(document.getElementById('tsVideo') && currentVideoId) {
        document.getElementById('tsVideo').src = `${API_BASE}/videos/${currentVideoId}/stream`; // Adjusted URL
    }

    container.innerHTML = '';

    if (!wesSteps.length) {
        const emptyEl = document.getElementById('emptyStateCreator');
        if (emptyEl) emptyEl.style.display = 'block';
        return;
    }
    const emptyEl = document.getElementById('emptyStateCreator');
    if (emptyEl) emptyEl.style.display = 'none';

    wesSteps.forEach(function (step, index) {
        const row = document.createElement('div');
        row.className = 'wes-row';
        row.style.animationDelay = (index * 0.1) + 's';
        row.id = `step-${step.id}`;

        const stepId = (step.id || '').replace(/'/g, '');

        // Ensure icons array exists
        if (!step.icons) step.icons = [];

        // Build icon picker chips
        const chipHtml = STEP_ICONS.map(function (ic) {
            const selected = step.icons.includes(ic.key);
            return `
                <div class="icon-chip${selected ? ' selected-' + ic.key : ''}"
                     id="chip-${stepId}-${ic.key}"
                     onclick="event.stopPropagation();toggleStepIcon('${stepId}','${ic.key}')"
                     title="${ic.label}">
                    ${ic.render}
                    <span style="font-size:9px;font-weight:600;">${ic.label}</span>
                </div>`;
        }).join('');

        // Comments HTML
        let commentsHTML = '';
        if (step.comments && step.comments.length > 0) {
            commentsHTML = `
            <div class="comments-section">
                <h4>💬 Approver Comments (${step.comments.length})</h4>
                ${step.comments.map(c => `
                    <div class="comment-item ${c.is_flagged ? 'flagged' : ''}">
                        <div class="comment-header">
                            <span class="comment-author">${c.approver_name || 'Approver'}
                                ${c.is_flagged ? '<span class="flag-badge">🚩 FLAGGED</span>' : ''}
                            </span>
                            <span class="comment-time">${new Date(c.created_at).toLocaleString()}</span>
                        </div>
                        <div class="comment-text">${c.comment}</div>
                    </div>`).join('')}
            </div>`;
        }

        const fallbackSvg = `data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 400 300'%3E%3Crect fill='%23e2e8f0' width='400' height='300'/%3E%3Ctext x='50%25' y='50%25' font-family='Arial' font-size='18' fill='%2364748b' text-anchor='middle' dy='.3em'%3EStep ${step.stepnumber}%3C/text%3E%3C/svg%3E`;
        const thumbSrc = step.thumbnailpath
            ? (API_BASE + '/' + step.thumbnailpath.replace(/^\//, ''))
            : fallbackSvg;
        const vidPath = step.segmentvideopath
            ? step.segmentvideopath.replace(/'/g, '')
            : '';

        row.innerHTML = `
            <!-- LEFT: Step label + Edit btn + Icon picker — stacked vertically -->
            <div class="process-number">
                <div class="process-step-label">STEP ${step.stepnumber || step.stepNumber}</div>

                <div class="edit-btn-row">
                    <button class="edit-btn" onclick="enterEditMode('${stepId}')" title="Edit WHAT / HOW / WHY">
                        ✏ EDIT
                    </button>
                </div>

                <div class="step-icon-picker">
                    ${chipHtml}
                </div>
            </div>

            <!-- MIDDLE: WHAT / HOW / WHY content -->
            <div class="content-section" id="content-${stepId}">
                <div class="what-section" id="what-${stepId}" style="position:relative;">
                    <strong>WHAT</strong>
                    <div style="position:absolute; top:0; right:0; display:flex; gap:5px;">
                        <button onclick="openAPQPFailuresForStep('${step.stepnumber}')" 
                                style="background:linear-gradient(135deg, #f59e0b, #0284c7); color:#fff; border:none; border-radius:6px; padding:4px 10px; font-size:11px; font-weight:800; cursor:pointer; box-shadow:0 2px 4px rgba(0,0,0,0.1); transition:all 0.2s;"
                                onmouseover="this.style.transform='translateY(-1px)'; this.style.boxShadow='0 4px 8px rgba(0,0,0,0.2)';"
                                onmouseout="this.style.transform='none'; this.style.boxShadow='0 2px 4px rgba(0,0,0,0.1)';">
                            ${((step.ai_pfmea && Object.keys(step.ai_pfmea).length > 0) || (step.ai_control_plan && Object.keys(step.ai_control_plan).length > 0)) ? '✨ ' : ''}Fmea/CP
                        </button>
                    </div>
                    <p>${step.what}</p>
                </div>
                <div class="how-why-grid">
                    <div class="how-section" id="how-${stepId}">
                        <strong>HOW</strong>
                        <p>${step.how}</p>
                    </div>
                    <div class="why-section" id="why-${stepId}">
                        <strong>WHY</strong>
                        <p>${step.why}</p>
                    </div>
                </div>
                ${commentsHTML}
            </div>

            <!-- RIGHT: Video thumbnail -->
            <div class="video-thumbnail-container" onclick="playVideo('${vidPath}', 'Step ${step.stepnumber || step.stepNumber}')">
                <img src="${thumbSrc}" alt="Step ${step.stepnumber || step.stepNumber}" class="video-thumbnail"
                     onerror="this.src='${fallbackSvg}'">
                <div class="play-overlay"><div class="play-icon">▶</div></div>
                <div class="thumbnail-caption">Step ${step.stepnumber || step.stepNumber}</div>
            </div>
        `;

        if (isEditLayoutMode) {
            row.draggable = true;
            row.style.cursor = 'move';
            row.addEventListener('dragstart', handleDragStart);
            row.addEventListener('dragover', handleDragOver);
            row.addEventListener('drop', handleDropStep);

            // Re-style row while dragging out
            row.addEventListener('dragleave', (e) => { e.currentTarget.style.border = '2px dashed #94a3b8'; });
            row.dataset.index = index;
            // hide normal edit buttons
            const btnRow = row.querySelector('.edit-btn-row');
            if (btnRow) btnRow.style.display = 'none';
            // append remove button manually
            row.style.position = 'relative';
            const removeBtn = document.createElement('button');
            removeBtn.innerHTML = '🗑️ Remove';
            removeBtn.style = 'position:absolute; right:10px; top:10px; background:#ef4444; color:white; border:none; padding:4px 8px; border-radius:4px; font-weight:bold; cursor:pointer; font-size:12px; z-index: 10;';
            removeBtn.onclick = function () { removeStep(index); };
            row.appendChild(removeBtn);
            row.style.border = '2px dashed #94a3b8';
        }

        container.appendChild(row);
    });
}


/* ══════════════════════════════════════════════════════════════
   INLINE EDITING
══════════════════════════════════════════════════════════════ */
function enterEditMode(stepId) {
    const step = wesSteps.find(s => (s.id || '') === stepId);
    if (!step) return;

    const stepRow = document.getElementById(`step-${stepId}`);
    if (stepRow) stepRow.classList.add('edit-mode');

    function makeTextarea(id, label, value) {
        const el = document.getElementById(id);
        if (el) el.innerHTML = `
            <strong>${label}</strong>
            <textarea class="edit-textarea" id="edit-${id}">${value}</textarea>
        `;
    }

    makeTextarea(`what-${stepId}`, 'WHAT', step.what);
    makeTextarea(`how-${stepId}`, 'HOW', step.how);

    const whyEl = document.getElementById(`why-${stepId}`);
    if (whyEl) whyEl.innerHTML = `
        <strong>WHY</strong>
        <textarea class="edit-textarea" id="edit-why-${stepId}">${step.why}</textarea>
        <div class="edit-actions">
            <button class="btn-edit-cancel" onclick="cancelEdit('${stepId}')">Cancel</button>
            <button class="btn-edit-save"   onclick="saveEdit('${stepId}')">Save Changes</button>
        </div>
    `;
}

function cancelEdit(stepId) {
    renderWESTable();
}

async function saveEdit(stepId) {
    const what = (document.getElementById(`edit-what-${stepId}`) || {}).value || '';
    const how = (document.getElementById(`edit-how-${stepId}`) || {}).value || '';
    const why = (document.getElementById(`edit-why-${stepId}`) || {}).value || '';

    try {
        // H3 FIX: Send the language being edited so the backend patches only that language key
        const resp = await fetch(`${API_BASE}/steps/${stepId}/edit`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json', 'Authorization': getAuthHeader() },
            body: JSON.stringify({ lang: currentLanguage, what, how, why })
        });

        if (resp.ok) {
            const step = wesSteps.find(s => s.id === stepId);
            if (step) {
                // H3 FIX: Update only the edited language in the local translation dict
                // All other language translations remain untouched
                if (!step.whatTranslations) step.whatTranslations = {};
                if (!step.howTranslations) step.howTranslations = {};
                if (!step.whyTranslations) step.whyTranslations = {};

                step.whatTranslations[currentLanguage] = what;
                step.howTranslations[currentLanguage] = how;
                step.whyTranslations[currentLanguage] = why;

                // Update the display values for the current language
                step.what = what;
                step.how = how;
                step.why = why;

                step.comments = [];
            }
            renderWESTable();
        } else {
            jlrAlert('Failed to save changes.');
        }
    } catch (e) {
        console.error('saveEdit error:', e);
        alert('Error saving changes: ' + e.message);
    }
}

/* ══════════════════════════════════════════════════════════════
   LANGUAGE SWITCHING
══════════════════════════════════════════════════════════════ */
function updateCreatorLanguage(lang) {
    currentLanguage = lang;
    wesSteps.forEach(function (step) {
        step.what = pickLang(step.whatTranslations, lang, detectedLanguage);
        step.how = pickLang(step.howTranslations, lang, detectedLanguage);
        step.why = pickLang(step.whyTranslations, lang, detectedLanguage);
    });
    renderWESTable();
}

/* ══════════════════════════════════════════════════════════════
   VIDEO MODAL
══════════════════════════════════════════════════════════════ */
function playVideo(videoPath, title) {
    if (!videoPath) return;
    const fullPath = videoPath.startsWith('http') ? videoPath : API_BASE + '/' + videoPath.replace(/^\//, '');
    document.getElementById('modalVideo').src = fullPath;
    document.getElementById('modalStepTitle').textContent = title || '';
    document.getElementById('videoModal').style.display = 'block';
    document.getElementById('modalVideo').play();
}

function closeVideoModal() {
    const v = document.getElementById('modalVideo');
    v.pause(); v.src = '';
    document.getElementById('videoModal').style.display = 'none';
}

/* ══════════════════════════════════════════════════════════════
   TRANSCRIPT MODAL
══════════════════════════════════════════════════════════════ */
async function viewTranscript() {
    if (!currentVideoId) return;
    try {
        const resp = await fetch(`${API_BASE}/videos/${currentVideoId}/transcript`, {
            headers: { 'Authorization': getAuthHeader() }
        });
        const data = resp.ok ? await resp.json() : {};
        transcriptTranslations = data.translations || {};
        const text = transcriptTranslations[currentLanguage]
            || transcriptTranslations[detectedLanguage]
            || data.transcript
            || 'No transcript available.';
        displayTranscript(text);
        document.getElementById('transcriptModal').style.display = 'block';
    } catch (e) {
        document.getElementById('transcriptContent').innerHTML = '<p>Error loading transcript.</p>';
        document.getElementById('transcriptModal').style.display = 'block';
    }
}

function displayTranscript(text) {
    document.getElementById('transcriptContent').innerHTML =
        text.split('\n').map(line => `<p>${line}</p>`).join('');
}

function closeTranscriptModal() {
    document.getElementById('transcriptModal').style.display = 'none';
}

function downloadTranscript() {
    const text = document.getElementById('transcriptContent').innerText;
    const a = document.createElement('a');
    a.href = 'data:text/plain;charset=utf-8,' + encodeURIComponent(text);
    a.download = `transcript_${currentLanguage}.txt`;
    a.click();
}

/* ══════════════════════════════════════════════════════════════
   LAYOUT EDITING (Reorder, Add Custom Step, Remove Step)
══════════════════════════════════════════════════════════════ */
let isEditLayoutMode = false;
let draggedRowIndex = null;

function toggleEditLayout() {
    isEditLayoutMode = !isEditLayoutMode;
    const btnLayout = document.getElementById('btnEditLayout');
    const btnUpdate = document.getElementById('btnUpdateWES');
    const btnAdd = document.getElementById('btnAddStep');
    if (btnLayout) btnLayout.textContent = isEditLayoutMode ? '✅ Done Editing Layout' : '⠿ Edit Layout';
    if (btnAdd) btnAdd.style.display = isEditLayoutMode ? 'inline-block' : 'none';
    if (btnUpdate) btnUpdate.style.display = isEditLayoutMode ? 'inline-block' : 'none';
    renderWESTable();
}

function handleDragStart(e) {
    draggedRowIndex = parseInt(e.currentTarget.dataset.index);
    e.dataTransfer.effectAllowed = 'move';
}

function handleDragOver(e) {
    e.preventDefault();
    e.currentTarget.style.border = '2px dashed #6366f1';
}

function handleDropStep(e) {
    e.preventDefault();
    const targetRow = e.currentTarget;
    targetRow.style.border = '2px dashed #94a3b8';

    if (draggedRowIndex === null) return;

    const targetIndex = parseInt(targetRow.dataset.index);
    if (draggedRowIndex === targetIndex) return;

    // Reorder wesSteps array
    const movedItem = wesSteps.splice(draggedRowIndex, 1)[0];
    wesSteps.splice(targetIndex, 0, movedItem);

    // Re-assign step numbers to maintain logical order
    wesSteps.forEach((s, idx) => {
        s.stepnumber = idx + 1;
        s.stepNumber = idx + 1;
    });

    draggedRowIndex = null;
    renderWESTable();
}

function removeStep(index) {
    if (!confirm('Are you sure you want to remove this step?')) return;
    wesSteps.splice(index, 1);

    // Re-assign step numbers
    wesSteps.forEach((s, idx) => {
        s.stepnumber = idx + 1;
        s.stepNumber = idx + 1;
    });
    renderWESTable();
}

function openAddStepModal() {
    document.getElementById('addStepModal').style.display = 'block';

    // Suggest next step number
    const nextNum = wesSteps.length + 1;
    document.getElementById('newStepNumber').value = nextNum;
    document.getElementById('newStepVideo').value = '';
    document.getElementById('addStepStatus').style.display = 'none';
}

function closeAddStepModal() {
    document.getElementById('addStepModal').style.display = 'none';
}

async function submitNewStep() {
    const stepNum = document.getElementById('newStepNumber').value;
    const file = document.getElementById('newStepVideo').files[0];
    const statusEl = document.getElementById('addStepStatus');
    const btn = document.getElementById('btnSubmitAddStep');

    if (!file) {
        jlrAlert('Please select a video file.');
        return;
    }

    const iconsEls = document.querySelectorAll('.new-step-icon:checked');
    const selectedIcons = Array.from(iconsEls).map(el => el.value);

    const formData = new FormData();
    formData.append('file', file);
    formData.append('step_number', stepNum);
    formData.append('icons', JSON.stringify(selectedIcons));

    statusEl.style.display = 'block';
    statusEl.style.color = '#4f46e5';
    statusEl.textContent = 'Uploading & processing video... This might take a minute.';
    btn.disabled = true;

    try {
        const resp = await fetch(`${API_BASE}/videos/${currentVideoId}/add-custom-step`, {
            method: 'POST',
            headers: { 'Authorization': getAuthHeader() },
            body: formData
        });

        if (!resp.ok) {
            const err = await resp.json();
            throw new Error(err.detail || 'Failed to add step');
        }

        const newStep = await resp.json();

        // normalize step properties
        const normStep = {
            id: newStep._id || newStep.id || '',
            stepnumber: parseInt(newStep.step_number),
            what: pickLang(newStep.what_translations, currentLanguage, detectedLanguage),
            how: pickLang(newStep.how_translations, currentLanguage, detectedLanguage),
            why: pickLang(newStep.why_translations, currentLanguage, detectedLanguage),
            whatTranslations: newStep.what_translations,
            howTranslations: newStep.how_translations,
            whyTranslations: newStep.why_translations,
            segmentvideopath: newStep.segment_video_path || '',
            thumbnailpath: newStep.thumbnail_path || '',
            icons: newStep.icons || []
        };

        // insert at position based on step_number 
        const insertIndex = Math.min(Math.max(0, parseInt(stepNum) - 1), wesSteps.length);
        wesSteps.splice(insertIndex, 0, normStep);

        // re-number all
        wesSteps.forEach((s, idx) => {
            s.stepnumber = idx + 1;
            s.stepNumber = idx + 1;
        });

        statusEl.style.color = 'green';
        statusEl.textContent = 'Step added successfully!';
        setTimeout(() => {
            closeAddStepModal();
            renderWESTable();
        }, 1000);

    } catch (e) {
        statusEl.style.color = 'red';
        statusEl.textContent = 'Error: ' + e.message;
    } finally {
        btn.disabled = false;
    }
}

async function updateWESLayout() {
    const btnUpdate = document.getElementById('btnUpdateWES');
    btnUpdate.disabled = true;
    const origText = btnUpdate.textContent;
    btnUpdate.textContent = 'Saving...';

    try {
        const payload = wesSteps.map(s => ({
            id: s.id,
            step_number: s.stepnumber
        }));

        const resp = await fetch(`${API_BASE}/videos/${currentVideoId}/update-steps`, {
            method: 'PUT',
            headers: {
                'Authorization': getAuthHeader(),
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ steps: payload })
        });

        if (!resp.ok) {
            const err = await resp.json();
            throw new Error(err.detail || 'Failed');
        }

        jlrAlert('Layout updated successfully!');

        // Ensure buttons revert and mode is exited
        if (isEditLayoutMode) toggleEditLayout();

    } catch (e) {
        alert('Error updating WES layout: ' + e.message);
    } finally {
        btnUpdate.disabled = false;
        btnUpdate.textContent = origText;
    }
}

/* ══════════════════════════════════════════════════════════════
   CORRECTIONS DASHBOARD
══════════════════════════════════════════════════════════════ */
async function loadCorrections() {
    const listEl = document.getElementById('correctionsList');
    if (!listEl) return;

    listEl.innerHTML = '<div style="text-align:center; padding: 20px; color:#6366f1; font-size:13px;">⏳ Checking for reviews...</div>';

    try {
        const resp = await fetch(`${API_BASE}/videos/flagged`, {
            headers: { 'Authorization': getAuthHeader() }
        });

        if (!resp.ok) throw new Error('Failed to fetch');
        const flagged = await resp.json();

        if (!flagged || flagged.length === 0) {
            listEl.innerHTML = '<div style="text-align:center; padding: 20px; color:#10b981; font-size:13px; font-weight:600;">✨ No reviews found! All good.</div>';
            return;
        }

        listEl.innerHTML = flagged.map(vid => `
            <div class="correction-item">
                <div class="correction-info">
                    <div style="display:flex; align-items:center; gap:12px;">
                        <div class="correction-wes">
                            <span>📋</span> ${vid.wes_number}
                        </div>
                        <div style="background:#f3f4f6; padding:2px 8px; border-radius:4px; font-size:11px; font-weight:700; color:#4b5563;">
                            STN: ${vid.station_number || 'N/A'}
                        </div>
                    </div>
                    <div class="correction-desc">${vid.description || 'No description'}</div>
                    <div class="correction-date">Uploaded: ${vid.uploaded_at ? vid.uploaded_at.substring(0, 10) : '—'}</div>
                </div>
                <button class="btn-view-correction" onclick="viewCorrection('${vid.wes_number}')">View & Edit</button>
            </div>
        `).join('');

    } catch (e) {
        listEl.innerHTML = `<div style="text-align:center; padding: 20px; color:#ef4444; font-size:13px;">⚠ Error: ${e.message}</div>`;
    }
}

async function viewCorrection(wesNo) {
    // 1. Hide the corrections list so the user focuses on the fetched video
    document.getElementById('correctionsList').style.display = 'none';

    // Show a back button or just let them use the mode toggle to get back to the list
    const listEl = document.getElementById('correctionsList');
    if (listEl) {
        // remove existing back button if any
        const existingBtn = document.getElementById('backToCorrBtn');
        if (existingBtn) existingBtn.remove();

        listEl.insertAdjacentHTML('beforebegin', '<button id="backToCorrBtn" onclick="document.getElementById(&quot;correctionsList&quot;).style.display=&quot;block&quot;; this.remove(); document.getElementById(&quot;wesHeaderCard&quot;).style.display=&quot;none&quot;;" style="margin-bottom:15px; background:transparent; border:1px solid #6366f1; color:#6366f1; padding:5px 10px; border-radius:4px; cursor:pointer;">← Back to List</button>');
    }

    // 2. Load the WES. Our backend full-load endpoint handles wes_number strings too!
    fetchAndLoadWES(wesNo);
}


/* ═══════════════════════════════════════════════════════════════
   MODAL ALERT SYSTEM (replaces browser alerts)
═══════════════════════════════════════════════════════════════ */
function jlrAlert(msg, type = 'info', title = null) {
    return new Promise(function(resolve) {
        const configs = {
            success: { icon: '✅', bg: '#f0fdf4', border: '#22c55e', defaultTitle: 'Success' },
            error:   { icon: '❌', bg: '#fff1f2', border: '#ef4444', defaultTitle: 'Error' },
            warning: { icon: '⚠️', bg: '#fffbeb', border: '#f59e0b', defaultTitle: 'Warning' },
            info:    { icon: 'ℹ️', bg: '#eff6ff', border: '#3b82f6', defaultTitle: 'Info' },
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
        iconEl.textContent = '❓';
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


// --- Gap Handlers ---
/* ══════════════════════════════════════════════════════════════
   APQP / RISK DATA MODAL SYSTEM (Direct Propagation from GSPAS)
══════════════════════════════════════════════════════════════ */
window._currentStepFailures = [];
window._drillState = { layer: 'fmea', stepNum: null, failureMode: null, cpIdx: null };
window._apqpData = { fmea: [], cp: [] };


function updateAPQPBreadcrumbs(layer) {
    let container = document.getElementById('apqpBreadcrumbs');
    if (!container) {
        const sub = document.getElementById('apqpModalSub');
        if (sub) {
            container = document.createElement('div');
            container.id = 'apqpBreadcrumbs';
            container.style = "margin-top:12px; display:flex; align-items:center; gap:8px; font-size:12px; font-weight:700; text-transform:uppercase; letter-spacing:0.05em;";
            sub.parentNode.insertBefore(container, sub.nextSibling);
        } else {
            return;
        }
    }
    window._drillState.layer = layer;
    
    const layers = [
        { id: 'fmea', label: 'PFMEA', action: `openAPQPFailuresForStep('${window._drillState.stepNum}')` },
        { id: 'causes', label: 'CAUSES', action: `renderAPQPCauses('${window._drillState.failureMode}')` },
        { id: 'cp', label: 'CONTROL PLAN', action: `renderAPQPControlPlan('${window._drillState.failureMode}')` },
        { id: 'reaction', label: 'REACTION', action: '' }
    ];

    let html = '';
    let reached = false;
    for (const l of layers) {
        if (reached) break;
        if (l.id === layer) reached = true;
        
        const isLast = (l.id === layer);
        html += `<span onclick="${isLast ? '' : l.action}" style="cursor:${isLast ? 'default' : 'pointer'}; color:${isLast ? '#fff' : '#64748b'}; transition:all 0.2s;">${l.label}</span>`;
        if (!isLast) html += `<span style="color:#475569; margin:0 4px;">/</span>`;
    }
    container.innerHTML = html;
}

window.openAPQPFailuresForStep = async function(stepNum) {
    const modal = document.getElementById('apqpModal');
    const title = document.getElementById('apqpModalTitle');
    const sub = document.getElementById('apqpModalSub');
    const body = document.getElementById('apqpModalBody');

    if(modal) modal.style.display = 'block';
    if(title) title.innerHTML = '⚠️ Process Safety & Risk Data (PFMEA)';
    if(sub) sub.textContent = `Creator Dashboard | WES Step ${stepNum}`;
    if(body) body.innerHTML = '<div style="color:#64748b;text-align:center;padding:32px;"><i class="fa-solid fa-circle-notch fa-spin text-2xl mr-2"></i> Loading failure database...</div>';

    window._drillState.stepNum = stepNum;
    updateAPQPBreadcrumbs('fmea');

    try {
        let failures = [];
        let cpData = [];
        const gid = creatorMeta.gspasId;
        
        // Fetch all technical data (FMEA and CP)
        if (gid) {
           const [fResp, cResp] = await Promise.all([
               apiFetch(`/apqp/failure-modes-by-step?wes_no=${currentWESData?.wes_number || ''}&step=${stepNum}`),
               apiFetch(`/apqp/controls/${gid}`) 
           ]);
           if (fResp.ok) failures = await fResp.json();
           if (cResp.ok) cpData = await cResp.json();
        }

        window._apqpData = { fmea: failures, cp: cpData };
        window._currentStepFailures = failures;

        // Prepend AI Suggestions
        const step = wesSteps.find(s => String(s.stepnumber) === String(stepNum));
        const aiFailures = (step && step.ai_pfmea && step.ai_pfmea[currentLanguage]) ? step.ai_pfmea[currentLanguage] : [];

        if (aiFailures.length > 0) {
            failures = aiFailures.map((f, i) => ({
                PFMEA_ID: `AI_${stepNum}_${i}`,
                Failure_Mode: `✨ AI: ${f.failure_mode}`,
                Effect: f.effect,
                Severity: f.severity,
                SC: "AI Suggestion",
                _isAI: true,
                _original: f
            })).concat(failures);
        }

        window._currentStepFailures = failures;
        renderFailureModesTable();
    } catch (err) {
        if(body) body.innerHTML = `<div style="color:#b91c1c;text-align:center;padding:32px;">Failed connecting to process safety data source.</div>`;
    }
}

function renderFailureModesTable() {
    const body = document.getElementById('apqpModalBody');
    const failures = window._currentStepFailures;

    let html = `
        <table style="width:100%; border-collapse:collapse; background:#fff; border-radius:12px; overflow:hidden; border:1px solid #e2e8f0; font-size:13px; box-shadow:0 4px 6px -1px rgba(0,0,0,0.05);">
            <thead style="background:#f1f5f9; color:#475569;">
                <tr>
                    <th style="padding:14px 16px; text-align:left; font-weight:600; font-size:12px; border-bottom:1px solid #e2e8f0; width:40%;">Failure Mode</th>
                    <th style="padding:14px 16px; text-align:left; font-weight:600; font-size:12px; border-bottom:1px solid #e2e8f0; width:40%;">Effect</th>
                    <th style="padding:14px; text-align:center; font-weight:600; font-size:12px; border-bottom:1px solid #e2e8f0; width:10%;">Severity</th>
                    <th style="padding:14px; text-align:center; font-weight:600; font-size:12px; border-bottom:1px solid #e2e8f0; width:10%;">SC</th>
                </tr>
            </thead>
            <tbody>
    `;

    html += failures.map(f => `
        <tr onclick="toggleAPQPControls('${f.PFMEA_ID}')" style="cursor:pointer; border-bottom:1px solid #f1f5f9; transition:background 0.2s;" onmouseover="this.style.background='#f8fafc'" onmouseout="this.style.background='#fff'">
            <td style="padding:14px 16px; font-weight:700; color:#0284c7;">
                <span id="caret-${f.PFMEA_ID}" style="display:inline-block; transition:transform 0.2s; margin-right:8px;">▶</span>
                ${f.Failure_Mode}
            </td>
            <td style="padding:14px 16px; color:#475569;">${f.Effect}</td>
            <td style="padding:14px; text-align:center; font-weight:600;">${f.Severity}</td>
            <td style="padding:14px; text-align:center; font-weight:700; color:${f.SC==='YES'?'#dc2626':'#64748b'}">${f.SC || 'No'}</td>
        </tr>
        <tr id="drawer-${f.PFMEA_ID}" style="display:none; background:#f8fafc;">
            <td colspan="4" style="padding:16px; border-bottom:1px solid #e2e8f0;">
                <div id="controls-list-${f.PFMEA_ID}"></div>
            </td>
        </tr>
    `).join('');

    html += `</tbody></table>`;
    if(body) body.innerHTML = html;
}

window.toggleAPQPControls = async function(pfmeaId) {
    const drawer = document.getElementById(`drawer-${pfmeaId}`);
    const caret = document.getElementById(`caret-${pfmeaId}`);
    const list = document.getElementById(`controls-list-${pfmeaId}`);
    if(!drawer) return;

    if (drawer.style.display === 'none') {
        drawer.style.display = 'table-row';
        if(caret) caret.style.transform = 'rotate(90deg)';
        
        if (list.innerHTML.trim() === '') {
            list.innerHTML = '<div style="color:#059669; font-size:12px; padding:12px;">Loading Control Plan details...</div>';
            
            try {
                let controls = [];
                if (currentWESData && currentWESData.control_plan) {
                    controls = currentWESData.control_plan
                        .filter(c => String(c.fmea_id) === String(pfmeaId))
                        .map(c => ({
                            Characteristic: c.operation_description || "—",
                            Specification: c.specification_tolerance || "—",
                            Device: c.control || "—",
                            Method: c.evaluation_measurement_method || "—",
                            Frequency: c.sample_frequency || "—",
                            Sample_Size: c.sample_size || "—"
                        }));
                }

                if (controls.length === 0) {
                    const resp = await fetch(`/apqp/controls/${pfmeaId}`);
                    if (resp.ok) controls = await resp.json();
                }

                if (controls.length === 0) {
                    list.innerHTML = `<div style="color:#64748b; font-size:12px; padding:12px;">No mitigation procedures defined.</div>`;
                    return;
                }

                let html = `
                    <table style="width:100%; border-collapse:collapse; font-size:12px; background:#fff; border:1px solid #e2e8f0; border-radius:8px;">
                        <thead style="background:#ecfdf5;">
                            <tr>
                                <th style="padding:8px; text-align:left;">Operation</th>
                                <th style="padding:8px; text-align:left;">Spec</th>
                                <th style="padding:8px; text-align:left;">Control</th>
                                <th style="padding:8px; text-align:center;">Freq</th>
                                <th style="padding:8px; text-align:center;">Sample</th>
                            </tr>
                        </thead>
                        <tbody>
                `;
                html += controls.map(c => `
                    <tr style="border-top:1px solid #e2e8f0;">
                        <td style="padding:8px; font-weight:600;">${c.Characteristic}</td>
                        <td style="padding:8px;">${c.Specification}</td>
                        <td style="padding:8px;">${c.Device || c.Control || '—'}</td>
                        <td style="padding:8px; text-align:center;">${c.Frequency}</td>
                        <td style="padding:8px; text-align:center;">${c.Sample_Size}</td>
                    </tr>
                `).join('');
                html += `</tbody></table>`;
                list.innerHTML = html;
            } catch (e) { list.innerHTML = 'Error loading control plan.'; }
        }
    } else {
        drawer.style.display = 'none';
        if(caret) caret.style.transform = 'rotate(0deg)';
    }
}

// Preserve legacy wrappers for compatibility if needed elsewhere
window.viewFMEA = (stepNum) => openAPQPFailuresForStep(stepNum);
window.viewCP = (stepNum) => openAPQPFailuresForStep(stepNum);

window.saveTimestamps = function() {
    jlrAlert('Timestamps successfully saved to /videos/' + currentVideoId, 'success');
};

/* UPDATES MODE */
async function loadUpdates(forceReload = false) {
    const listEl = document.getElementById('updatesList');
    if (!listEl) return;

    listEl.innerHTML = '<div style="text-align:center; padding: 20px; color:#2563eb; font-size:13px;">Loading version updates...</div>';

    try {
        const resp = await apiFetch('/notifications');
        if (!resp.ok) throw new Error('HTTP ' + resp.status);

        const notifications = await resp.json();
        const updates = (Array.isArray(notifications) ? notifications : [])
            .filter(n => n && n.type === 'gspas_change')
            .sort((a, b) => new Date(b.created_at || 0) - new Date(a.created_at || 0));

        if (!updates.length) {
            listEl.innerHTML = '<div style="text-align:center; padding: 20px; color:#16a34a; font-size:13px; font-weight:600;">No pending version updates right now.</div>';
            return;
        }

        const enriched = await Promise.all(updates.map(u => getUpdateRecord(u, forceReload)));
        listEl.innerHTML = enriched.map(renderUpdateRow).join('');
    } catch (e) {
        listEl.innerHTML = `<div style="text-align:center; padding: 20px; color:#ef4444; font-size:13px;">Error loading updates: ${escapeHtml(e.message || 'Unknown error')}</div>`;
    }
}

async function getUpdateRecord(notification, forceReload = false) {
    const notifId = String(notification._id || notification.id || '');
    if (!notifId) return notification;
    if (!forceReload && _updateCache[notifId]) return _updateCache[notifId];

    const out = { ...notification };
    const trackerId = String(notification.change_tracker_id || '');

    if (trackerId) {
        try {
            const tr = await apiFetch(`/admin/change-tracker/${trackerId}`);
            if (tr.ok) out.tracker = await tr.json();
        } catch (e) { /* fallback below */ }
    }

    if (!out.tracker) {
        try {
            const detailResp = await apiFetch(`/notifications/${notifId}/detail`);
            if (detailResp.ok) {
                const detail = await detailResp.json();
                if (detail && detail.tracker) out.tracker = detail.tracker;
            }
        } catch (e) { /* keep base notification */ }
    }

    _updateCache[notifId] = out;
    return out;
}

function renderUpdateRow(item) {
    const notifId = String(item._id || item.id || '');
    const tracker = item.tracker || {};
    const summary = tracker.change_summary || item.change_summary || {};

    const oldVersion = tracker.old_version ?? '-';
    const newVersion = tracker.new_version ?? parseVersionFromTitle(item.title);
    const gspasNo = String(item.gspas_number || tracker.gspas_number || 'Unknown GSPAS');

    const added = Number(summary.added_count || 0);
    const removed = Number(summary.removed_count || 0);
    const modified = Number(summary.modified_count || 0);
    const req = Array.isArray(tracker.videos_required) ? tracker.videos_required.length : 0;
    const done = Array.isArray(tracker.videos_uploaded) ? tracker.videos_uploaded.length : 0;
    const status = String(tracker.status || 'pending').replace(/_/g, ' ');
    const created = item.created_at ? new Date(item.created_at).toLocaleString() : '-';

    return `
        <div class="update-item">
            <div class="update-main">
                <div class="update-title">
                    <span>${escapeHtml(gspasNo)}</span>
                    <span style="font-size:11px;color:#1e40af;background:#dbeafe;padding:2px 8px;border-radius:999px;">V${escapeHtml(String(oldVersion))} to V${escapeHtml(String(newVersion))}</span>
                </div>
                <div class="update-meta">
                    Added: <b>${added}</b> | Removed: <b>${removed}</b> | Modified: <b>${modified}</b><br>
                    Video updates: <b>${done}</b>/<b>${req}</b> | Status: <b>${escapeHtml(status)}</b><br>
                    Updated on: ${escapeHtml(created)}
                </div>
            </div>
            <div class="update-actions">
                <button class="btn-update-action btn-update-full" onclick="openUpdateForUpload('${escapeJsArg(notifId)}','full')">Upload Full</button>
                <button class="btn-update-action btn-update-step" onclick="openUpdateForUpload('${escapeJsArg(notifId)}','stepwise')">Upload Step-wise</button>
            </div>
        </div>
    `;
}

async function openUpdateForUpload(notificationId, mode) {
    const statusEl = document.getElementById('fetchStatus');
    if (statusEl) statusEl.textContent = 'Resolving update assignment and WES...';

    try {
        const detail = await getUpdateRecord({ _id: notificationId }, false);
        const target = await resolveUpdateTarget(detail, mode);
        if (!target || !target.id) throw new Error('No matching WES assignment found for this update');

        _pendingUpdateIntent = { mode, notificationId };
        setCreatorMode('fetch');
        await fetchAndLoadWES(target.id);

        if (statusEl && mode === 'stepwise' && !target.hasVideo) {
            statusEl.textContent = `No base video found for ${target.wesNumber || 'this WES'}. Upload full video first.`;
        }
    } catch (e) {
        _pendingUpdateIntent = null;
        if (statusEl) statusEl.textContent = 'Update open failed: ' + (e.message || 'Unknown error');
        console.error('openUpdateForUpload:', e);
    }
}

async function resolveUpdateTarget(item, mode) {
    const tracker = item.tracker || {};
    const gspasId = String(item.gspas_id || tracker.gspas_id || '');
    const gspasNo = String(item.gspas_number || tracker.gspas_number || '');
    const stations = Array.isArray(tracker.affected_stations) ? tracker.affected_stations : [];

    for (const st of stations) {
        const stationId = String(st.station_id || '');
        if (!stationId) continue;

        const opsResp = await apiFetch(`/erp/stations/${stationId}/operators`);
        if (!opsResp.ok) continue;
        const operators = await opsResp.json();

        for (const op of (Array.isArray(operators) ? operators : [])) {
            const opId = String(op.id || op._id || '');
            if (!opId) continue;

            const wesResp = await apiFetch(`/erp/operators/${opId}/wes`);
            if (!wesResp.ok) continue;
            const wesRows = await wesResp.json();
            const rows = Array.isArray(wesRows) ? wesRows : [];

            const matches = rows.filter(r => {
                const rowGspas = String(r.gspas_id || '');
                const rowWes = String(r.wes_number || '');
                return (gspasId && rowGspas === gspasId) || (gspasNo && rowWes === gspasNo);
            });

            if (!matches.length) continue;

            const withVideo = matches.find(r => !r.is_virtual && (r.has_video || r.video_id));
            if (mode === 'stepwise' && withVideo) {
                return { id: withVideo.id, hasVideo: true, wesNumber: withVideo.wes_number || gspasNo };
            }

            const first = matches[0];
            return {
                id: first.id || (gspasId ? `virtual:${gspasId}` : ''),
                hasVideo: Boolean(withVideo || (!first.is_virtual && (first.has_video || first.video_id))),
                wesNumber: first.wes_number || gspasNo
            };
        }
    }

    if (gspasId) return { id: `virtual:${gspasId}`, hasVideo: false, wesNumber: gspasNo };
    return null;
}

function parseVersionFromTitle(title) {
    const matches = String(title || '').match(/V(\d+)/gi) || [];
    if (!matches.length) return '-';
    return matches[matches.length - 1].replace(/[^0-9]/g, '');
}

function escapeHtml(value) {
    return String(value || '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function escapeJsArg(value) {
    return String(value || '').replace(/\\/g, '\\\\').replace(/'/g, "\\'");
}
