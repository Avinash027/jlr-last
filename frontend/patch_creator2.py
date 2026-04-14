import re
import codecs

with codecs.open("e:\\JLR - Copy\\frontend\\creator.js", "r", encoding="utf-8", errors="replace") as f:
    text = f.read()

# 1. Update onStationSelectChange and onQPSSelectChange
station_target = """async function onStationSelectChange() {"""
qps_target_end = """        gSel.innerHTML += '<option value="NEW" style="font-weight:700;color:#6366f1;">? [ NEW ] Import Excel</option>';

        (Array.isArray(assigned) ? assigned : []).forEach(g => {
            const opt = document.createElement('option');
            opt.value = g.gspas_id;
            opt.textContent = `${g.gspas_number} - ${g.process_title} (v${g.version})`;
            gSel.appendChild(opt);
        });
        gSel.disabled = false;
    } catch (e) {
        gSel.innerHTML = '<option value="">? Error</option>';
        console.error('onQPSSelectChange:', e);
    }
}"""

replacement_dropdowns = """async function reloadStationGspas() {
    const stationId = document.getElementById('c_station').value;
    const gSel = document.getElementById('c_gspas_select');
    if (!stationId) return;
    gSel.innerHTML = '<option value="">Loading gspas...</option>';
    gSel.disabled = true;
    try {
        const respGspas = await apiFetch(`/erp/stations/${stationId}/gspas`);
        if (respGspas.ok) {
            const assigned = await respGspas.json();
            gSel.innerHTML = '<option value="">- Choose gspas -</option>';
            gSel.innerHTML += '<option value="NEW" style="font-weight:700;color:#6366f1;">? [ NEW ] Import Excel</option>';
            (Array.isArray(assigned) ? assigned : []).forEach(g => {
                const opt = document.createElement('option');
                opt.value = g.gspas_id;
                opt.textContent = `${g.gspas_number} - ${g.process_title} (v${g.version})`;
                gSel.appendChild(opt);
            });
            gSel.disabled = false;
        }
    } catch (e) { console.error(e); }
}

async function onStationSelectChange() {
    const stationId = document.getElementById('c_station').value;
    const qpsSel = document.getElementById('c_qps');
    const gSel = document.getElementById('c_gspas_select');

    [qpsSel, gSel].forEach(s => { s.innerHTML = '<option value="">Select above first</option>'; s.disabled = true; });

    if (!stationId) return;

    try {
        qpsSel.innerHTML = '<option value="">Loading operators...</option>';
        const resp = await apiFetch(`/erp/stations/${stationId}/operators`);
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        const operators = await resp.json();

        qpsSel.innerHTML = '<option value="">- Select Operator / QPS (Optional) -</option>';
        (Array.isArray(operators) ? operators : []).forEach(op => {
            const opt = document.createElement('option');
            opt.value = op.id || op._id;
            opt.textContent = `${op.qps_id} - ${op.name || ''}`;
            qpsSel.appendChild(opt);
        });
        qpsSel.disabled = false;
        
        await reloadStationGspas();
    } catch (e) {
        console.error('onStationSelectChange:', e);
    }
}

async function onQPSSelectChange() {
    const stationId = document.getElementById('c_station').value;
    const operatorId = document.getElementById('c_qps').value;
    if (stationId && operatorId) fetchNextWESNumber(stationId, operatorId);
}"""

if "reloadStationGspas" not in text:
    start_idx = text.find(station_target)
    end_idx = text.find(qps_target_end) + len(qps_target_end)
    text = text[:start_idx] + replacement_dropdowns + text[end_idx:]

# 2. Fix handlegspasUpload reload statement
if "await onQPSSelectChange();" in text and "handlegspasUpload" in text:
    text = text.replace("await onQPSSelectChange();", "await reloadStationGspas();")


# 3. Replace APQP modal logic with GSPAS drill-down logic
apqp_start_target = "window.openAPQPFailuresForStep = async function (stepNum) {"
apqp_end_target = "window.saveTimestamps = function () {"

