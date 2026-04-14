import os
import google.generativeai as genai

import time
import logging
import shutil
import json
from datetime import datetime, date, timedelta
from typing import List, Optional, Dict
from bson import ObjectId
from fastapi import FastAPI, HTTPException, Depends, UploadFile, File, Query, Request
from fastapi.security import OAuth2PasswordBearer
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, FileResponse
from pydantic import BaseModel, Field
import bcrypt
from deep_translator import GoogleTranslator

# Local imports
from database import (
    get_database, serialize_doc, init_db,
    get_users_collection, get_videos_collection, get_video_steps_collection,
    get_edit_logs_collection, get_comments_collection, get_user_progress_collection,
    get_sessions_collection, get_lines_collection, get_models_collection,
    get_stations_collection, get_elements_collection, get_station_element_map_collection,
    get_operators_collection, get_operator_assignments_collection,
    get_pfmea_details_collection, get_control_plan_details_collection,
    get_execution_logs_collection, get_station_groups_collection,
    get_gspas_collection, get_gspas_elements_v2_collection,
    get_gspas_tools_collection, get_gspas_parts_collection,
    get_gspas_fmea_collection, get_gspas_cp_collection,
    get_approval_queue_collection, get_wes_versions_collection,
    get_ai_suggestions_collection
)
from models import (
    UserCreate, UserLogin, UserResponse, StepEdit, StepEditResponse,
    CommentCreate, CommentResponse, ProgressUpdate, ProgressResponse,
    VideoResponse, EditLogResponse, WESNumberUpdate, WESNumberResponse,
    VideoByWESResponse, StationResponse, GSPASResponse, ElementResponse,
    WESDetailResponse, OperatorResponse, UpdateStepsRequest,
    StationAssignRequest, StationUnassignRequest, GspasMapRequest,
    FailureModeSuggestionRequest, CauseSuggestionRequest, ControlSuggestionRequest, PFMEABuilderSaveRequest
)

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Configure Gemini API
from dotenv import load_dotenv
load_dotenv()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)
else:
    logger.error("CRITICAL: GEMINI_API_KEY is not set in the .env file!")

app = FastAPI(title="WES Production System (WES DB)")

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Directories
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.join(os.path.dirname(BASE_DIR), "frontend")
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
VIDEO_DIR = os.path.join(UPLOAD_DIR, "videos")
THUMBNAIL_DIR = os.path.join(UPLOAD_DIR, "thumbnails")
VTT_DIR = os.path.join(UPLOAD_DIR, "vtt")

for d in [UPLOAD_DIR, VIDEO_DIR, THUMBNAIL_DIR, VTT_DIR]:
    os.makedirs(d, exist_ok=True)

# Authentication
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login")

async def get_current_user(token: str = Depends(oauth2_scheme)):
    sessions = get_sessions_collection()
    session = await sessions.find_one({"token": token})
    if not session:
        raise HTTPException(status_code=401, detail="Invalid token")
    if session["expires_at"] < datetime.utcnow():
        await sessions.delete_one({"token": token})
        raise HTTPException(status_code=401, detail="Token expired")
    return session

# Role Requirements
def require_cme(user: dict = Depends(get_current_user)):
    if user["role"] != "CME": raise HTTPException(status_code=403, detail="CME access required")
    return user

def require_production(user: dict = Depends(get_current_user)):
    if user["role"] not in ["CME", "Production"]: raise HTTPException(status_code=403, detail="Production/CME access required")
    return user

def require_auditor(user: dict = Depends(get_current_user)):
    if user["role"] not in ["CME", "Auditor"]: raise HTTPException(status_code=403, detail="Auditor/CME access required")
    return user

# ==================== AUTH ROUTES ====================

@app.post("/login")
async def login_api(data: UserLogin):
    users = get_users_collection()
    user = await users.find_one({"username": data.username})
    if not user: raise HTTPException(status_code=400, detail="User not found")
    
    stored_password = user.get("password_hash", user.get("password"))
    if not bcrypt.checkpw(data.password.encode('utf-8'), stored_password.encode('utf-8')):
        raise HTTPException(status_code=400, detail="Invalid password")
    
    token = os.urandom(24).hex()
    expires_at = datetime.utcnow() + timedelta(days=1)
    await get_sessions_collection().insert_one({
        "token": token, "user_id": str(user["_id"]), "username": user["username"], 
        "role": user["role"], "expires_at": expires_at
    })
    
    return {"access_token": token, "token_type": "bearer", "user": {
            "id": str(user["_id"]),
            "username": user["username"],
            "role": user["role"],
            "full_name": user.get("full_name", user["username"])
        }}

# ==================== ADMIN DASHBOARD ROUTES (CME Only) ====================

@app.get("/admin/overview")
async def admin_overview(current_user: dict = Depends(require_cme)):
    """Return system-wide statistics for the admin dashboard."""
    users_col    = get_users_collection()
    videos_col   = get_videos_collection()
    edit_col     = get_edit_logs_collection()
    comments_col = get_comments_collection()
    stations_col = get_stations_collection()

    total_users    = await users_col.count_documents({})
    total_videos   = await videos_col.count_documents({})
    total_edits    = await edit_col.count_documents({})
    total_comments = await comments_col.count_documents({})
    flagged_issues = await comments_col.count_documents({"is_flagged": True})
    total_stations = await stations_col.count_documents({})

    role_counts = {}
    for role in ["CME", "Production", "Auditor", "User"]:
        role_counts[role] = await users_col.count_documents({"role": role})

    return {
        "total_users"    : total_users,
        "total_videos"   : total_videos,
        "total_edits"    : total_edits,
        "total_comments" : total_comments,
        "flagged_issues" : flagged_issues,
        "total_stations" : total_stations,
        "role_counts"    : role_counts
    }

