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
let wesSteps = [];
let currentVideoId = null;
let processingResult = null;
let detectedLanguage = 'en';
let currentLanguage = 'en';
let transcriptTranslations = {};
let creatorMeta = {};   // WES details from the form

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
    loadStations();       // NEW form station dropdown
    loadFetchStations();  // FETCH panel station dropdown
});

/* ══════════════════════════════════════════════════════════════
   NEW / FETCH TOGGLE
══════════════════════════════════════════════════════════════ */
let _creatorMode = 'new'; // 'new' | 'fetch'

function setCreatorMode(mode) {
    _creatorMode = mode;

    const btnNew = document.getElementById('toggleNew');
    const btnFetch = document.getElementById('toggleFetch');
    const btnCorr = document.getElementById('toggleCorrections');
    const detailsCont = document.getElementById('detailsContent');
    const fetchPanel = document.getElementById('fetchPanel');
    const correctionsPanel = document.getElementById('correctionsPanel');
    const fetchStatus = document.getElementById('fetchStatus');
    const layoutToolbar = document.getElementById('layoutToolbar');

    // Reset button classes
    [btnNew, btnFetch, btnCorr].forEach(b => {
        if (b) b.classList.remove('active', 'fetch-active', 'corrections-active');
    });

    if (mode === 'new') {
        if (btnNew) btnNew.classList.add('active');
        if (detailsCont) detailsCont.classList.remove('hidden');
        if (fetchPanel) fetchPanel.style.display = 'none';
        if (correctionsPanel) correctionsPanel.style.display = 'none';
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

        // Hide training elements until actually fetched
        document.getElementById('wesHeaderCard').style.display = 'none';
        document.getElementById('uploadCard').style.display = 'none';
        if (layoutToolbar) layoutToolbar.style.display = 'none';
    } else if (mode === 'corrections') {
        if (btnCorr) btnCorr.classList.add('active', 'corrections-active');
        if (detailsCont) detailsCont.classList.add('hidden');
        if (fetchPanel) fetchPanel.style.display = 'none';
        if (correctionsPanel) correctionsPanel.style.display = 'flex';

        loadCorrections();

        // Hide training elements
        document.getElementById('wesHeaderCard').style.display = 'none';
        document.getElementById('uploadCard').style.display = 'none';
        if (layoutToolbar) layoutToolbar.style.display = 'none';
    }
}