apqp_replacement = """
window._drillState = { stepNum: 0, elemNo: '', failureMode: '', cpIdx: '', causeText: '' };

window.openAPQPFailuresForStep = async function (stepNum) {
    const modal = document.getElementById('apqpModal');
    if (modal) modal.style.display = 'block';
    
    // Attempt mapping StepNum to elemNo if possible, otherwise use stepNum
    let eno = String(stepNum);
    if (currentWESData && currentWESData.steps) {
        const s = currentWESData.steps.find(x => String(x.step_number) === String(stepNum));
        if (s && s.elem_no) eno = s.elem_no;
    }
    
    window._drillState.stepNum = stepNum;
    window._drillState.elemNo = eno;
    
    openModalLayerFmea(eno);
}

function updateModalBreadcrumbs(layer) {
    const title = document.getElementById('apqpModalTitle');
    const sub = document.getElementById('apqpModalSub');
    if (!title) return;
    
    const ds = window._drillState;
    if (sub) sub.style.display = 'none'; // hide the sub in drilldown
    
    let bc = `<span style="opacity:0.6;font-size:12px;letter-spacing:1px;text-transform:uppercase">WES Step ${ds.stepNum}</span>`;
    if (layer === 'fmea') bc += ` &nbsp;>&nbsp; <span style="color:#10b981;font-size:12px;letter-spacing:1px;text-transform:uppercase">Element: ${ds.elemNo} > PFMEA</span>`;
    if (layer === 'causes') bc += ` &nbsp;>&nbsp; <span style="font-size:12px;letter-spacing:1px;text-transform:uppercase;opacity:0.6">Element: ${ds.elemNo}</span> &nbsp;>&nbsp; <span style="color:#10b981;font-size:12px;letter-spacing:1px;text-transform:uppercase">FMEA: ${ds.failureMode} > CAUSES</span>`;
    if (layer === 'cp') bc += ` &nbsp;>&nbsp; <span style="font-size:12px;letter-spacing:1px;text-transform:uppercase;opacity:0.6">Element: ${ds.elemNo}</span> &nbsp;>&nbsp; <span style="font-size:12px;letter-spacing:1px;text-transform:uppercase;opacity:0.6">FMEA: ${ds.failureMode}</span> &nbsp;>&nbsp; <span style="color:#10b981;font-size:12px;letter-spacing:1px;text-transform:uppercase">CAUSE > CONTROL PLAN</span>`;
    if (layer === 'reaction') bc += ` &nbsp;>&nbsp; <span style="font-size:12px;letter-spacing:1px;text-transform:uppercase;opacity:0.6">FMEA: ${ds.failureMode}</span> &nbsp;>&nbsp; <span style="color:#10b981;font-size:12px;letter-spacing:1px;text-transform:uppercase">REACTION PLAN</span>`;
    
    title.innerHTML = bc;
}

window.openModalLayerFmea = function(elemNo) {
    window._drillState.elemNo = elemNo;
    updateModalBreadcrumbs('fmea');
    const body = document.getElementById('apqpModalBody');
    
    const fms = (currentWESData && currentWESData.fmea) ? currentWESData.fmea.filter(f => f.elem_no === elemNo) : [];
    
    let html = `
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:16px;">
            <div style="font-size:16px; font-weight:800; color:var(--text-main)"><i class="fa-solid fa-arrow-left" style="cursor:pointer;margin-right:12px;opacity:0.6" onclick="document.getElementById('apqpModal').style.display='none'"></i> Element : PFMEA</div>
        </div>
        <table class="md-table" style="width:100%; border-collapse:collapse; background:#fff; border:1px solid #e2e8f0; border-radius:8px; overflow:hidden">
            <thead style="background:#0f172a; color:#fff; font-size:11px; text-transform:uppercase; letter-spacing:1px;">
                <tr><th style="padding:12px;text-align:left">Failure Mode</th><th style="padding:12px;text-align:left">Potential Effect(s)</th><th style="padding:12px;text-align:center">S</th><th style="padding:12px;text-align:center">Class</th><th style="padding:12px;text-align:right">Causes</th></tr>
            </thead>
            <tbody>
    `;
    if (fms.length === 0) html += `<tr><td colspan="5" style="padding:24px;text-align:center;color:#64748b">No FMEA definitions found.</td></tr>`;
    else html += fms.map(f => `
        <tr style="border-bottom:1px solid #e2e8f0;">
            <td style="padding:12px; font-weight:700; color:#0f172a; text-align:left;">${f.failure_mode}</td>
            <td style="padding:12px; font-size:12px; color:#475569; text-align:left;">${(Array.isArray(f.effects)?f.effects:[f.effects]).join('; ')}</td>
            <td style="padding:12px; font-size:14px; font-weight:800; text-align:center">${f.severity || '-'}</td>
            <td style="padding:12px; text-align:center">${f.class || '-'}</td>
            <td style="padding:12px; text-align:right"><button style="background:#1e293b;color:#f8fafc;border:none;padding:6px 12px;border-radius:6px;font-size:11px;font-weight:600;cursor:pointer" onclick="openModalLayerCauses('${elemNo}','${(f.failure_mode||'').replace(/'/g,"\\\\'")}')">Causes <i class="fa-solid fa-chevron-right" style="margin-left:4px;font-size:10px"></i></button></td>
        </tr>
    `).join('');
    html += `</tbody></table>`;
    body.innerHTML = html;
}

window.openModalLayerCauses = function(elemNo, failureMode) {
    window._drillState.failureMode = failureMode;
    updateModalBreadcrumbs('causes');
    const body = document.getElementById('apqpModalBody');
    
    // Fallback support if API returned 'fmea' correctly inside causes_records
    const allCausesSet = currentWESData && currentWESData.causes ? currentWESData.causes : [];
    const causes = allCausesSet.filter(f => String(f.elem_no) === String(elemNo) && String(f.failure_mode) === String(failureMode));
    
    let html = `
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:16px;">
            <button style="background:transparent;border:1px solid #cbd5e1;padding:6px 14px;border-radius:6px;font-size:12px;font-weight:600;cursor:pointer" onclick="openModalLayerFmea('${elemNo}')"><i class="fa-solid fa-arrow-left" style="margin-right:6px"></i> Back to FMEA</button>
            <div style="font-size:16px; font-weight:800; color:var(--text-main)">FM: Potential Causes</div>
        </div>
        <table class="md-table" style="width:100%; border-collapse:collapse; background:#fff; border:1px solid #e2e8f0; border-radius:8px; overflow:hidden">
            <thead style="background:#0f172a; color:#fff; font-size:11px; text-transform:uppercase; letter-spacing:1px;">
                <tr><th style="padding:12px;text-align:left;">Potential Cause(s)</th><th style="padding:12px;text-align:left;">Prevent Occurrence</th><th style="padding:12px;text-align:center">O</th><th style="padding:12px;text-align:left;">Detect Occurrence</th><th style="padding:12px;text-align:center">D</th><th style="padding:12px;text-align:right">Actions</th></tr>
            </thead>
            <tbody>
    `;
    if (causes.length === 0) html += `<tr><td colspan="6" style="padding:24px;text-align:center;color:#64748b">No Causes found.</td></tr>`;
    else html += causes.map(c => `
        <tr style="border-bottom:1px solid #e2e8f0;">
            <td style="padding:12px; font-weight:700; color:#0f172a; font-size:12px; text-align:left;">${c.cause || c.potential_cause || ''}</td>
            <td style="padding:12px; font-size:11px; color:#475569; text-align:left;">${c.preventative_action || '-'}</td>
            <td style="padding:12px; font-size:14px; font-weight:800; text-align:center">${c.occurrence || '-'}</td>
            <td style="padding:12px; font-size:11px; color:#475569; text-align:left;">${c.detective_action || c.detection_control || '-'}</td>
            <td style="padding:12px; font-size:14px; font-weight:800; text-align:center">${c.detection || '-'}</td>
            <td style="padding:12px; text-align:right"><button style="background:#1e293b;color:#f8fafc;border:none;padding:6px 12px;border-radius:6px;font-size:11px;font-weight:600;cursor:pointer" onclick="openModalLayerCP('${elemNo}','${(failureMode||'').replace(/'/g,"\\\\'")}', '${(c.cause || c.potential_cause || '').replace(/'/g,"\\\\'")}')">CP <i class="fa-solid fa-chevron-right" style="margin-left:4px;font-size:10px"></i></button></td>
        </tr>
    `).join('');
    html += `</tbody></table>`;
    body.innerHTML = html;
}

window.openModalLayerCP = function(elemNo, failureMode, causeText) {
    if (causeText) window._drillState.causeText = causeText;
    updateModalBreadcrumbs('cp');
    const body = document.getElementById('apqpModalBody');
    
    const allCP = currentWESData && currentWESData.cp ? currentWESData.cp : [];
    const cpdata = allCP.filter(c => String(c.elem_no) === String(elemNo) && String(c.failure_mode) === String(failureMode));
    
    let html = `
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:16px;">
            <button style="background:transparent;border:1px solid #cbd5e1;padding:6px 14px;border-radius:6px;font-size:12px;font-weight:600;cursor:pointer" onclick="openModalLayerCauses('${elemNo}','${(failureMode||'').replace(/'/g,"\\\\'")}')"><i class="fa-solid fa-arrow-left" style="margin-right:6px"></i> Back to Causes</button>
            <div style="font-size:16px; font-weight:800; color:var(--text-main)">Element : Control Plan</div>
        </div>
        <table class="md-table" style="width:100%; border-collapse:collapse; background:#fff; border:1px solid #e2e8f0; border-radius:8px; overflow:hidden">
            <thead style="background:#0f172a; color:#fff; font-size:11px; text-transform:uppercase; letter-spacing:1px;">
                <tr><th style="padding:12px;text-align:left;">Type</th><th style="padding:12px;text-align:left;">Characteristics</th><th style="padding:12px;text-align:center">Rating</th><th style="padding:12px;text-align:left;">Stage</th><th style="padding:12px;text-align:left;">Spec</th><th style="padding:12px;text-align:left;">Check</th><th style="padding:12px;text-align:left;">Sample</th><th style="padding:12px;text-align:left;">Freq</th><th style="padding:12px;text-align:left;">Control</th><th style="padding:12px;text-align:right">Action</th></tr>
            </thead>
            <tbody>
    `;
    if(cpdata.length === 0) html += `<tr><td colspan="10" style="padding:24px;text-align:center;color:#64748b">No Control Plan definitions.</td></tr>`;
    else html += cpdata.map((c, i) => `
        <tr style="border-bottom:1px solid #e2e8f0;">
            <td style="padding:12px; font-weight:700; color:#b45309; font-size:10px; text-transform:uppercase; text-align:left;">${c.type || 'PRODUCT'}</td>
            <td style="padding:12px; font-weight:700; color:#0f172a; font-size:12px; text-align:left;">${c.characteristic}</td>
            <td style="padding:12px; font-size:14px; font-weight:800; text-align:center">${c.rating || '-'}</td>
            <td style="padding:12px; font-size:11px; color:#475569; text-align:left;">${c.stage || '-'}</td>
            <td style="padding:12px; font-size:11px; color:#475569; text-align:left;">${c.specification_tolerance || c.tolerance || '-'}</td>
            <td style="padding:12px; font-size:11px; color:#475569; text-align:left;">${c.evaluation_measurement_method || c.check || '-'}</td>
            <td style="padding:12px; font-size:11px; color:#475569; text-align:left;">${c.sample_size || '-'}</td>
            <td style="padding:12px; font-size:11px; color:#475569; text-align:left;">${c.sample_frequency || c.frequency || '-'}</td>
            <td style="padding:12px; font-size:11px; color:#475569; text-align:left;">${c.control || '-'}</td>
            <td style="padding:12px; text-align:right"><button style="background:#1e293b;color:#f8fafc;border:none;padding:6px 12px;border-radius:6px;font-size:11px;font-weight:600;cursor:pointer" onclick="openModalLayerReaction('${elemNo}','${(failureMode||'').replace(/'/g,"\\\\'")}', ${i})">Reaction <i class="fa-solid fa-chevron-right" style="margin-left:4px;font-size:10px"></i></button></td>
        </tr>
    `).join('');
    html += `</tbody></table>`;
    body.innerHTML = html;
}

window.openModalLayerReaction = function(elemNo, failureMode, cpIdx) {
    window._drillState.cpIdx = parseInt(cpIdx);
    updateModalBreadcrumbs('reaction');
    const body = document.getElementById('apqpModalBody');
    
    // Find active CP
    const allCP = currentWESData && currentWESData.cp ? currentWESData.cp : [];
    const cpdata = allCP.filter(c => String(c.elem_no) === String(elemNo) && String(c.failure_mode) === String(failureMode));
    const activeCP = cpdata[cpIdx] || {};
    
    const allRP = currentWESData && currentWESData.reactions ? currentWESData.reactions : [];
    // Link by characteristic
    const reactionMatch = activeCP.characteristic ? allRP.filter(r => String(r.characteristic) === String(activeCP.characteristic)) : [];
    
    let html = `
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:16px;">
            <button style="background:transparent;border:1px solid #cbd5e1;padding:6px 14px;border-radius:6px;font-size:12px;font-weight:600;cursor:pointer" onclick="openModalLayerCP('${elemNo}','${(failureMode||'').replace(/'/g,"\\\\'")}')"><i class="fa-solid fa-arrow-left" style="margin-right:6px"></i> Back to Control Plan</button>
            <div style="font-size:16px; font-weight:800; color:var(--text-main)">Char : Reaction Plan</div>
        </div>
        <table class="md-table" style="width:100%; border-collapse:collapse; background:#fff; border:1px solid #e2e8f0; border-radius:8px; overflow:hidden">
            <thead style="background:#0f172a; color:#fff; font-size:11px; text-transform:uppercase; letter-spacing:1px;">
                <tr><th style="padding:12px;text-align:left;">Reaction Plan Description</th><th style="padding:12px;text-align:right;width:150px">Type</th></tr>
            </thead>
            <tbody>
    `;
    
    if(reactionMatch.length === 0) html += `<tr><td colspan="2" style="padding:24px;text-align:center;color:#64748b">No Reaction Plan definitions.</td></tr>`;
    else html += reactionMatch.map(r => `
        <tr style="border-bottom:1px solid #e2e8f0;">
            <td style="padding:12px; font-weight:700; color:#0f172a; font-size:12px; text-align:left;">${r.reaction_plan || r.description}</td>
            <td style="padding:12px; font-size:11px; color:#475569; text-align:right">${r.type || 'Planned'}</td>
        </tr>
    `).join('');
    html += `</tbody></table>`;
    body.innerHTML = html;
}

window.saveTimestamps = function () {"""

if apqp_start_target in text and apqp_end_target in text:
    s_idx = text.find(apqp_start_target)
    e_idx = text.find(apqp_end_target)
    if s_idx != -1 and e_idx != -1:
        text = text[:s_idx] + apqp_replacement + text[e_idx:]

with open("e:\\JLR - Copy\\frontend\\creator.js", "w", encoding="utf-8") as f:
    f.write(text)

print("creator.js patched.")