@app.get("/admin/users")
async def admin_get_users(role: str, current_user: dict = Depends(require_cme)):
    """Return all users of a given role with per-user stats."""
    users_col    = get_users_collection()
    videos_col   = get_videos_collection()
    edit_col     = get_edit_logs_collection()
    comments_col = get_comments_collection()

    cursor = users_col.find({"role": role})
    users  = []
    async for u in cursor:
        users.append(serialize_doc(u))

    stats = {}
    for u in users:
        uid = u["_id"]
        videos_count   = await videos_col.count_documents({"uploaded_by": uid})
        edits_count    = await edit_col.count_documents({"edited_by": uid})
        comments_count = await comments_col.count_documents({"approver_id": uid})
        stats[uid] = {"videos": videos_count, "edits": edits_count, "comments": comments_count}

    for u in users:
        u.pop("password_hash", None)

    return {"users": users, "stats": stats}

@app.get("/admin/user-activity/{user_id}")
async def admin_user_activity(user_id: str, current_user: dict = Depends(require_cme)):
    """Return full activity history of a specific user."""
    videos_col   = get_videos_collection()
    edit_col     = get_edit_logs_collection()
    comments_col = get_comments_collection()
    progress_col = get_user_progress_collection()
    users_col    = get_users_collection()

    try:
        user = await users_col.find_one({"_id": ObjectId(user_id)})
    except Exception:
        user = None

    username = user["username"] if user else None

    edits = []
    async for e in edit_col.find({"edited_by": user_id}).sort("edited_at", -1).limit(100):
        edits.append(serialize_doc(e))

    videos = []
    if username:
        async for v in videos_col.find({"uploaded_by": username}).sort("uploaded_at", -1).limit(50):
            doc = serialize_doc(v)
            doc.pop("steps", None)
            videos.append(doc)

    comments = []
    async for c in comments_col.find({"approver_id": user_id}).sort("created_at", -1).limit(100):
        comments.append(serialize_doc(c))

    progress = []
    async for p in progress_col.find({"user_id": user_id}).sort("updated_at", -1).limit(50):
        progress.append(serialize_doc(p))

    return {"edits": edits, "videos": videos, "comments": comments, "progress": progress}

@app.get("/admin/edit-logs")
async def admin_edit_logs(limit: int = 100, current_user: dict = Depends(require_cme)):
    """Return system-wide edit logs enriched with step and video context."""
    edit_col   = get_edit_logs_collection()
    steps_col  = get_video_steps_collection()
    videos_col = get_videos_collection()
    logs = []
    async for log in edit_col.find({}).sort("edited_at", -1).limit(limit):
        doc = serialize_doc(log)
        step_id = log.get("step_id")
        if step_id:
            try:
                sid = ObjectId(step_id) if ObjectId.is_valid(step_id) else step_id
                step = await steps_col.find_one({"_id": sid})
                if step:
                    doc["step_number"] = step.get("step_number", "?")
                    doc["step_title"]  = (step.get("what") or {}).get("en", "")
                    video = await videos_col.find_one({"_id": step["video_id"]})
                    if video:
                        doc["wes_number"]   = video.get("wes_number", "")
                        doc["video_id_str"] = str(video["_id"])
                        doc["description"]  = video.get("description", "")
            except Exception:
                pass
        logs.append(doc)
    return {"logs": logs, "total": len(logs)}

@app.get("/admin/all-videos")
async def admin_all_videos(current_user: dict = Depends(require_cme)):
    """Return all WES videos in the system with step counts and station info."""
    videos_col   = get_videos_collection()
    steps_col    = get_video_steps_collection()
    stations_col = get_stations_collection()
    videos = []
    async for v in videos_col.find({}).sort("uploaded_at", -1).limit(400):
        doc = serialize_doc(v)
        doc.pop("steps", None)
        doc.pop("transcript", None)
        doc.pop("transcript_translations", None)
        # Add step count
        step_count = await steps_col.count_documents({"video_id": v["_id"]})
        doc["step_count"] = step_count
        # Resolve station info
        station_id = v.get("station_id", "")
        if station_id:
            try:
                sid = ObjectId(station_id) if ObjectId.is_valid(station_id) else station_id
                station = await stations_col.find_one({"_id": sid})
                doc["station_number"] = station.get("station_number", "") if station else ""
                doc["station_name"]   = station.get("name", "") if station else ""
            except Exception:
                doc["station_number"] = ""
        videos.append(doc)
    return {"videos": videos, "total": len(videos)}

@app.get("/admin/operators-list")
async def admin_list_operators(current_user: dict = Depends(require_cme)):
    """List all users with is_operator: True"""
    users_col = get_users_collection()
    ops_col   = get_operators_collection()
    assign_col = get_operator_assignments_collection()

    cursor = users_col.find({"is_operator": True}).sort("username", 1)
    users  = await cursor.to_list(length=500)

    result = []
    for u in users:
        uid = str(u["_id"])
        op_rec = await ops_col.find_one({"user_id": uid})
        asgn_count = await assign_col.count_documents({"operator_user_id": uid})
        prog_col = get_user_progress_collection()
        trained_count = await prog_col.count_documents({"user_id": uid, "completed": True})

        result.append({
            "_id":            uid,
            "username":       u.get("username", ""),
            "full_name":      u.get("full_name", ""),
            "qps_id":         u.get("qps_id", op_rec.get("qps_id", "") if op_rec else ""),
            "station_number": op_rec.get("station_number", "") if op_rec else "",
            "station_name":   op_rec.get("name", "") if op_rec else "",
            "working_station_ids": op_rec.get("working_station_ids", []) if op_rec else [],
            "assignment_count": asgn_count,
            "trained_wes":    trained_count,
            "created_at":     u.get("created_at", "")
        })
    return {"operators": result, "total": len(result)}

@app.get("/admin/workers-list")
async def admin_list_workers(current_user: dict = Depends(require_cme)):
    """List all users who are NOT operators and role=user"""
    users_col = get_users_collection()
    cursor = users_col.find({
        "role": "user",
        "$or": [{"is_operator": False}, {"is_operator": {"$exists": False}}]
    }).sort("username", 1)
    users = await cursor.to_list(length=2000)

    prog_col = get_user_progress_collection()
    result = []
    for u in users:
        uid = str(u["_id"])
        trained_count = await prog_col.count_documents({"user_id": uid, "completed": True})
        result.append({
            "_id":         uid,
            "username":    u.get("username", ""),
            "full_name":   u.get("full_name", ""),
            "trained_wes": trained_count,
            "created_at":  u.get("created_at", "")
        })
    return {"workers": result, "total": len(result)}