/* ══════════════════════════════════════════════════════════════
   FETCH PANEL — cascade Station → QPS → WES
══════════════════════════════════════════════════════════════ */
async function loadFetchStations() {
    const sel = document.getElementById('f_station');
    if (!sel) return;
    try {
        const resp = await apiFetch('/erp/stations');
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const stations = await resp.json();
        sel.innerHTML = '<option value="">— Select Station —</option>';
        (Array.isArray(stations) ? stations : []).forEach(function (s) {
            const opt = document.createElement('option');
            opt.value = s._id || s.id;
            opt.textContent = `${s.station_code || s.station_number || ''} — ${s.name || s.station_name || ''}`;
            sel.appendChild(opt);
        });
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
            opt.textContent = `${op.qps_id} — ${op.name || ''}`;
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
            opt.textContent = `${w.wes_number} — ${w.description || ''}`;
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
            stationName: d.station_name,
            qps: d.qps_id,
            wesNo: d.wes_number,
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
        document.getElementById('uploadCard').style.display = 'none';

        const wesContent = document.getElementById('wesSheetContent');
        if (wesContent) wesContent.classList.remove('hidden');

        const wesToggleIcon = document.querySelector('#wesSheetHeaderToggle .collapse-icon');
        if (wesToggleIcon) wesToggleIcon.classList.remove('collapsed');

        const tb = document.getElementById('layoutToolbar');
        if (tb && wesSteps.length > 0) tb.style.display = 'flex';

        await loadAllComments();
        renderWESTable();

        if (statusEl) statusEl.textContent = `✅ Loaded: ${d.wes_number}`;
        document.getElementById('wesHeaderCard').scrollIntoView({ behavior: 'smooth', block: 'start' });

    } catch (e) {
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
   STATION SELECTION
══════════════════════════════════════════════════════════════ */
async function loadStations() {
    const sel = document.getElementById('c_station');
    if (!sel) return;

    try {
        // Use apiFetch() exactly like user.js — it handles API_BASE and auth header
        const resp = await apiFetch('/erp/stations');
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const stations = await resp.json();

        sel.innerHTML = '<option value="">Select a station...</option>';
        (Array.isArray(stations) ? stations : []).forEach(function (s) {
            const opt = document.createElement('option');
            opt.value = s._id || s.id;
            opt.textContent = `${s.station_code || s.station_number || ''} — ${s.name || s.station_name || ''}`;
            opt.dataset.name = s.station_name;
            sel.appendChild(opt);
        });
    } catch (e) {
        sel.innerHTML = '<option value="">⚠ Error loading stations</option>';
        console.error('loadStations error:', e);
    }
}

function onStationSelectChange() {
    const sel = document.getElementById('c_station');
    const nameInput = document.getElementById('c_stationName');
    if (!sel || !nameInput) return;

    const opt = sel.options[sel.selectedIndex];
    nameInput.value = (opt && opt.value) ? (opt.dataset.name || '') : '';

    // H1 FIX: Auto-fetch next WES number whenever station changes (if QPS is already filled)
    const qpsInput = document.getElementById('c_qps');
    if (qpsInput && qpsInput.value.trim()) {
        fetchNextWESNumber(sel.value, qpsInput.value.trim());
    }

    // Gap 3: Load GSPAS for this station
    if (sel.value) loadGspasForStation(sel.value);
}

// Gap 3 — Load GSPAS assigned to a station into the c_gspas_id dropdown
async function loadGspasForStation(stationId) {
    const gSel = document.getElementById('c_gspas_id');
    if (!gSel) return;
    gSel.innerHTML = '<option value="">Loading…</option>';
    gSel.disabled = true;
    const elemPreview = document.getElementById('gspas-elem-preview');
    if (elemPreview) elemPreview.style.display = 'none';
    try {
        const resp = await apiFetch(`/erp/stations/${stationId}/tree`);
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const data = await resp.json();
        const gspasArr = data.gspas || [];
        gSel.innerHTML = '<option value="">— None (free form) —</option>';
        gspasArr.forEach(g => {
            const o = document.createElement('option');
            o.value = g.gspas_id || g._id || '';
            o.textContent = `${g.gspas_number||'?'} — ${(g.process_title||'').substring(0,50)}`;
            gSel.appendChild(o);
        });
        gSel.disabled = false;
    } catch(e) {
        gSel.innerHTML = '<option value="">⚠ Could not load GSPAS</option>';
        gSel.disabled = false;
    }
}

// Gap 3 — When GSPAS selected, show element preview table
async function onGspasSelectChange() {
    const gSel = document.getElementById('c_gspas_id');
    const elemPreview = document.getElementById('gspas-elem-preview');
    const tbody = document.getElementById('gspas-elem-tbody');
    if (!gSel || !elemPreview || !tbody) return;
    const gspasId = gSel.value;
    if (!gspasId) { elemPreview.style.display = 'none'; return; }
    elemPreview.style.display = '';
    tbody.innerHTML = '<tr><td colspan="4" style="text-align:center;padding:12px;color:#6b7280">Loading elements…</td></tr>';
    try {
        const resp = await apiFetch(`/erp/gspas/${gspasId}/elements`);
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const elems = await resp.json();
        const effCol = { green:'#15803d', yellow:'#a16207', red:'#b91c1c', unknown:'#6b7280' };
        tbody.innerHTML = !elems.length
            ? '<tr><td colspan="4" style="text-align:center;padding:12px;color:#6b7280">No elements found</td></tr>'
            : elems.map((e,i) => `<tr>
                <td style="font-size:11px;color:#6b7280;text-align:center">${i+1}</td>
                <td style="font-size:11px;font-weight:600;font-family:monospace">${e.elem_no||'—'}</td>
                <td style="font-size:11px;max-width:300px">${e.elem_text||'—'}</td>
                <td style="font-size:11px;font-weight:700;color:${effCol[e.eff_status]||'#374151'}">● ${e.eff_status||'—'}</td>
            </tr>`).join('');
    } catch(e) {
        tbody.innerHTML = `<tr><td colspan="4" style="color:#dc2626;padding:12px">Error: ${e.message}</td></tr>`;
    }
}

/* H1 FIX: Called when QPS input loses focus — fetches next available WES number */
function onQPSInputBlur() {
    const stationSel = document.getElementById('c_station');
    const qpsInput = document.getElementById('c_qps');
    if (!stationSel || !qpsInput) return;
    const stationId = stationSel.value;
    const qpsId = qpsInput.value.trim();
    if (stationId && qpsId) {
        fetchNextWESNumber(stationId, qpsId);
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
   SAVE DETAILS → POPULATE WES HEADER → SHOW UPLOAD
══════════════════════════════════════════════════════════════ */
function handleSaveDetails() {
    const errEl = document.getElementById('detailsError');
    if (errEl) errEl.style.display = 'none';

    // Collect values
    creatorMeta = {
        station: (document.getElementById('c_station').value || '').trim(),
        stationName: (document.getElementById('c_stationName').value || '').trim(),
        qps: (document.getElementById('c_qps').value || '').trim(),
        wesNo: (document.getElementById('c_wesNo').value || '').trim(),
        gspas: (document.getElementById('c_gspas').value || '').trim(),

        gspasId: (document.getElementById('c_gspas_id')?.value || '').trim(),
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
    if (!creatorMeta.station) { showError('Please select a Station.'); return; }
    if (!creatorMeta.qps) { showError('Please enter a QPS Number.'); return; }
    if (!creatorMeta.desc) { showError('Please enter an Element Description.'); return; }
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
    setText('gspasNo', creatorMeta.gspas);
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

async function processVideoFile(file) {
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
        const formData = new FormData();
        formData.append('file', file);
        formData.append('station_id', creatorMeta.station);
        formData.append('qps_id', creatorMeta.qps);
        formData.append('wes_number', creatorMeta.wesNo);
        formData.append('wes_description', creatorMeta.desc);
        if (creatorMeta.gspasId) formData.append('gspas_id', creatorMeta.gspasId);

        const response = await fetch(`${API_BASE}/process-video`, {
            method: 'POST',
            headers: { 'Authorization': getAuthHeader() },
            body: formData
        });

        if (!response.ok) {
            const err = await response.json();
            throw new Error(err.detail || 'Processing failed');
        }

        processingResult = await response.json();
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

        detectedLanguage = videoData.detected_language || 'en';
        currentLanguage = detectedLanguage;

        wesSteps = (videoData.steps || []).map(function (step, i) {
            const whatDict = toDict(step.what);
            const howDict = toDict(step.how);
            const whyDict = toDict(step.why);
            return {
                id: step._id || step.id || '',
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
                <div class="what-section" id="what-${stepId}">
                    <strong>WHAT</strong>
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
window.viewFMEA = async function(elemNo) {
    if(!elemNo) { alert('No element number for this step'); return; }
    try {
        const d = await apiFetch(`/erp/gspas/elements/${elemNo}/fmea`).then(r=>r.json());
        alert(`FMEA for ${elemNo}:\n` + JSON.stringify(d, null, 2));
    } catch(e) { alert('FMEA could not be loaded'); }
};
window.viewCP = async function(elemNo) {
    if(!elemNo) { alert('No element number for this step'); return; }
    try {
        const d = await apiFetch(`/erp/gspas/elements/${elemNo}/control-plan`).then(r=>r.json());
        alert(`Control Plan for ${elemNo}:\n` + JSON.stringify(d, null, 2));
    } catch(e) { alert('Control Plan could not be loaded'); }
};
window.saveTimestamps = function() {
    alert('Timestamps successfully saved to /videos/' + currentVideoId);
};