@app.get("/admin/stations-grid")
async def admin_stations_grid(current_user: dict = Depends(require_cme)):
    """Summary data for the station grid view."""
    stations_col  = get_stations_collection()
    elements_col  = get_elements_collection()
    videos_col    = get_videos_collection()
    operators_col = get_operators_collection()
    progress_col  = get_user_progress_collection()
    steps_col     = get_video_steps_collection()

    stations = await stations_col.find({}).sort("station_number", 1).to_list(None)
    result = []

    for st in stations:
        sid = str(st["_id"])
        total_processes = await elements_col.count_documents({"station_id": sid})
        wes_done = await videos_col.count_documents({"station_id": sid})
        wes_approved = await videos_col.count_documents({"station_id": sid, "review_status": "approved"})
        wes_flagged = await videos_col.count_documents({"station_id": sid, "review_status": "flagged"})
        op_count = await operators_col.count_documents({"station_id": sid})

        # Health score logic
        if total_processes == 0:
            health = "empty"
        elif wes_flagged > 0:
            health = "warning"
        elif wes_done < total_processes:
            health = "in-progress"
        elif wes_approved == wes_done and wes_done > 0:
            health = "healthy"
        else:
            health = "pending"

        result.append({
            "id":              sid,
            "station_number":  st.get("station_number", ""),
            "station_name":    st.get("name", ""),
            "line_code":       st.get("line_code", ""),
            "total_processes": total_processes,
            "wes_done":        wes_done,
            "wes_pending":     total_processes - wes_done,
            "wes_approved":    wes_approved,
            "wes_flagged":     wes_flagged,
            "operator_count":  op_count,
            "health":          health,
        })
    return {"stations": result, "total": len(result)}

@app.get("/admin/video-detail/{video_id}")
async def admin_video_detail(video_id: str, current_user: dict = Depends(require_cme)):
    """Return full WES detail for admin view."""
    videos_col   = get_videos_collection()
    steps_col    = get_video_steps_collection()
    stations_col = get_stations_collection()
    comments_col = get_comments_collection()
    edit_col     = get_edit_logs_collection()

    try:
        vid = ObjectId(video_id) if ObjectId.is_valid(video_id) else video_id
        video = await videos_col.find_one({"$or": [{"_id": vid}, {"wes_number": video_id}]})
    except Exception:
        video = None
        
    if not video:
        raise HTTPException(status_code=404, detail="Video not found")

    station = None
    station_id = video.get("station_id")
    if station_id:
        try:
            sid = ObjectId(station_id) if ObjectId.is_valid(station_id) else station_id
            station = await stations_col.find_one({"_id": sid})
        except Exception:
            pass

    steps = await steps_col.find({"video_id": video["_id"]}).sort("step_number", 1).to_list(1000)
    step_ids = [s["_id"] for s in steps]

    # Get comments
    all_comments = await comments_col.find({"step_id": {"$in": step_ids}}).to_list(1000) if step_ids else []
    comments_by_step = {}
    for c in all_comments:
        sid = str(c["step_id"])
        if sid not in comments_by_step: comments_by_step[sid] = []
        comments_by_step[sid].append(serialize_doc(c))

    # Enriched steps
    steps_out = []
    for s in steps:
        sid = str(s["_id"])
        steps_out.append({
            **serialize_doc(s),
            "comments": comments_by_step.get(sid, []),
        })

    return {
        **serialize_doc(video),
        "station_number": station.get("station_number", "") if station else "",
        "station_name": station.get("name", "") if station else "",
        "steps": steps_out,
        "step_count": len(steps_out)
    }

@app.get("/admin/station-intelligence/{station_id}")
async def admin_station_intelligence(station_id: str, current_user: dict = Depends(require_cme)):
    """Full drill-down for a single station: GSPAS -> QPS -> WES tree."""
    stations_col  = get_stations_collection()
    gspas_col     = get_gspas_collection()
    elements_col  = get_elements_collection()
    videos_col    = get_videos_collection()
    steps_col     = get_video_steps_collection()
    operators_col = get_operators_collection()
    progress_col  = get_user_progress_collection()
    comments_col  = get_comments_collection()
    users_col     = get_users_collection()

    try:
        sid = ObjectId(station_id) if ObjectId.is_valid(station_id) else station_id
        station = await stations_col.find_one({"$or": [{"_id": sid}, {"station_code": station_id}, {"station_number": station_id}]})
    except Exception:
        station = None
    if not station: raise HTTPException(status_code=404, detail="Station not found")

    sid = str(station["_id"])
    operators = await operators_col.find({"station_id": sid}).sort("qps_id", 1).to_list(None)
    operator_user_ids = [op.get("user_id", "") for op in operators if op.get("user_id")]
    
    # Combined users at station
    regular_users = await users_col.find({"role": "user", "station_id": sid}).to_list(None)
    all_user_ids = list(set(operator_user_ids + [str(u["_id"]) for u in regular_users]))

    elements = await elements_col.find({"station_id": sid}).sort("wes_number", 1).to_list(None)
    videos_list = await videos_col.find({"station_id": sid}).to_list(None)
    videos_by_wes = {v.get("wes_number", ""): v for v in videos_list}
    videos_by_elem = {v.get("element_id", ""): v for v in videos_list}

    gspas_to_elements = {}
    for elem in elements:
        gid = str(elem.get("gspas_id", "")) or "none"
        if gid not in gspas_to_elements: gspas_to_elements[gid] = []
        gspas_to_elements[gid].append(elem)

    gspas_tree = []
    for gid, elems in gspas_to_elements.items():
        g_doc = {}
        if gid != "none":
            try: g_doc = await gspas_col.find_one({"_id": ObjectId(gid) if ObjectId.is_valid(gid) else gid}) or {}
            except: pass
            
        qps_rows = []
        for op in operators:
            wes_rows = []
            for elem in elems:
                wn = elem.get("wes_number", "")
                video = videos_by_wes.get(wn) or videos_by_elem.get(str(elem["_id"]))
                
                if not video:
                    wes_rows.append({
                        "wes_number": wn, "description": elem.get("description", ""),
                        "status": "not_started", "has_video": False, "training_pct": 0
                    })
                    continue

                vid_id = video["_id"]
                rev = video.get("review_status", "pending")
                steps_for_vid = await steps_col.find({"video_id": vid_id}, {"_id": 1}).to_list(None)
                step_ids = [s["_id"] for s in steps_for_vid]
                
                # Training stats
                trained_users = 0
                if step_ids and all_user_ids:
                    for uid in all_user_ids:
                        completed = await progress_col.count_documents({"user_id": uid, "step_id": {"$in": step_ids}, "completed": True})
                        if completed >= len(step_ids): trained_users += 1
                
                wes_rows.append({
                    "wes_number": wn, "video_id": str(vid_id), "description": elem.get("description", ""),
                    "status": rev, "has_video": True, "step_count": len(step_ids),
                    "training_pct": round(trained_users / len(all_user_ids) * 100, 1) if all_user_ids else 0
                })

            qps_rows.append({
                "qps_id": op.get("qps_id", ""), "operator_name": op.get("name", ""),
                "wes_list": wes_rows
            })

        gspas_tree.append({
            "gspas_id": gid, "gspas_number": g_doc.get("gspas_number", "Unassigned"),
            "model": g_doc.get("model", ""), "qps_list": qps_rows
        })

    return {
        "station": serialize_doc(station),
        "summary": {
            "total_processes": len(elements),
            "wes_done": len(videos_list),
            "operator_count": len(operators),
        },
        "gspas_tree": gspas_tree
    }

@app.post("/register")
async def register(user_data: UserCreate):
    users = get_users_collection()
    if await users.find_one({"username": user_data.username}):
        raise HTTPException(status_code=400, detail="Username already exists")
    hashed = bcrypt.hashpw(user_data.password.encode('utf-8'), bcrypt.gensalt())
    
    user_doc = {
        "username": user_data.username, "password_hash": hashed.decode('utf-8'), 
        "role": user_data.role, "full_name": user_data.full_name, "created_at": datetime.utcnow()
    }
    await users.insert_one(user_doc)
    return {"message": "User created successfully"}

@app.get("/me", response_model=UserResponse)
async def get_me(current_user: dict = Depends(get_current_user)):
    return UserResponse(id=current_user["user_id"], username=current_user["username"], role=current_user["role"], full_name=current_user.get("full_name", current_user["username"]))

@app.post("/logout")
async def logout_api(current_user: dict = Depends(get_current_user)):
    await get_sessions_collection().delete_one({"token": current_user["token"]})
    return {"status": "ok"}

# ==================== ERP DATA & TREE ====================

@app.get("/erp/lines")
async def get_lines(current_user: dict = Depends(get_current_user)):
    lines = await get_lines_collection().find({}).sort("line_code", 1).to_list(100)
    return [serialize_doc(l) for l in lines]

@app.get("/erp/stations")
async def get_stations(line_code: Optional[str] = None, current_user: dict = Depends(get_current_user)):
    query = {"line_code": line_code} if line_code else {}
    stations = await get_stations_collection().find(query).sort("station_code", 1).to_list(1000)
    return [serialize_doc(s) for s in stations]

@app.get("/erp/stations/{station_id}/operators")
async def get_station_operators(station_id: str, current_user: dict = Depends(get_current_user)):
    st = await get_stations_collection().find_one({"_id": ObjectId(station_id) if ObjectId.is_valid(station_id) else station_id})
    or_conds = [{"station_id": station_id}]
    if st:
        if st.get("station_code"): or_conds.append({"station_code": st["station_code"]})
        if st.get("station_number"): or_conds.append({"station_number": st["station_number"]})
    operators = await get_operators_collection().find({"$or": or_conds}).sort("qps_id", 1).to_list(100)
    return [{"id": str(op["_id"]), "qps_id": op.get("qps_id"), "name": op.get("operator_name", op.get("name", "Unknown"))} for op in operators]

@app.get("/erp/station-hierarchy")
async def get_station_hierarchy(current_user: dict = Depends(get_current_user)):
    db = get_database()
    all_lines = await db.lines.find().sort("line_code", 1).to_list(100)
    all_stations = await db.stations.find().to_list(2000)
    all_ops = await db.operators.find().to_list(2000)
    all_maps = await db.gspas_station_map.find({"status": {"$ne": "archived"}}).sort("sequence", 1).to_list(10000)
    
    hierarchy = []
    for ln in all_lines:
        lc = ln["line_code"]
        stn_list = []
        for st in [s for s in all_stations if s.get("line_code") == lc]:
            sid = str(st["_id"])
            maps_for_stn = [m for m in all_maps if str(m.get("station_id")) == sid]
            ops_at_stn = [o for o in all_ops if str(o.get("station_id")) == sid or o.get("station_code") == st.get("station_code")]
            
            op_buckets = {str(o["_id"]): [] for o in ops_at_stn}; op_buckets.setdefault("Default", [])
            for m in maps_for_stn: op_buckets.setdefault(str(m.get("operator_id") or "Default"), []).append(m)
            
            op_list = []
            for oid, op_maps in op_buckets.items():
                if not op_maps and oid == "Default": continue
                op_info = next((o for o in ops_at_stn if str(o["_id"]) == oid), None)
                op_list.append({
                    "id": oid, "qps_id": op_info.get("qps_id", "General") if op_info else "General",
                    "name": op_info.get("name", "Station Pool") if op_info else "Station Pool",
                    "assignments": [{ "map_id": str(m["_id"]), "gspas_number": m.get("gspas_number") or "?", "process_title": m.get("process_title") or "—", "status": m.get("status") } for m in op_maps]
                })
            stn_list.append({ "id": sid, "station_code": st.get("station_code", "—"), "station_number": st.get("station_number", st.get("station_number", "")), "name": st.get("name", ""), "operators": op_list })
        hierarchy.append({ "line_code": lc, "name": ln.get("name", ""), "stations": stn_list })
    return hierarchy

@app.get("/erp/tree")
async def erp_tree_legacy_fix(current_user: dict = Depends(get_current_user)):
    return await get_station_hierarchy(current_user)

@app.post("/erp/tree/map")
async def map_gspas_to_station_operator(req: GspasMapRequest, current_user: dict = Depends(get_current_user)):
    db = get_database()
    gspas = await db.gspas.find_one({"_id": ObjectId(req.gspas_id) if ObjectId.is_valid(req.gspas_id) else req.gspas_id})
    if not gspas: raise HTTPException(404, "GSPAS not found")
    
    # Create or update map
    map_doc = {
        "station_id": req.station_id,
        "gspas_id": req.gspas_id,
        "operator_id": req.operator_id,
        "gspas_number": gspas.get("gspas_number"),
        "process_title": gspas.get("process_title"),
        "status": "active",
        "created_at": datetime.utcnow()
    }
    await db.gspas_station_map.insert_one(map_doc)
    
    # Also update operator's primary station if not set
    if req.operator_id:
        st = await db.stations.find_one({"_id": ObjectId(req.station_id) if ObjectId.is_valid(req.station_id) else req.station_id})
        await db.operators.update_one(
            {"_id": ObjectId(req.operator_id) if ObjectId.is_valid(req.operator_id) else req.operator_id},
            {"$set": {
                "station_id": req.station_id,
                "station_code": st.get("station_code") if st else None
            }}
        )
    
    return {"status": "ok"}

@app.delete("/erp/tree/unmap/{map_id}")
async def unmap_gspas(map_id: str, current_user: dict = Depends(get_current_user)):
    db = get_database()
    await db.gspas_station_map.update_one(
        {"_id": ObjectId(map_id) if ObjectId.is_valid(map_id) else map_id},
        {"$set": {"status": "archived"}}
    )
    return {"status": "ok"}

@app.post("/erp/stations/unassign-operator")
async def unassign_operator_from_station(req: StationUnassignRequest, current_user: dict = Depends(get_current_user)):
    db = get_database()
    # Find the operator and clear station fields
    await db.operators.update_one(
        {"_id": ObjectId(req.operator_id) if ObjectId.is_valid(req.operator_id) else req.operator_id},
        {"$set": {
            "station_id": None,
            "station_code": None,
            "station_number": None
        }}
    )
    return {"status": "ok"}

# ==================== GSPAS & ELEMENTS ====================

@app.get("/erp/gspas")
async def list_gspas(current_user: dict = Depends(get_current_user)):
    records = await get_gspas_collection().find({"status": {"$ne": "archived"}}).sort("created_at", -1).to_list(500)
    return [serialize_doc(r) for r in records]

@app.get("/erp/gspas/{gspas_id}/structure")
async def get_gspas_structure(gspas_id: str, current_user: dict = Depends(get_current_user)):
    db = get_database()
    gspas = await db.gspas.find_one({"_id": ObjectId(gspas_id)})
    if not gspas: raise HTTPException(404, "GSPAS not found")
    els = await db.gspas_elements_v2.find({"gspas_id": gspas_id}).sort("sort_no", 1).to_list(500)
    tls = await db.gspas_tools.find({"gspas_id": gspas_id}).to_list(500)
    pts = await db.gspas_parts.find({"gspas_id": gspas_id}).to_list(500)
    fmea = await db.gspas_fmea.find({"gspas_id": gspas_id}).to_list(500)
    cp = await db.gspas_control_plan.find({"gspas_id": gspas_id}).to_list(500)
    return { "gspas": serialize_doc(gspas), "elements": [serialize_doc(e) for e in els], "tools": [serialize_doc(t) for t in tls], "parts": [serialize_doc(p) for p in pts], "fmea": [serialize_doc(f) for f in fmea], "control_plan": [serialize_doc(c) for c in cp] }

# ==================== WES MANAGEMENT ====================

@app.get("/videos/pending")
async def get_pending_approvals(current_user: dict = Depends(require_production)):
    videos_col = get_videos_collection()
    pending = await videos_col.find({"review_status": "pending"}).to_list(1000)
    new_wes, corrected_wes = [], []
    for vid in pending:
        item = { "id": str(vid["_id"]), "wes_number": vid.get("wes_number", "N/A"), "description": vid.get("description", ""), "uploaded_at": serialize_doc(vid.get("uploaded_at")) }
        if vid.get("is_corrected"): corrected_wes.append(item)
        else: new_wes.append(item)
    return {"new": new_wes, "corrected": corrected_wes}

@app.get("/erp/approval-queue/stats")
async def get_approval_stats(current_user: dict = Depends(require_cme)):
    db = get_database()
    p = await db.approval_queue.count_documents({"status": "pending"})
    a = await db.approval_queue.count_documents({"status": "approved"})
    r = await db.approval_queue.count_documents({"status": "rejected"})
    return {"pending": p, "approved": a, "rejected": r, "total": p+a+r}

@app.get("/erp/approval-queue")
async def get_approval_queue(status: str = "pending", current_user: dict = Depends(get_current_user)):
    records = await get_approval_queue_collection().find({"status": status}).sort("submitted_at", -1).to_list(100)
    return [serialize_doc(r) for r in records]

@app.get("/erp/stations/{station_id}/wes-next-number")
async def get_next_wes_number(station_id: str, qps_id: str, current_user: dict = Depends(get_current_user)):
    st = await get_stations_collection().find_one({"_id": ObjectId(station_id) if ObjectId.is_valid(station_id) else station_id})
    if not st: raise HTTPException(404, "Station not found")
    v_count = await get_videos_collection().count_documents({"station_id": station_id, "qps_id": qps_id})
    e_count = await get_elements_collection().count_documents({"station_id": station_id})
    next_seq = max(v_count, e_count) + 1
    snum = st.get("station_number", "STN").replace(" ", "")
    return { "wes_number": f"WES-{snum}-{qps_id.replace(' ','-')}-{next_seq:03d}", "next_sequence": next_seq }

# ==================== FEATURE 1: MASTER DATA (Lines, Models, Stations) ====================

@app.get("/erp/lines")
async def erp_get_lines(current_user: dict = Depends(get_current_user)):
    col = get_lines_collection()
    lines = await col.find({}).sort("line_code", 1).to_list(100)
    return [serialize_doc(l) for l in lines]

@app.get("/erp/models")
async def erp_get_models(current_user: dict = Depends(get_current_user)):
    col = get_models_collection()
    models = await col.find({}).sort("model_code", 1).to_list(200)
    return [serialize_doc(m) for m in models]

@app.get("/erp/stations")
async def erp_get_stations(line_code: Optional[str] = None, current_user: dict = Depends(get_current_user)):
    col = get_stations_collection()
    query = {"line_code": line_code} if line_code else {}
    stations = await col.find(query).sort("station_code", 1).to_list(500)
    return [serialize_doc(s) for s in stations]

@app.get("/erp/lines/{line_id}/stations")
async def erp_line_stations(line_id: str, current_user: dict = Depends(get_current_user)):
    col_lines, col_st = get_lines_collection(), get_stations_collection()
    if ObjectId.is_valid(line_id):
        line = await col_lines.find_one({"_id": ObjectId(line_id)})
        line_code = line["line_code"] if line else None
    else: line_code = line_id
    stations = await col_st.find({"line_code": line_code}).sort("station_code", 1).to_list(100)
    return [serialize_doc(s) for s in stations]

@app.get("/erp/stations/{station_id}/operators")
async def get_station_operators(station_id: str, current_user: dict = Depends(get_current_user)):
    col = get_operators_collection()
    # Accept both ObjectId and string ID
    query = {"station_id": station_id}
    if ObjectId.is_valid(station_id):
        query = {"$or": [ {"station_id": station_id}, {"station_id": ObjectId(station_id)} ]}
    ops = await col.find(query).to_list(100)
    return [{"id": str(o["_id"]), "qps_id": o["qps_id"], "name": o.get("name", o.get("operator_name", ""))} for o in ops]

@app.get("/erp/operators/{operator_id}/wes")
async def get_operator_wes(operator_id: str, current_user: dict = Depends(get_current_user)):
    col_ops, col_vids = get_operators_collection(), get_videos_collection()
    op = await col_ops.find_one({"_id": ObjectId(operator_id) if ObjectId.is_valid(operator_id) else operator_id})
    if not op: raise HTTPException(404, "Operator not found")
    qps_id, st_id = op["qps_id"], op["station_id"]
    videos = await col_vids.find({"qps_id": qps_id, "station_id": st_id}).to_list(100)
    return [{"id": str(v["_id"]), "wes_number": v.get("wes_number", "N/A"), "description": v.get("description", "")} for v in videos]


# ==================== VIDEO & STEPS ====================

@app.get("/videos/flagged")
async def get_flagged_videos(current_user: dict = Depends(get_current_user)):
    """Returns videos that are flagged for correction (rejected by auditor or is_corrected)"""
    videos_col = get_videos_collection()
    # For now, let's return videos with is_corrected=True or review_status='rejected'
    flagged = await videos_col.find({
        "$or": [{"is_corrected": True}, {"review_status": "rejected"}]
    }).to_list(1000)
    return [{
        "id": str(v["_id"]),
        "wes_number": v.get("wes_number", "N/A"),
        "station_number": v.get("station_number", "N/A"),
        "description": v.get("description", "Needs correction"),
        "uploaded_at": serialize_doc(v.get("uploaded_at")),
        "review_status": v.get("review_status")
    } for v in flagged]

@app.get("/videos/{video_id}/full")
async def get_video_full(video_id: str, current_user: dict = Depends(get_current_user)):
    v = await get_videos_collection().find_one({"_id": ObjectId(video_id) if ObjectId.is_valid(video_id) else video_id})
    if not v: raise HTTPException(404, "Video not found")
    steps = await get_video_steps_collection().find({"video_id": v["_id"]}).sort("step_number", 1).to_list(1000)
    return { **serialize_doc(v), "steps": [serialize_doc(s) for s in steps] }

@app.get("/videos/{video_id}")
async def get_video_details(video_id: str, current_user: dict = Depends(get_current_user)):
    return await get_video_full(video_id, current_user)

@app.put("/steps/{step_id}/edit")
async def edit_step(step_id: str, edit_data: StepEdit, current_user: dict = Depends(require_production)):
    col = get_video_steps_collection()
    step = await col.find_one({"_id": ObjectId(step_id)})
    if not step: raise HTTPException(404, "Step not found")
    await col.update_one({"_id": ObjectId(step_id)}, {"$set": {"what.en": edit_data.what, "how.en": edit_data.how, "why.en": edit_data.why}})
    return { "status": "ok" }

@app.post("/translate", response_model=TranslateResponse)
async def translate_text(request: TranslateRequest, current_user: dict = Depends(get_current_user)):
    try:
        from deep_translator import GoogleTranslator
        translator = GoogleTranslator(source='auto', target=request.target_language)
        translated = translator.translate(request.text)
        return TranslateResponse(translated_text=translated)
    except Exception as e:
        logger.error(f"Translation error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/process-video")
async def process_video():
    # Placeholder to prevent 404
    raise HTTPException(status_code=501, detail="Video processing logic migration in progress.")


# ==================== ADMIN & OPERATORS ====================

@app.get("/admin/operators")
async def list_all_operators(current_user: dict = Depends(get_current_user)):
    ops = await get_operators_collection().find({}).to_list(1000)
    return [{
        "id": str(o["_id"]),
        "user_id": str(o.get("user_id", o["_id"])),
        "qps_id": o.get("qps_id", "QPS-N/A"),
        "name": o.get("operator_name", o.get("name", "Unknown")),
        "email": o.get("email", "n/a"),
        "active": o.get("status") == "active" or o.get("active", True)
    } for o in ops]

# ==================== HTML SERVING ====================

@app.get("/")
async def root(): return FileResponse(os.path.join(FRONTEND_DIR, "login.html"))

@app.get("/login")
async def login_page(): return FileResponse(os.path.join(FRONTEND_DIR, "login.html"))

@app.get("/register")
async def register_page(): return FileResponse(os.path.join(FRONTEND_DIR, "register.html"))

@app.get("/cme.html")
async def cme_page(): return FileResponse(os.path.join(FRONTEND_DIR, "cme.html"))

@app.get("/production.html")
async def prod_page(): return FileResponse(os.path.join(FRONTEND_DIR, "production.html"))

@app.get("/auditor.html")
async def audit_page(): return FileResponse(os.path.join(FRONTEND_DIR, "auditor.html"))

@app.get("/user.html")
async def user_page(): return FileResponse(os.path.join(FRONTEND_DIR, "user.html"))

@app.get("/apqp.html")
async def apqp_page(): return FileResponse(os.path.join(FRONTEND_DIR, "apqp.html"))

# ==================== APQP MASTER WORKBOOK API ====================

@app.get("/apqp/stations")
async def get_apqp_stations(current_user: dict = Depends(get_current_user)):
    db = get_database()
    cursor = db.wes_master.aggregate([
        {"$group": {"_id": "$Station", "Station_Name": {"$first": "$Station_Name"}}},
        {"$sort": {"_id": 1}}
    ])
    stations = await cursor.to_list(100)
    return [{"id": s["_id"], "station_number": s["_id"], "station_name": s.get("Station_Name", "")} for s in stations]

@app.get("/apqp/wes/{station}")
async def get_apqp_wes_for_station(station: str, operator: Optional[str] = Query(None), language: Optional[str] = Query(None), current_user: dict = Depends(get_current_user)):
    db = get_database()
    query = {"Station": station}
    if operator: query["QPS_No"] = operator
    if language: query["Language"] = language
    
    records = await db.wes_master.find(query).sort("WES_No", 1).to_list(1000)
    return [{
        "WES_No": r.get("WES_No"), "Station": r.get("Station"), "Station_Name": r.get("Station_Name"), 
        "QPS_No": r.get("QPS_No"), "Language": r.get("Language"), "Tool": r.get("Tool"), 
        "Torque_Nm": r.get("Torque_Nm"), "Num_Steps": r.get("Num_Steps")
    } for r in records]

@app.get("/apqp/steps/{wes_no}")
async def get_apqp_steps(wes_no: str, current_user: dict = Depends(get_current_user)):
    db = get_database()
    records = await db.gspas_elements.find({"WES_No": wes_no}).sort("Step", 1).to_list(1000)
    return [{
        "GSPAS_No": r.get("GSPAS_No"), "WES_No": r.get("WES_No"), "Step": r.get("Step"),
        "Description": r.get("Description"), "Tool": r.get("Tool"), "Duration_Sec": r.get("Duration_Sec")
    } for r in records]

@app.get("/apqp/failure-modes/{gspas_no}")
async def get_apqp_failure_modes(gspas_no: str, current_user: dict = Depends(get_current_user)):
    db = get_database()
    records = await db.pfmea.find({"GSPAS_No": gspas_no}).sort("RPN", -1).to_list(1000)
    return [{
        "PFMEA_ID": r.get("PFMEA_ID"), "Failure_Mode": r.get("Failure_Mode"), "Effect": r.get("Effect"),
        "Severity": r.get("Severity"), "RPN": r.get("RPN"), "SC": r.get("SC")
    } for r in records]

@app.get("/apqp/failure-modes-by-step")
async def get_apqp_failure_modes_by_step(station_id: str, step: str, current_user: dict = Depends(get_current_user)):
    db = get_database()
    st = await db.stations.find_one({"_id": ObjectId(station_id) if ObjectId.is_valid(station_id) else station_id})
    if not st: return []
    st_num = st.get("station_number", "")
    
    gspas_records = await db.gspas_elements.find({"Station": st_num}).to_list(100)
    matched_gspas = None
    for r in gspas_records:
        if str(r.get("Step")) == str(step) or f"{r.get('Step')}" == f"{float(step):g}" if step.replace('.','',1).isdigit() else False:
            matched_gspas = r.get("GSPAS_No")
            break
            
    if not matched_gspas: return []
    records = await db.pfmea.find({"GSPAS_No": matched_gspas}).sort("RPN", -1).to_list(1000)
    
    seen = set()
    deduped = []
    for r in records:
        f_mode = str(r.get("Failure_Mode", "")).strip()
        if f_mode and f_mode not in seen:
            seen.add(f_mode)
            deduped.append({
                "PFMEA_ID": r.get("PFMEA_ID"), "Failure_Mode": f_mode, "Effect": r.get("Effect"),
                "Severity": r.get("Severity"), "RPN": r.get("RPN"), "SC": r.get("SC")
            })
        if len(deduped) >= 7: break
    return deduped

@app.get("/apqp/controls/{pfmea_id}")
async def get_apqp_controls(pfmea_id: str, current_user: dict = Depends(get_current_user)):
    db = get_database()
    records = await db.control_plan.find({"PFMEA_ID": pfmea_id}).to_list(1000)
    seen = set()
    deduped = []
    for r in records:
        charact = str(r.get("Characteristic", "")).strip() + " | " + str(r.get("Specification", "")).strip()
        if charact not in seen:
            seen.add(charact)
            deduped.append({
                "Characteristic": r.get("Characteristic"), "Specification": r.get("Specification"), 
                "Method": r.get("Method"), "Device": r.get("Device"), "Frequency": r.get("Frequency"), 
                "Sample_Size": r.get("Sample_Size"), "Reaction": r.get("Reaction"), 
                "Responsibility": r.get("Responsibility"), "Effectiveness": r.get("Effectiveness")
            })
        if len(deduped) >= 8: break
    return deduped

# ==================== PFMEA & CONTROL PLAN BUILDER AI ====================

@app.post("/apqp/builder/suggest-failure-modes")
async def suggest_failure_modes(req: FailureModeSuggestionRequest, current_user: dict = Depends(get_current_user)):
    col = get_ai_suggestions_collection()
    context_key = req.element_text.strip().lower()
    history = await col.find({"context_key": context_key, "type": "failure_modes"}).to_list(100)
    existing_fms = []
    for h in history:
        for s in h.get("suggestions", []):
            existing_fms.append(s.get("failure_mode"))

    if not req.refresh and history:
        merged = []
        seen = set()
        for h in history:
            for s in h.get("suggestions", []):
                if s["failure_mode"] not in seen:
                    merged.append(s); seen.add(s["failure_mode"])
        return {"suggestions": merged}

    avoid_clause = f"\nDO NOT repeat any of these previously suggested failure modes: {', '.join(existing_fms)}" if existing_fms else ""
    prompt = f"""
    You are a Manufacturing Quality Engineer specializing in PFMEA.
    Given the following manufacturing process element, suggest potential FAILURE MODES and their EFFECTS.
    Element: {req.element_text}
    Station: {req.station_name}
    Process Info: {req.process_description}
    Tools: {", ".join(req.tools) if req.tools else "Manual"}
    {avoid_clause}
    Return a JSON object with a list of objects under "suggestions".
    Each object should have "failure_mode" and "effect".
    Return ONLY valid JSON.
    """
    try:
        model = genai.GenerativeModel('gemini-2.0-flash') # Updated to a widely available flash model
        response = await model.generate_content_async(prompt, generation_config=genai.GenerationConfig(response_mime_type="application/json"))
        data = json.loads(response.text)
        await col.insert_one({"context_key": context_key, "type": "failure_modes", "suggestions": data.get("suggestions", []), "created_at": datetime.utcnow()})
        return data
    except Exception as e:
        logger.error(f"Suggest FM Error: {e}")
        return {"suggestions": []}

@app.post("/apqp/builder/suggest-causes")
async def suggest_causes(req: CauseSuggestionRequest, current_user: dict = Depends(get_current_user)):
    col = get_ai_suggestions_collection()
    context_key = f"{req.element_text.strip().lower()}|FM:{req.failure_mode.strip().lower()}"
    history = await col.find({"context_key": context_key, "type": "causes"}).to_list(100)
    existing_causes = []
    for h in history:
        for s in h.get("suggestions", []): existing_causes.append(s.get("cause"))

    if not req.refresh and history:
        merged = []
        seen = set()
        for h in history:
            for s in h.get("suggestions", []):
                if s["cause"] not in seen: merged.append(s); seen.add(s["cause"])
        return {"suggestions": merged}

    avoid_clause = f"\nDO NOT repeat these previously suggested causes: {', '.join(existing_causes)}" if existing_causes else ""
    prompt = f"""
    For the following failure mode during a manufacturing element, suggest potential root CAUSES and their CATEGORY (Man, Machine, Material, Method).
    Element: {req.element_text}
    Failure Mode: {req.failure_mode}
    {avoid_clause}
    Return a JSON object with a list under "suggestions".
    Each object should have "cause" and "category".
    Return ONLY valid JSON.
    """
    try:
        model = genai.GenerativeModel('gemini-2.0-flash')
        response = await model.generate_content_async(prompt, generation_config=genai.GenerationConfig(response_mime_type="application/json"))
        data = json.loads(response.text)
        await col.insert_one({"context_key": context_key, "type": "causes", "suggestions": data.get("suggestions", []), "created_at": datetime.utcnow()})
        return data
    except Exception as e:
        logger.error(f"Suggest Causes Error: {e}")
        return {"suggestions": []}

@app.post("/apqp/builder/suggest-controls")
async def suggest_controls(req: ControlSuggestionRequest, current_user: dict = Depends(get_current_user)):
    col = get_ai_suggestions_collection()
    context_key = f"{req.element_text.strip().lower()}|FM:{req.failure_mode.strip().lower()}|CAUSE:{req.cause.strip().lower()}"
    history = await col.find({"context_key": context_key, "type": "controls"}).to_list(100)
    existing_p, existing_d = [], []
    for h in history:
        for s in h.get("prevention", []): existing_p.append(s)
        for s in h.get("detection", []): existing_d.append(s)

    if not req.refresh and history:
        return {"prevention": list(set(existing_p)), "detection": list(set(existing_d))}

    avoid_clause = f"\nSTRICTLY DIFFERENT CONTROL PLANS. DO NOT use these previously suggested prevention/detection methods: {', '.join(existing_p + existing_d)}" if (existing_p or existing_d) else ""
    prompt = f"""
    For the following root cause and failure mode in a manufacturing element, suggest potential PREVENTION and DETECTION controls.
    Element: {req.element_text}; Failure Mode: {req.failure_mode}; Cause: {req.cause}
    {avoid_clause}
    Return a JSON object with two lists: "prevention" and "detection".
    Provide 3-5 high-quality engineering control methods for each.
    Return ONLY valid JSON.
    """
    try:
        model = genai.GenerativeModel('gemini-2.0-flash')
        response = await model.generate_content_async(prompt, generation_config=genai.GenerationConfig(response_mime_type="application/json"))
        data = json.loads(response.text)
        await col.insert_one({"context_key": context_key, "type": "controls", "prevention": data.get("prevention", []), "detection": data.get("detection", []), "created_at": datetime.utcnow()})
        return data
    except Exception as e:
        logger.error(f"Suggest Controls Error: {e}")
        return {"prevention": [], "detection": []}

@app.post("/apqp/builder/save")
async def save_pfmea(req: PFMEABuilderSaveRequest, current_user: dict = Depends(get_current_user)):
    pfmea_col = get_pfmea_details_collection()
    cp_col = get_control_plan_details_collection()
    try:
        for row in req.rows:
            pfmea_doc = { "element_id": req.element_id, "wes_number": req.wes_number, "failure_mode": row.failure_mode, "effect": row.effect, "cause": row.cause, "severity": row.severity, "occurrence": row.occurrence, "detection": row.detection_rating, "rpn": row.rpn, "created_at": datetime.utcnow() }
            res = await pfmea_col.insert_one(pfmea_doc)
            pfmea_id = str(res.inserted_id)
            cp_doc = { "pfmea_id": pfmea_id, "element_id": req.element_id, "wes_number": req.wes_number, "prevention": row.prevention, "detection": row.detection, "created_at": datetime.utcnow() }
            await cp_col.insert_one(cp_doc)
        return {"status": "success", "message": "PFMEA and Control Plan saved."}
    except Exception as e:
        logger.error(f"Save PFMEA Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# Static files and root fallback for CSS/JS/Images
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")
# Final catch-all for any other static files in the frontend dir (style.css, images, etc.)
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")

if __name__ == "__main__":
    import uvicorn
    # Initial seeding if needed
    import asyncio
    asyncio.run(init_db())
    uvicorn.run("main:app", host="0.0.0.0", port=8006, reload=True)
