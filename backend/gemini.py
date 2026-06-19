import uuid
from models import WESNumberUpdate, WESNumberResponse, VideoByWESResponse, UpdateStepsRequest
from fastapi import FastAPI, File, UploadFile, HTTPException, Depends, Header, Form
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
import os
import tempfile
import subprocess
import re
import shutil
import json
import time
from typing import List, Dict, Optional
from pydantic import BaseModel
import logging
# from langchain_groq import ChatGroq
# from langchain_core.runnables import RunnablePassthrough
# from langchain_core.output_parsers import StrOutputParser
# from langchain_core.prompts import ChatPromptTemplate
# from langchain_text_splitters import CharacterTextSplitter
# from langchain_community.vectorstores import FAISS
# from langchain_huggingface import HuggingFaceEmbeddings
from dotenv import load_dotenv
from deep_translator import GoogleTranslator
from datetime import datetime
from bson import ObjectId
import bcrypt
import asyncio

# --- VERTEX AI SDK ---
import vertexai
from vertexai.generative_models import GenerativeModel, Part, GenerationConfig
from google.cloud import storage as gcs_storage


# Import our new modules
from database import (
    init_db, get_users_collection, get_videos_collection,
    get_video_steps_collection, get_edit_logs_collection,
    get_comments_collection, get_user_progress_collection, serialize_doc,
    get_stations_collection, get_operators_collection, get_gspas_collection,
    get_elements_collection, get_station_element_map_collection,
    get_sessions_collection, get_operator_assignments_collection
)
from auth import create_session, get_current_user, hash_password, verify_password
from models import (
    UserCreate, UserLogin, UserResponse, StepEdit, StepEditResponse,
    CommentCreate, CommentResponse, ProgressUpdate, ProgressResponse,
    VideoResponse, EditLogResponse,
    FailureModeSuggestionRequest, CauseSuggestionRequest, ControlSuggestionRequest, PFMEABuilderSaveRequest,
    ApprovalQueueSubmit, ApprovalDecision, ChangeRequest, OperatorTask, WESVersionHistory,
    AssignGspasBody, AssignElementsBody, MoveElementBody, ReorderBody
)

# Load environment variables
load_dotenv()

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- Vertex AI Configuration ---
# Trigger uvicorn reload to load updated .env with gemini-2.5-flash model
PROJECT_ID    = os.getenv("PROJECT_ID", "supple-apricot-499604-n8")
LOCATION      = os.getenv("LOCATION", "us-central1")
GCS_BUCKET    = os.getenv("GCS_BUCKET_NAME", "jlr-video-uploads-supple-apricot-499604-n8")
GEMINI_MODEL  = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

try:
    vertexai.init(project=PROJECT_ID, location=LOCATION)
    _gcs_client = gcs_storage.Client(project=PROJECT_ID)
    # Ensure the GCS bucket exists
    try:
        _gcs_bucket = _gcs_client.get_bucket(GCS_BUCKET)
    except Exception:
        _gcs_bucket = _gcs_client.create_bucket(GCS_BUCKET, location=LOCATION)
    logger.info(f"Vertex AI initialized: project={PROJECT_ID}, location={LOCATION}, bucket={GCS_BUCKET}")
except Exception as _va_err:
    _gcs_client = None
    _gcs_bucket = None
    logger.error(f"CRITICAL: Vertex AI/GCS init failed: {_va_err}")
    logger.error("Run 'gcloud auth application-default login' to authenticate.")


def _gcs_upload_video(local_path: str, blob_name: str) -> str:
    """Upload a local video file to GCS and return the gs:// URI."""
    if _gcs_bucket is None:
        raise RuntimeError(
            "Google Cloud Storage is not initialized. "
            "Please run: gcloud auth application-default login --project supple-apricot-499604-n8"
        )
    blob = _gcs_bucket.blob(blob_name)
    # Configure chunk size to 5MB (must be multiple of 256KB) for resiliency on slow connections
    blob.chunk_size = 5 * 1024 * 1024
    # Set timeout to 600s (10 minutes) instead of default 120s
    blob.upload_from_filename(local_path, content_type="video/mp4", timeout=600)
    uri = f"gs://{GCS_BUCKET}/{blob_name}"
    logger.info(f"Uploaded video to GCS: {uri}")
    return uri


def _gcs_delete_blob(blob_name: str):
    """Delete a blob from GCS, ignoring errors if it no longer exists."""
    if _gcs_bucket is None:
        return
    try:
        blob = _gcs_bucket.blob(blob_name)
        blob.delete()
        logger.info(f"Deleted GCS blob: {blob_name}")
    except Exception as e:
        logger.warning(f"Could not delete GCS blob {blob_name}: {e}")

def _parse_json_response(text: str) -> dict:
    """Robustly parse a JSON response from Gemini, handling potential markdown fences and empty responses."""
    if not text or not text.strip():
        raise ValueError("Empty response received from Vertex AI model.")
    
    cleaned = text.strip()
    # Remove markdown code block wrappers if present (e.g. ```json ... ``` or ``` ... ```)
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
        
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse JSON response. Raw text: {repr(text)}")
        raise ValueError(f"Invalid JSON returned by Vertex AI: {e}. Raw response: {cleaned}")

def get_ffmpeg_path():
    possible_paths = [
        r"C:\Users\Avina\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-8.0.1-full_build\bin\ffmpeg.exe",
        shutil.which("ffmpeg"),
    ]
    for path in possible_paths:
        if path and os.path.exists(path):
            return path
    raise RuntimeError("FFmpeg not found. Please install FFmpeg")

app = FastAPI(title="Video Step Splitter with Authentication")

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static files
static_dir = os.path.join(os.path.dirname(__file__), "..", "frontend")
# We'll keep /static for specific assets, but also mount root-level static for relative paths in HTML
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request as StarletteRequest

class DebugAssignMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: StarletteRequest, call_next):
        if "assign-gspas" in str(request.url.path):
            print(f"\n[DEBUG-ASSIGN] {request.method} {request.url}")
        response = await call_next(request)
        if "assign-gspas" in str(request.url.path):
            print(f"[DEBUG-ASSIGN] => {response.status_code} for {request.method} {request.url.path}")
        return response

app.add_middleware(DebugAssignMiddleware)
app.mount("/static", StaticFiles(directory=static_dir), name="static")

uploads_dir = os.path.join(os.path.dirname(__file__), "..", "frontend", "uploads")
os.makedirs(uploads_dir, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=uploads_dir), name="uploads")

# Add a mount for individual files at the root level if they aren't routes
# This is handled by mounting StaticFiles at the end, but for now we can rely on the existing mounts
# Actually, the most robust way is to serve the whole frontend dir at / except for our routes.

# ==================== SUPPORTED LANGUAGES ====================
SUPPORTED_LANGUAGES = ['en', 'hi', 'mr', 'sk', 'ta', 'te']

# ==================== BATCH TRANSLATION HELPER ====================
# We keep this for translating the main transcript and custom queries
async def batch_translate_text(text: str, source_lang: str, target_langs: List[str]) -> Dict[str, str]:
    translations = {source_lang: text}

    # BUG 5 FIX: Chunk text to avoid the 5,000 character limit of Google Translate
    def chunk_text(raw_text, limit=4500):
        paragraphs = raw_text.split('\n')
        chunks, current = [], ""
        for p in paragraphs:
            if len(current) + len(p) < limit:
                current += p + "\n"
            else:
                if current: chunks.append(current.strip())
                # Fallback if a single paragraph is somehow massive
                if len(p) >= limit:
                    for i in range(0, len(p), limit): chunks.append(p[i:i+limit])
                    current = ""
                else:
                    current = p + "\n"
        if current: chunks.append(current.strip())
        return chunks

    text_chunks = chunk_text(text)

    async def translate_single_lang(target_lang):
        if target_lang == source_lang:
            return target_lang, text
        try:
            translator = GoogleTranslator(source=source_lang, target=target_lang)
            translated_full = []
            for chunk in text_chunks:
                if chunk.strip():
                    translated_chunk = await asyncio.to_thread(translator.translate, chunk)
                    translated_full.append(translated_chunk)
            return target_lang, "\n".join(translated_full)
        except Exception as e:
            logger.error(f"Translation error for {target_lang}: {str(e)}")
            return target_lang, text

    tasks = [translate_single_lang(lang) for lang in target_langs if lang != source_lang]
    results = await asyncio.gather(*tasks)
    for lang, trans_text in results:
        translations[lang] = trans_text
    return translations


async def batch_translate_transcript(transcript: str, source_lang: str) -> Dict[str, str]:
    target_langs = [lang for lang in SUPPORTED_LANGUAGES if lang != source_lang]
    return await batch_translate_text(transcript, source_lang, target_langs)

def generate_wes_number():
    import time
    date_part = datetime.utcnow().strftime('%Y%m%d')
    timestamp_ms = int(time.time() * 1000) % 10000
    sequence = (timestamp_ms // 100) + 1  
    return f"{date_part}-{sequence:02d}"

class Step(BaseModel):
    number: int
    start_time: float
    end_time: float
    text: str
    title: str
    segment_video_path: str
    thumbnail_path: str

class ProcessingResult(BaseModel):
    video_path: Optional[str] = None
    vtt_path: Optional[str] = None
    steps: Optional[List[Step]] = None
    transcript: Optional[str] = None
    video_id: Optional[str] = None
    detected_language: Optional[str] = None
    status: str = "success" # 'success' or 'warning'
    relevance_score: Optional[float] = 10.0
    warning_message: Optional[str] = None

class QARequest(BaseModel):
    transcript: str
    question: str

class QAResponse(BaseModel):
    answer: str

class StepEdit(BaseModel):
    lang: str = "en"   # H3 FIX: language key being edited (e.g. 'en', 'hi', 'mr')
    what: str
    how: str
    why: str

class StepEditResponse(BaseModel):
    step_id: str
    lang: str
    what: str
    how: str
    why: str

class TranslateRequest(BaseModel):
    text: str
    target_language: str

class TranslateResponse(BaseModel):
    translated_text: str

class gspasAIImportResult(BaseModel):
    gspas_id: str
    gspas_number: str
    process_title: str
    element_count: int
    stats: Dict[str, int]
    message: str


def get_video_duration(video_path: str) -> Optional[float]:
    ffmpeg_path = get_ffmpeg_path()
    ffprobe_dir = os.path.dirname(ffmpeg_path)
    ffprobe = os.path.join(ffprobe_dir, "ffprobe.exe" if os.name == "nt" else "ffprobe")
    if not os.path.exists(ffprobe):
        ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        logger.error("ffprobe not found")
        return None
    cmd = [
        ffprobe, "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        video_path
    ]
    try:
        result = subprocess.check_output(cmd, stderr=subprocess.DEVNULL).decode().strip()
        return float(result)
    except Exception as e:
        logger.error(f"ffprobe failed: {e}")
        return None

def trim_video_segment(input_path: str, output_path: str, start_time: float, end_time: float):
    duration = end_time - start_time
    ffmpeg_path = get_ffmpeg_path()
    cmd = [
        ffmpeg_path, "-ss", str(start_time), "-i", input_path, "-t", str(duration),
        "-c:v", "libx264", "-c:a", "aac", "-strict", "experimental",
        output_path, "-y"
    ]
    subprocess.run(cmd, check=True)
    logger.info(f"Segment saved to {output_path}")

def generate_thumbnail(video_path: str, thumbnail_path: str, time: float):
    ffmpeg_path = get_ffmpeg_path()
    cmd = [
        ffmpeg_path, "-ss", str(time), "-i", video_path,
        "-vframes", "1", "-q:v", "2",
        "-pix_fmt", "yuvj420p", "-strict", "unofficial", # <-- FIX FOR FFMPEG 8.0 ERROR
        thumbnail_path, "-y"
    ]
    subprocess.run(cmd, check=True)
    logger.info(f"Thumbnail saved to {thumbnail_path}")

def convert_mmss_to_seconds(value: float) -> float:
    """Convert M.SS or MM.SS format to total seconds. E.g. 1.45 ? 105.0"""
    minutes = int(value)
    seconds = round((value - minutes) * 100)
    return float(minutes * 60 + seconds)

def normalize_timestamps(steps_data: list, real_video_duration: float) -> list:
    """Auto-detect if Gemini returned M.SS format and convert to real seconds."""
    if not steps_data:
        return steps_data
    
    max_end = max(s.get("end_time", 0) for s in steps_data)
    
    # If max timestamp already covers a reasonable portion of the video, it's in seconds
    if max_end > real_video_duration * 0.5:
        logger.info(f"Timestamps appear to be in seconds (max={max_end:.1f}, duration={real_video_duration:.1f})")
        return steps_data
    
    # Try M.SS interpretation
    max_end_converted = convert_mmss_to_seconds(max_end)
    if max_end_converted > real_video_duration * 0.3:
        logger.info(f"Detected M.SS timestamp format (max raw={max_end}, converted={max_end_converted:.1f}s, duration={real_video_duration:.1f}s). Converting all timestamps.")
        for step in steps_data:
            step["start_time"] = convert_mmss_to_seconds(step.get("start_time", 0.0))
            step["end_time"] = convert_mmss_to_seconds(step.get("end_time", 0.0))
        return steps_data
    
    # Fallback: timestamps are just very small for some reason, leave as-is
    logger.warning(f"Timestamps are ambiguous (max={max_end}, duration={real_video_duration}). Leaving as-is.")
    return steps_data

def generate_vtt_from_steps(steps_data: List[Dict], vtt_path: str):
    logger.info(f"Generating VTT file from Gemini steps at {vtt_path}")
    with open(vtt_path, "w", encoding="utf-8") as f:
        f.write("WEBVTT\n\n")
        for i, step in enumerate(steps_data, 1):
            start = step.get("start_time", 0.0)
            end = step.get("end_time", 0.0)
            text = step.get("how", {}).get("en", "Processing...")
            start_str = f"{int(start//3600):02d}:{int((start%3600)//60):02d}:{start%60:06.3f}"
            end_str = f"{int(end//3600):02d}:{int((end%3600)//60):02d}:{end%60:06.3f}"
            f.write(f"{i}\n{start_str} --> {end_str}\n{text}\n\n")

# ==================== STARTUP EVENT ====================
@app.on_event("startup")
async def startup_event():
    await init_db()
    logger.info(" Application started successfully with Gemini")

# ==================== AUTH ENDPOINTS ====================
@app.post("/register", response_model=UserResponse)
async def register(user_data: UserCreate):
    users = get_users_collection()
    existing = await users.find_one({"username": user_data.username})
    if existing:
        raise HTTPException(status_code=400, detail="Username already exists")
    if user_data.role not in ["creator", "approver", "user", "auditor", "admin"]:
        raise HTTPException(status_code=400, detail="Invalid role")
    hashed_pw = await hash_password(user_data.password)
    user_doc = {
        "username": user_data.username, "password_hash": hashed_pw, 
        "role": user_data.role, "full_name": user_data.full_name, "created_at": datetime.utcnow()
    }
    result = await users.insert_one(user_doc)
    return UserResponse(id=str(result.inserted_id), username=user_data.username, role=user_data.role, full_name=user_data.full_name)

@app.post("/login")
async def login(credentials: UserLogin):
    users = get_users_collection()
    user = await users.find_one({"username": credentials.username})
    if not user or not await verify_password(credentials.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = await create_session(str(user["_id"]), user["username"], user["role"])
    return {
        "token": token,
        "user": {
            "id":          str(user["_id"]),
            "username":    user["username"],
            "role":        user["role"],
            "full_name":   user.get("full_name", ""),
            "is_operator": bool(user.get("is_operator", False)),
        }
    }

@app.get("/me", response_model=UserResponse)
async def get_me(current_user: dict = Depends(get_current_user)):
    user = await get_users_collection().find_one({"_id": ObjectId(current_user["user_id"])})
    return UserResponse(id=str(user["_id"]), username=user["username"], role=user["role"], full_name=user.get("full_name", ""))

@app.post("/logout")
async def logout(current_user: dict = Depends(get_current_user)):
    await get_sessions_collection().delete_many({"user_id": current_user["user_id"]})
    return {"message": "Logged out successfully"}

# ==================== VIDEO PROCESSING WITH GEMINI ====================
@app.post("/process-video", response_model=ProcessingResult)
async def process_video(
    file: UploadFile = File(...), 
    station_id: str = Form(...),
    qps_id: Optional[str] = Form(None),
    wes_number: Optional[str] = Form(None),
    wes_description: Optional[str] = Form(None),
    gspas_id: Optional[str] = Form(None),
    force_proceed: bool = Form(False),             # NEW: Support relevance warning override
    current_user: dict = Depends(get_current_user)
):
    if current_user["role"] != "creator":
        raise HTTPException(status_code=403, detail="Only creators can process videos")
    
    logger.info(f"Received video upload: {file.filename}")
    
    stations_col = get_stations_collection()
    try:
        station = await stations_col.find_one({"_id": ObjectId(station_id)})
    except:
        raise HTTPException(status_code=400, detail="Invalid station_id format")
        
    if not station: raise HTTPException(status_code=404, detail="Station not found")
    
    operators_col = get_operators_collection()
    operator = None
    if qps_id:
        operator = await operators_col.find_one({"qps_id": qps_id, "station_id": station_id})
        if not operator:
            res = await operators_col.insert_one({"qps_id": qps_id, "station_id": station_id, "station_number": station.get("station_number", ""), "name": f"Operator {qps_id}", "status": "Active", "created_at": datetime.utcnow()})
            operator = await operators_col.find_one({"_id": res.inserted_id})


    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            video_path = os.path.join(temp_dir, "video.mp4")
            vtt_path = os.path.join(temp_dir, "subtitles.vtt")
            
            # BUG 6b FIX: Stream upload in chunks to avoid RAM spikes with large files
            with open(video_path, "wb") as f:
                while chunk := await file.read(1024 * 1024):  # 1MB chunks
                    f.write(chunk)
            
            # --- gspas CONTEXT (if gspas_id supplied) ---
            gspas_elements = []
            gspas_fmea_map = {}        # elem_no ? [effects]
            gspas_tools_map = {}       # elem_no ? [tools]
            gspas_parts_map = {}       # elem_no ? [parts]
            gspas_cp_map = {}          # elem_no ? [controls]
            if gspas_id and ObjectId.is_valid(gspas_id):
                from database import get_database as _gba
                _db = _gba()
                _elems = await _db.gspas_elements_v2.find({"gspas_id": gspas_id}).sort("sort_no", 1).to_list(200)
                gspas_elements = [serialize_doc(e) for e in _elems]
                # Build enrichment maps
                # Auto-allocate QPS if unassigned or explicitly requested
                if gspas_id and station_id and operator:
                    # Find or upsert map
                    await _db.gspas_station_map.update_one(
                        {"gspas_id": gspas_id, "station_id": station_id},
                        {
                            "$set": {
                                "operator_id": str(operator["_id"]),
                                "updated_at": datetime.utcnow(),
                                "status": "active"
                            },
                            "$setOnInsert": {
                                "created_at": datetime.utcnow(),
                                "version": 1,
                                "sequence": 1
                            }
                        },
                        upsert=True
                    )
                
                for e in _elems:
                    en = e.get("elem_no")
                    if not en: continue
                    # FMEA effects
                    fm = await _db.gspas_fmea.find({"gspas_id": gspas_id, "elem_no": en}).to_list(10)
                    if fm:
                        effects = []
                        for row in fm:
                            if isinstance(row.get("effects"), list): effects.extend(row["effects"])
                            elif row.get("effects"): effects.append(row["effects"])
                        gspas_fmea_map[en] = (" ".join(effects))[:400]
                    # Tools
                    tl = await _db.gspas_tools.find({"gspas_id": gspas_id, "elem_no": en}).to_list(10)
                    gspas_tools_map[en] = [{"tool_name": t.get("tool_name",""), "nominal_nm": t.get("nominal_nm",""), "qty": t.get("qty","")} for t in tl]
                    # Parts
                    pt = await _db.gspas_parts.find({"gspas_id": gspas_id, "elem_no": en}).to_list(10)
                    gspas_parts_map[en] = [{"part_name": p.get("part_name",""), "part_number": p.get("part_number",""), "qty": p.get("qty","")} for p in pt]
                    # Controls
                    cp = await _db.gspas_control_plan.find({"gspas_id": gspas_id, "elem_no": en}).to_list(5)
                    gspas_cp_map[en] = [{"characteristic": c.get("characteristic",""), "tolerance": c.get("tolerance",""), "freq": c.get("frequency","")} for c in cp]
                logger.info(f"gspas context loaded: {len(gspas_elements)} elements for gspas_id={gspas_id}")

            # --- VERTEX AI / GCS PROCESSING ---
            logger.info("Uploading video to GCS for Vertex AI processing...")
            _gcs_blob_name = f"videos/{uuid.uuid4().hex}_{os.path.basename(video_path)}"
            # Run GCS upload in a thread to avoid blocking the event loop
            gcs_uri = await asyncio.to_thread(_gcs_upload_video, video_path, _gcs_blob_name)
            video_part = Part.from_uri(uri=gcs_uri, mime_type="video/mp4")

            try:
                _vx_model = GenerativeModel(GEMINI_MODEL)

                # Build prompts
                gspas_elem_ctx = ""
                if gspas_elements:
                    ctx_lines = [f"  {e['elem_no']}: {e.get('elem_text','')}" for e in gspas_elements]
                    gspas_elem_ctx = "\n".join(ctx_lines)

                relevance_prompt = f"""
                You are a manufacturing quality auditor. Your task is to perform a quick sanity check.
                Does this video show the manufacturing assembly process described in these GSPAS elements?
                
                GSPAS ELEMENTS:
                {gspas_elem_ctx}
                
                OUTPUT:
                Respond in JSON format with:
                {{
                  "relevance_score": (0 to 10),
                  "warning_message": "Describe mismatch if score < 7, else null"
                }}
                """

                extraction_lines = []
                for e in gspas_elements:
                    en = e['elem_no']
                    text = e.get('elem_text','')[:120]
                    fmea = gspas_fmea_map.get(en, "")
                    extraction_lines.append(f"  {en}: {text} (GSPAS BASIS: {fmea})")

                if gspas_elements:
                    extraction_instruction = f"""
                You are a world-class Industrial Engineer. Break down this video into EXACTLY {len(gspas_elements)} steps.
                Each step [i] in your JSON MUST correspond to GSPAS Element [i] below.

                GSPAS REFERENCE:
                {chr(10).join(extraction_lines)}

                FOR EACH STEP:
                1. Extract "how": Direct instruction on the physical actions seen in the video for this element.
                2. Extract "why": Engineering reason (Combine GSPAS BASIS with any visual quality/safety observations you see).
                    """
                else:
                    extraction_instruction = """
                You are a world-class Industrial Engineer. Break down this video into logical assembly steps (typically 4 to 10 steps depending on the complexity of the assembly process shown in the video).

                FOR EACH STEP:
                1. Extract "how": Direct instruction on the physical actions seen in the video.
                2. Extract "why": Engineering reason for this action (explain safety or quality rationale).
                    """

                extraction_prompt = f"""
                {extraction_instruction}

                3. Generate "ai_pfmea": Identify 1-2 potential failure modes for the observed actions.
                4. Generate "ai_control_plan": Identify 1-2 controls (Characteristic, Tolerance, Method).

                TONE: Imperative moody ("Grip", "Align").

                OUTPUT JSON SCHEMA (English only for now):
                {{
                  "full_transcript_english": "...",
                  "steps": [
                    {{
                      "step_number": 1,
                      "start_time": 0.0,
                      "end_time": 5.0,
                      "what": "Step description/title",
                      "how": "How instructions...",
                      "why": "Why reason...",
                      "ai_pfmea": [{{ "failure_mode": "...", "effect": "...", "cause": "...", "severity": 8 }}],
                      "ai_control_plan": [{{ "characteristic": "...", "tolerance": "...", "method": "..." }}]
                    }}
                  ]
                }}
                """

                # ── STAGE 1 + 2 RUN CONCURRENTLY (both need the video_part) ──
                # Vertex AI SDK calls are synchronous/blocking, so we wrap them
                # in asyncio.to_thread to run them in parallel on the thread pool.
                def _run_relevance():
                    return _vx_model.generate_content(
                        [video_part, relevance_prompt],
                        generation_config=GenerationConfig(response_mime_type="application/json")
                    )

                def _run_extraction():
                    return _vx_model.generate_content(
                        [video_part, extraction_prompt],
                        generation_config=GenerationConfig(response_mime_type="application/json")
                    )

                logger.info("Pass 1+2 (concurrent): Checking relevance AND extracting English core...")
                rel_resp, main_resp = await asyncio.gather(
                    asyncio.to_thread(_run_relevance),
                    asyncio.to_thread(_run_extraction)
                )

                rel_data = _parse_json_response(rel_resp.text)
                score = rel_data.get("relevance_score", 10)

                if score < 7 and not force_proceed:
                    await asyncio.to_thread(_gcs_delete_blob, _gcs_blob_name)
                    return ProcessingResult(
                        status="warning",
                        relevance_score=score,
                        warning_message=rel_data.get("warning_message", "Video does not strictly match GSPAS elements.")
                    )

                gemini_data = _parse_json_response(main_resp.text)
                transcript = gemini_data.get("full_transcript_english", "")
                steps_en = gemini_data.get("steps", [])

                # ── STAGE 3: TRANSLATION + GCS CLEANUP (run concurrently) ──
                translation_prompt = f"""
                Translate the following manufacturing SOP data into: Marathi (mr), Hindi (hi), Slovak (sk), Tamil (ta), and Telugu (te).
                Maintain the JSON structure. Translate "what", "how", "why", and all fields inside "ai_pfmea" and "ai_control_plan".

                DATA TO TRANSLATE (JSON):
                {json.dumps(steps_en)}

                OUTPUT:
                A JSON array of steps where each step has keys:
                "step_number", "start_time", "end_time",
                "what": {{"en": "...", "mr": "...", "hi": "...", "sk": "...", "ta": "...", "te": "..."}},
                "how": {{"en": "...", "mr": "...", "hi": "...", "sk": "...", "ta": "...", "te": "..."}},
                "why": {{"en": "...", "mr": "...", "hi": "...", "sk": "...", "ta": "...", "te": "..."}},
                "ai_pfmea": {{"en": [...], "mr": [...], "hi": [...], "sk": [...], "ta": [...], "te": [...]}},
                "ai_control_plan": {{"en": [...], "mr": [...], "hi": [...], "sk": [...], "ta": [...], "te": [...]}}
                }}
                """

                def _run_translation():
                    return _vx_model.generate_content(
                        translation_prompt,
                        generation_config=GenerationConfig(response_mime_type="application/json")
                    )

                logger.info("Pass 3 (+ GCS cleanup concurrent): Synthesizing multilingual translations...")
                trans_resp, _ = await asyncio.gather(
                    asyncio.to_thread(_run_translation),
                    asyncio.to_thread(_gcs_delete_blob, _gcs_blob_name)
                )

                steps_data = _parse_json_response(trans_resp.text)
                logger.info(f"Vertex AI successfully extracted and translated {len(steps_data)} steps.")
            except Exception as e:
                # Attempt cleanup on error
                try: await asyncio.to_thread(_gcs_delete_blob, _gcs_blob_name)
                except: pass
                logger.error(f"Vertex AI Processing Error: {str(e)}")
                raise HTTPException(status_code=500, detail=f"Gemini processing failed: {str(e)}")


            # Generate VTT from Steps
            generate_vtt_from_steps(steps_data, vtt_path)
            
            uploads_dir = "../frontend/uploads"
            os.makedirs(uploads_dir, exist_ok=True)

            # BUG 2 FIX: Prepend unique ID to prevent overwriting files with the same name
            unique_id = uuid.uuid4().hex[:8]
            safe_filename = f"{unique_id}_{file.filename}"
            base_name = os.path.splitext(safe_filename)[0]

            perm_video_path = os.path.join(uploads_dir, safe_filename)
            perm_vtt_path = os.path.join(uploads_dir, f"{base_name}.vtt")

            shutil.copy(video_path, perm_video_path)
            shutil.copy(vtt_path, perm_vtt_path)
            
            # Get duration from the permanent file AFTER copying
            real_video_duration = get_video_duration(perm_video_path)
            if not real_video_duration:
                raise HTTPException(status_code=500, detail="Could not determine video duration")

            logger.info(f"Actual video duration: {real_video_duration}s")
            
            # Auto-detect and fix M.SS timestamp format from Gemini
            steps_data = normalize_timestamps(steps_data, real_video_duration)
            
            # Regenerate VTT with corrected timestamps
            generate_vtt_from_steps(steps_data, perm_vtt_path)
            
            # Translate full transcript for the QA/Chatbot functionality
            transcript_translations = await batch_translate_transcript(transcript, "en")
            
            if not wes_number: wes_number = generate_wes_number()

            # -- Upsert Element record --
            elements_col = get_elements_collection()
            element_doc_fields = {
                "wes_number": wes_number, "description": wes_description or f"Process video for {wes_number}",
                "station_id": station_id, "station_number": station.get("station_number", ""),
                "has_video": True, "status": "Active",
            }
            existing_elem = await elements_col.find_one({"wes_number": wes_number})
            if existing_elem:
                await elements_col.update_one({"_id": existing_elem["_id"]}, {"$set": element_doc_fields})
                element_id = str(existing_elem["_id"])
            else:
                element_doc_fields["created_at"] = datetime.utcnow()
                element_id = str((await elements_col.insert_one(element_doc_fields)).inserted_id)

            sem_col = get_station_element_map_collection()
            if not await sem_col.find_one({"station_id": station_id, "element_id": element_id}):
                await sem_col.insert_one({"station_id": station_id, "element_id": element_id, "wes_number": wes_number, "created_at": datetime.utcnow()})

            # -- Upsert Video record --
            videos = get_videos_collection()
            video_doc = {
                "filename": safe_filename, "wes_number": wes_number,
                "description": wes_description or f"Process video for {wes_number}",
                "element_id": element_id, "station_id": station_id,
                "video_path": f"/uploads/{safe_filename}", "vtt_path": f"/uploads/{base_name}.vtt",
                "transcript": transcript, "transcript_translations": transcript_translations,
                "detected_language": "multilingual", "uploaded_by": current_user["user_id"],
                "uploaded_at": datetime.utcnow(), "review_status": "pending", "is_corrected": False
            }
            
            existing_video = await videos.find_one({"wes_number": wes_number})
            if existing_video:
                video_id = str(existing_video["_id"])

                # C3 FIX: Guard before silently wiping all steps.
                # If the existing WES has steps with comments or audit actions, refuse
                # the overwrite unless the caller explicitly passes ?force=true.
                existing_steps = await get_video_steps_collection().find(
                    {"video_id": existing_video["_id"]}
                ).to_list(1000)
                existing_step_ids = [s["_id"] for s in existing_steps]
                has_activity = False
                if existing_step_ids:
                    activity_count = await get_comments_collection().count_documents(
                        {"step_id": {"$in": existing_step_ids}}
                    )
                    approved_count = await get_video_steps_collection().count_documents(
                        {"_id": {"$in": existing_step_ids}, "audit_status": "approved"}
                    )
                    has_activity = (activity_count + approved_count) > 0

                if has_activity:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"WES '{wes_number}' already has {len(existing_steps)} steps with "
                            "comments or audit history. To overwrite, use the Fetch panel to "
                            "load the existing WES and re-upload from there."
                        )
                    )

                # Safe to overwrite - no comments or audit decisions exist yet
                await videos.update_one({"_id": existing_video["_id"]}, {"$set": video_doc})
                await get_video_steps_collection().delete_many({"video_id": existing_video["_id"]})
            else:
                video_id = str((await videos.insert_one(video_doc)).inserted_id)

            video_steps = get_video_steps_collection()

            async def process_single_step(step):
                step_number = step.get("step_number")
                start_time = step.get("start_time", 0.0)
                end_time = step.get("end_time", 0.0)
                
                what_dict = step.get("what", {})
                how_dict = step.get("how", {})
                why_dict = step.get("why", {})
                
                # Constrain timestamps to actual video duration
                start_time = max(0.0, step.get("start_time", 0.0))
                end_time = min(step.get("end_time", 0.0), real_video_duration)
                
                # Enforce minimum segment duration of 0.5s
                if end_time - start_time < 0.5:
                    logger.warning(f"Step {step_number} has near-zero duration ({end_time - start_time:.3f}s), skipping")
                    return None
                
                segment_filename = f"{base_name}_step_{step_number}.mp4"
                segment_path = os.path.join(uploads_dir, segment_filename)
                thumbnail_filename = f"{base_name}_step_{step_number}_thumb.jpg"
                thumbnail_path = os.path.join(uploads_dir, thumbnail_filename)

                try:
                    await asyncio.to_thread(trim_video_segment, perm_video_path, segment_path, start_time, end_time)
                    await asyncio.to_thread(generate_thumbnail, perm_video_path, thumbnail_path, start_time + (end_time - start_time) / 2)
                except Exception as segment_err:
                    logger.error(f"Failed to generate segment for step {step_number}: {segment_err}")
                    return None

                # -- gspas enrichment --------------------------------------
                elem_no = step.get("elem_no", "") or (gspas_elements[step_number-1].get("elem_no") if gspas_id and step_number <= len(gspas_elements) else "")
                
                if gspas_id and (elem_no or step_number <= len(gspas_elements)):
                    # Ensure elem_no is set if possible
                    if not elem_no and step_number <= len(gspas_elements):
                        elem_no = gspas_elements[step_number-1].get("elem_no")

                    # Override WHAT with authoritative gspas text
                    matched_elem = next((e for e in gspas_elements if e.get("elem_no") == elem_no), None)
                    if not matched_elem and step_number <= len(gspas_elements):
                        matched_elem = gspas_elements[step_number-1]
                    
                    if matched_elem:
                        pass

                step_doc = {
                    "video_id": ObjectId(video_id), "step_number": step_number,
                    "start_time": start_time, "end_time": end_time,
                    "what": what_dict, "how": how_dict, "why": why_dict,
                    "title": what_dict.get("en", f"Step {step_number}"),
                    "segment_video_path": f"/uploads/{segment_filename}",
                    "thumbnail_path": f"/uploads/{thumbnail_filename}",
                    # gspas enrichment fields
                    "gspas_id":  gspas_id or "",
                    "elem_no":   elem_no,
                    "tools":     gspas_tools_map.get(elem_no, []),
                    "parts":     gspas_parts_map.get(elem_no, []),
                    "controls":  gspas_cp_map.get(elem_no, []),
                    "link_status": "linked" if (gspas_id and elem_no) else "unlinked",
                }
                await video_steps.insert_one(step_doc)
                
                return Step(
                    number=step_number, start_time=start_time, end_time=end_time, 
                    text=how_dict.get("en", ""), title=what_dict.get("en", ""), 
                    segment_video_path=f"/uploads/{segment_filename}", thumbnail_path=f"/uploads/{thumbnail_filename}"
                )

            # Process all steps in parallel threads
            tasks = [process_single_step(s) for s in steps_data]
            processed_results = await asyncio.gather(*tasks)
            step_responses = [res for res in processed_results if res is not None]

            
            return ProcessingResult(video_path=f"/uploads/{safe_filename}", vtt_path=f"/uploads/{base_name}.vtt", steps=step_responses, transcript=transcript, video_id=video_id, detected_language="multilingual")
            
    except Exception as e:
        logger.error(f"Processing failed: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.put("/videos/{video_id}/update-steps")
async def update_video_steps(video_id: str, request: UpdateStepsRequest, current_user: dict = Depends(get_current_user)):
    if current_user["role"] != "creator": raise HTTPException(status_code=403, detail="Only creators can update layout")
    video_steps = get_video_steps_collection()
    kept_step_ids = []
    for step_item in request.steps:
        if step_item.id: 
            kept_step_ids.append(ObjectId(step_item.id))
            await video_steps.update_one({"_id": ObjectId(step_item.id), "video_id": ObjectId(video_id)}, {"$set": {"step_number": step_item.step_number}})
    if kept_step_ids:
        await video_steps.delete_many({"video_id": ObjectId(video_id), "_id": {"$nin": kept_step_ids}})
    else:
        await video_steps.delete_many({"video_id": ObjectId(video_id)})
    return {"message": "Steps updated successfully"}

@app.post("/videos/{video_id}/add-custom-step")
async def add_custom_step(
    video_id: str, file: UploadFile = File(...), step_number: int = Form(...),
    icons: str = Form("[]"), current_user: dict = Depends(get_current_user)
):
    if current_user["role"] != "creator": raise HTTPException(status_code=403, detail="Only creators can add steps")
    
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_dir:
            video_path = os.path.join(temp_dir, "segment.mp4")
            with open(video_path, "wb") as f: f.write(await file.read())
            
            logger.info("Uploading custom step video to GCS for Vertex AI...")
            _cs_blob_name = f"custom_steps/{uuid.uuid4().hex}_segment.mp4"
            gcs_uri_cs = _gcs_upload_video(video_path, _cs_blob_name)
            video_part_cs = Part.from_uri(uri=gcs_uri_cs, mime_type="video/mp4")

            prompt = """
            Watch this short factory video clip. Describe the single action being performed.
            Address the operator directly (e.g. "Pick up the part"). 
            Return STRICTLY a JSON object matching this schema:
            {
              "what": {"en": "English title", "mr": "Marathi title", "hi": "Hindi title", "sk": "Slovak title", "ta": "Tamil title", "te": "Telugu title"},
              "how": {"en": "English instructions", "mr": "Marathi instructions", "hi": "Hindi instructions", "sk": "Slovak instructions", "ta": "Tamil instructions", "te": "Telugu instructions"},
              "why": {"en": "English reason", "mr": "Marathi reason", "hi": "Hindi reason", "sk": "Slovak reason", "ta": "Tamil reason", "te": "Telugu reason"}
            }
            """
            _cs_model = GenerativeModel(GEMINI_MODEL)
            response = _cs_model.generate_content(
                [video_part_cs, prompt],
                generation_config=GenerationConfig(response_mime_type="application/json")
            )
            _gcs_delete_blob(_cs_blob_name)

            # Parse robustly using our helper function
            gemini_data = _parse_json_response(response.text)
            
            # Use ffprobe to get duration (simplified estimation)
            duration_cmd = [get_ffmpeg_path().replace('ffmpeg.exe', 'ffprobe.exe'), "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", video_path]
            try: end_time = float(subprocess.check_output(duration_cmd).decode().strip())
            except: end_time = 5.0

            uploads_dir = "../frontend/uploads"
            segment_filename = f"custom_step_{uuid.uuid4().hex}_{file.filename}"
            segment_path = os.path.join(uploads_dir, segment_filename)
            shutil.copy(video_path, segment_path)
            
            thumbnail_filename = f"custom_step_{uuid.uuid4().hex}_thumb.jpg"
            thumbnail_path = os.path.join(uploads_dir, thumbnail_filename)
            generate_thumbnail(segment_path, thumbnail_path, end_time/2)
            
            step_doc = {
                "video_id": ObjectId(video_id), "step_number": step_number,
                "start_time": 0.0, "end_time": end_time,
                "what": gemini_data.get("what", {}), "how": gemini_data.get("how", {}), "why": gemini_data.get("why", {}),
                "title": gemini_data.get("what", {}).get("en", f"Step {step_number}"),
                "segment_video_path": f"/uploads/{segment_filename}", "thumbnail_path": f"/uploads/{thumbnail_filename}",
                "icons": json.loads(icons)
            }
            step_result = await get_video_steps_collection().insert_one(step_doc)
            
            return {
                "_id": str(step_result.inserted_id), "step_number": step_number,
                "what_translations": step_doc["what"], "how_translations": step_doc["how"], "why_translations": step_doc["why"],
                "segment_video_path": step_doc["segment_video_path"], "thumbnail_path": step_doc["thumbnail_path"], "icons": step_doc["icons"]
            }
            
    except Exception as e:
        logger.error(f"Error processing custom step: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

# ==================== STEP EDITING ====================
@app.put("/steps/{step_id}/edit", response_model=StepEditResponse)
async def edit_step(step_id: str, edit_data: StepEdit, current_user: dict = Depends(get_current_user)):
    if current_user["role"] != "creator": raise HTTPException(status_code=403, detail="Unauthorized")
    video_steps = get_video_steps_collection()
    step = await video_steps.find_one({"_id": ObjectId(step_id)})
    if not step: raise HTTPException(status_code=404, detail="Step not found")

    # H3 FIX: Patch only the edited language key inside the multilingual dicts.
    # This preserves all other language translations instead of overwriting the whole dict.
    lang = edit_data.lang or "en"
    changes = {}
    for key, new_val in [("what", edit_data.what), ("how", edit_data.how), ("why", edit_data.why)]:
        old_dict = step.get(key, {})
        old_val = old_dict.get(lang, "") if isinstance(old_dict, dict) else str(old_dict)
        if old_val != new_val:
            changes[key] = {"old": old_val, "new": new_val, "lang": lang}

    if changes:
        await get_edit_logs_collection().insert_one({
            "step_id": ObjectId(step_id), "edited_by": current_user["user_id"],
            "editor_name": current_user["username"], "edited_at": datetime.utcnow(), "changes": changes
        })

    # Use dot-notation MongoDB updates to touch only the specific language key
    update_fields = {
        f"what.{lang}": edit_data.what,
        f"how.{lang}": edit_data.how,
        f"why.{lang}": edit_data.why,
    }
    await video_steps.update_one({"_id": ObjectId(step_id)}, {"$set": update_fields})
    await get_comments_collection().update_many({"step_id": ObjectId(step_id)}, {"$set": {"addressed": True}})
    await get_videos_collection().update_one({"_id": step["video_id"]}, {"$set": {"review_status": "pending", "is_corrected": True}})
    return StepEditResponse(step_id=step_id, lang=lang, what=edit_data.what, how=edit_data.how, why=edit_data.why)

@app.put("/steps/{step_id}/icons")
async def update_step_icons(step_id: str, payload: dict, current_user: dict = Depends(get_current_user)):
    if current_user["role"] != "creator": raise HTTPException(status_code=403, detail="Unauthorized")
    icons = payload.get("icons", [])
    if not isinstance(icons, list): raise HTTPException(status_code=400, detail="icons must be a list")
    await get_video_steps_collection().update_one({"_id": ObjectId(step_id)}, {"$set": {"icons": icons}})
    return {"step_id": step_id, "icons": icons}

@app.get("/steps/{step_id}/edit-logs", response_model=List[EditLogResponse])
async def get_edit_logs(step_id: str, current_user: dict = Depends(get_current_user)):
    if current_user["role"] != "creator": raise HTTPException(status_code=403, detail="Unauthorized")
    logs = await get_edit_logs_collection().find({"step_id": ObjectId(step_id)}).sort("edited_at", -1).to_list(100)
    return [EditLogResponse(id=str(log["_id"]), step_id=step_id, edited_by=log["edited_by"], editor_name=log["editor_name"], edited_at=log["edited_at"].isoformat(), changes=log.get("changes", {})) for log in logs]

# ==================== COMMENTS / FLAGS ====================
@app.post("/steps/{step_id}/comments", response_model=CommentResponse)
async def add_comment(step_id: str, comment_data: CommentCreate, current_user: dict = Depends(get_current_user)):
    if current_user["role"] not in ["approver", "auditor"]: raise HTTPException(status_code=403, detail="Unauthorized")
    comment_doc = {"step_id": ObjectId(step_id), "approver_id": current_user["user_id"], "approver_name": current_user["username"], "comment": comment_data.comment, "is_flagged": comment_data.is_flagged, "addressed": False, "created_at": datetime.utcnow()}
    result = await get_comments_collection().insert_one(comment_doc)
    if comment_data.is_flagged:
        step = await get_video_steps_collection().find_one({"_id": ObjectId(step_id)})
        if step: await get_videos_collection().update_one({"_id": step["video_id"]}, {"$set": {"review_status": "flagged", "is_corrected": False}})
    return CommentResponse(id=str(result.inserted_id), step_id=step_id, approver_id=current_user["user_id"], approver_name=current_user["username"], comment=comment_data.comment, is_flagged=comment_data.is_flagged, created_at=datetime.utcnow().isoformat())

@app.get("/steps/{step_id}/comments", response_model=List[CommentResponse])
async def get_comments(step_id: str, current_user: dict = Depends(get_current_user)):
    comment_list = await get_comments_collection().find({"step_id": ObjectId(step_id)}).sort("created_at", -1).to_list(100)
    return [CommentResponse(id=str(c["_id"]), step_id=step_id, approver_id=c["approver_id"], approver_name=c["approver_name"], comment=c["comment"], is_flagged=c["is_flagged"], addressed=c.get("addressed", False), created_at=c["created_at"].isoformat()) for c in comment_list]

@app.post("/steps/{step_id}/audit")
async def audit_step_approve(step_id: str, current_user: dict = Depends(get_current_user)):
    """Auditor marks a step as 'approved' (the YES action). H8 FIX: also save last_audit_date on video."""
    if current_user["role"] != "auditor":
        raise HTTPException(status_code=403, detail="Only auditors can audit steps")
    steps_col = get_video_steps_collection()
    step = await steps_col.find_one({"_id": ObjectId(step_id)})
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")
    now = datetime.utcnow()
    await steps_col.update_one(
        {"_id": ObjectId(step_id)},
        {"$set": {
            "audit_status": "approved",
            "audited_by": current_user["user_id"],
            "auditor_name": current_user["username"],
            "audited_at": now
        }}
    )
    # H8 FIX: Stamp the last_audit_date on the parent video document too
    await get_videos_collection().update_one(
        {"_id": step["video_id"]},
        {"$set": {"last_audit_date": now, "last_auditor": current_user["username"]}}
    )
    return {"message": "Step marked as approved", "step_id": step_id, "audit_status": "approved", "audited_at": now.isoformat()}

@app.delete("/comments/{comment_id}")
async def delete_comment(comment_id: str, current_user: dict = Depends(get_current_user)):
    comments = get_comments_collection()
    comment = await comments.find_one({"_id": ObjectId(comment_id)})
    if not comment: raise HTTPException(status_code=404, detail="Comment not found")
    if current_user["role"] != "creator" and comment["approver_id"] != current_user["user_id"]: raise HTTPException(status_code=403, detail="Not authorized")
    await comments.delete_one({"_id": ObjectId(comment_id)})
    return {"message": "Comment deleted successfully"}

@app.get("/videos/pending")
async def get_pending_approvals(current_user: dict = Depends(get_current_user)):
    if current_user["role"] not in ["approver", "auditor"]: raise HTTPException(status_code=403, detail="Not authorized")
    videos_col = get_videos_collection()
    stations_col = get_stations_collection()
    pending_videos = await videos_col.find({"review_status": "pending"}).to_list(1000)
    new_wes, corrected_wes = [], []
    for vid in pending_videos:
        stn = None
        if vid.get("station_id"):
            try: stn = await stations_col.find_one({"_id": ObjectId(vid["station_id"])})
            except: pass
        uploaded_at = vid.get("uploaded_at")
        uploaded_at_str = uploaded_at.isoformat() if isinstance(uploaded_at, datetime) else str(uploaded_at) if uploaded_at else "Unknown"
        item = {"id": str(vid["_id"]), "wes_number": vid.get("wes_number", "N/A"), "description": vid.get("description", ""), "station_number": stn.get("station_number", "N/A") if stn else "N/A", "uploaded_at": uploaded_at_str}
        corrected_wes.append(item) if vid.get("is_corrected") else new_wes.append(item)
    return {"new": new_wes, "corrected": corrected_wes}

@app.post("/videos/{video_id}/approve")
async def approve_video(video_id: str, current_user: dict = Depends(get_current_user)):
    if current_user["role"] not in ["approver", "auditor"]: raise HTTPException(status_code=403, detail="Not authorized")
    await get_videos_collection().update_one({"_id": ObjectId(video_id)}, {"$set": {"review_status": "approved"}})
    return {"message": "Video approved successfully"}

@app.get("/videos/{video_id}/history")
async def get_video_history(video_id: str, current_user: dict = Depends(get_current_user)):
    steps = await get_video_steps_collection().find({"video_id": ObjectId(video_id) if ObjectId.is_valid(video_id) else video_id}).to_list(100)
    step_ids = [s["_id"] for s in steps]
    edit_logs = await get_edit_logs_collection().find({"step_id": {"$in": step_ids}}).sort("edited_at", -1).to_list(200)
    comments = await get_comments_collection().find({"step_id": {"$in": step_ids}}).sort("created_at", -1).to_list(200)
    history = []
    for log in edit_logs:
        ts = log.get("edited_at").isoformat() if isinstance(log.get("edited_at"), datetime) else str(log.get("edited_at")) if log.get("edited_at") else ""
        history.append({"type": "edit", "timestamp": ts, "user": log.get("editor_name", "Unknown"), "details": log.get("changes", {}), "step_id": str(log.get("step_id", ""))})
    for c in comments:
        ts = c.get("created_at").isoformat() if isinstance(c.get("created_at"), datetime) else str(c.get("created_at")) if c.get("created_at") else ""
        history.append({"type": "comment", "timestamp": ts, "user": c.get("approver_name", "Unknown"), "details": c.get("comment", ""), "is_flagged": c.get("is_flagged", False), "addressed": c.get("addressed", False), "step_id": str(c.get("step_id", ""))})
    history.sort(key=lambda x: x["timestamp"] or "", reverse=True)
    return history

@app.get("/videos/flagged")
async def get_flagged_videos(current_user: dict = Depends(get_current_user)):
    if current_user["role"] != "creator": raise HTTPException(status_code=403, detail="Unauthorized")
    try:
        all_comments = await get_comments_collection().find({"addressed": {"$ne": True}}).to_list(2000)
        step_ids = list(set([c.get("step_id") for c in all_comments if c.get("step_id")]))
        if not step_ids: return []
        steps = await get_video_steps_collection().find({"_id": {"$in": [ObjectId(sid) if isinstance(sid, str) and ObjectId.is_valid(sid) else sid for sid in step_ids]}}).to_list(1000)
        video_ids = list(set([s.get("video_id") for s in steps if s.get("video_id")]))
        if not video_ids: return []
        flagged_videos = await get_videos_collection().find({"_id": {"$in": [ObjectId(vid) if isinstance(vid, str) and ObjectId.is_valid(vid) else vid for vid in video_ids]}}).to_list(1000)
        results = []
        for vid in flagged_videos:
            st_num = "N/A"
            if vid.get("station_id"):
                try:
                    station = await get_stations_collection().find_one({"_id": ObjectId(vid["station_id"]) if ObjectId.is_valid(vid["station_id"]) else vid["station_id"]})
                    if station: st_num = station.get("station_number", "Unknown")
                except: pass
            results.append({"id": str(vid["_id"]), "wes_number": vid.get("wes_number", "Unknown"), "station_number": st_num, "description": vid.get("description", ""), "uploaded_at": vid["uploaded_at"].isoformat() if hasattr(vid.get("uploaded_at"), "isoformat") else str(vid.get("uploaded_at", ""))})
        return results
    except Exception as e:
        logger.error(f"Error in get_flagged_videos: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/videos/{video_id}/all-comments", response_model=List[CommentResponse])
async def get_all_video_comments(video_id: str, current_user: dict = Depends(get_current_user)):
    if current_user["role"] != "creator": raise HTTPException(status_code=403, detail="Unauthorized")
    steps = await get_video_steps_collection().find({"video_id": ObjectId(video_id) if ObjectId.is_valid(video_id) else video_id}).to_list(1000)
    all_comments = await get_comments_collection().find({"step_id": {"$in": [s["_id"] for s in steps]}, "addressed": {"$ne": True}}).sort("created_at", -1).to_list(1000)
    return [CommentResponse(id=str(c["_id"]), step_id=str(c["step_id"]), approver_id=c["approver_id"], approver_name=c["approver_name"], comment=c["comment"], is_flagged=c["is_flagged"], created_at=c["created_at"].isoformat()) for c in all_comments]

# ==================== PROGRESS TRACKING (USER) ====================
@app.post("/progress/update")
async def update_progress(progress_data: ProgressUpdate, current_user: dict = Depends(get_current_user)):
    if current_user["role"] != "user": return {"message": "Progress tracking only for users"}
    step = await get_video_steps_collection().find_one({"_id": ObjectId(progress_data.step_id)})
    if not step: raise HTTPException(status_code=404, detail="Step not found")
    await get_user_progress_collection().update_one(
        {"user_id": current_user["user_id"], "step_id": ObjectId(progress_data.step_id)},
        {"$set": {"video_id": step["video_id"], "watch_time": progress_data.watch_time, "last_watched": datetime.utcnow()}},
        upsert=True
    )
    return {"message": "Progress updated"}

@app.post("/progress/complete")
async def complete_step(request: dict, current_user: dict = Depends(get_current_user)):
    """
    C5 FIX: Mark a step as fully completed for the current user.
    Frontend calls this when the user clicks 'Mark Complete' or the video ends.
    Body: { "step_id": "...", "video_id": "..." }
    """
    if current_user["role"] != "user":
        return {"message": "Progress tracking only for users"}
    step_id = request.get("step_id", "")
    video_id = request.get("video_id", "")
    if not step_id:
        raise HTTPException(status_code=400, detail="step_id is required")
    step = await get_video_steps_collection().find_one(
        {"_id": ObjectId(step_id) if ObjectId.is_valid(step_id) else step_id}
    )
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")
    # Calculate step duration so we can mark watch_time = 100%
    step_duration = step.get("end_time", 30) - step.get("start_time", 0)
    if step_duration <= 0:
        step_duration = 30  # safe fallback
    await get_user_progress_collection().update_one(
        {"user_id": current_user["user_id"], "step_id": ObjectId(step_id)},
        {"$set": {
            "video_id": step["video_id"],
            "watch_time": step_duration,          # 100% of step duration
            "completed": True,
            "completed_at": datetime.utcnow(),
            "last_watched": datetime.utcnow()
        }},
        upsert=True
    )
    return {"message": "Step marked as complete", "step_id": step_id}


@app.get("/progress/video/{video_id}", response_model=ProgressResponse)
async def get_video_progress(video_id: str, current_user: dict = Depends(get_current_user)):
    if current_user["role"] != "user": raise HTTPException(status_code=403, detail="Progress tracking only for users")
    all_steps = await get_video_steps_collection().find({"video_id": ObjectId(video_id) if ObjectId.is_valid(video_id) else video_id}).to_list(1000)
    if not all_steps: return ProgressResponse(video_id=video_id, completion_percentage=0.0, total_steps=0, completed_steps=0)
    completed_count = 0
    for step in all_steps:
        progress = await get_user_progress_collection().find_one({"user_id": current_user["user_id"], "step_id": step["_id"]})
        if progress:
            step_duration = step["end_time"] - step["start_time"]
            if step_duration > 0 and (progress["watch_time"] / step_duration) * 100 >= 100: completed_count += 1
    return ProgressResponse(video_id=video_id, completion_percentage=round((completed_count / len(all_steps)) * 100, 2), total_steps=len(all_steps), completed_steps=completed_count)

# ==================== VIDEO & STEPS MANAGEMENT ====================
@app.get("/videos/list")
async def list_videos(current_user: dict = Depends(get_current_user)):
    all_videos = await get_videos_collection().find().sort("uploaded_at", -1).to_list(100)
    result = []
    for video in all_videos:
        steps = await get_video_steps_collection().find({"video_id": video["_id"]}).to_list(1000)
        result.append({"id": str(video["_id"]), "wes_number": video.get("wes_number", ""), "filename": video["filename"], "video_path": video["video_path"], "uploaded_at": video["uploaded_at"].isoformat(), "step_count": len(steps), "detected_language": video.get("detected_language", "en")})
    return result

@app.get("/videos/{video_id}/steps")
async def get_video_steps_list(video_id: str, current_user: dict = Depends(get_current_user)):
    steps = await get_video_steps_collection().find({"video_id": ObjectId(video_id) if ObjectId.is_valid(video_id) else video_id}).sort("step_number", 1).to_list(1000)
    return [serialize_doc(step) for step in steps]

@app.get("/videos/{video_id}/transcript")
async def get_video_transcript(video_id: str, current_user: dict = Depends(get_current_user)):
    video = await get_videos_collection().find_one({"_id": ObjectId(video_id) if ObjectId.is_valid(video_id) else video_id})
    if not video: raise HTTPException(status_code=404, detail="Video not found")
    return {"transcript": video.get("transcript", ""), "video_id": str(video["_id"]), "filename": video.get("filename", ""), "detected_language": video.get("detected_language", "en"), "translations": video.get("transcript_translations", {})}

@app.get("/videos/{video_id}/full")
async def get_video_full(video_id: str, current_user: dict = Depends(get_current_user)):
    videos_col = get_videos_collection()

    # Support virtual WES identifiers (virtual:<gspas_id>) so creator can load
    # structure even before any video upload exists.
    if isinstance(video_id, str) and video_id.startswith("virtual:"):
        from database import get_database
        db = get_database()
        gid = (video_id.split(":", 1)[1] or "").strip()
        if not gid:
            raise HTTPException(status_code=400, detail="Invalid virtual WES id")

        gspas = await db.gspas.find_one({"_id": ObjectId(gid)}) if ObjectId.is_valid(gid) else None
        if not gspas:
            gspas = await db.gspas.find_one({"_id": gid})
        if not gspas:
            raise HTTPException(status_code=404, detail=f"GSPAS not found for virtual id={video_id}")

        gid_or = [{"gspas_id": gid}]
        if ObjectId.is_valid(gid):
            gid_or.append({"gspas_id": ObjectId(gid)})

        elements = await db.gspas_elements_v2.find({"$or": gid_or}).sort("sort_no", 1).to_list(1000)
        steps = []
        for i, e in enumerate(elements):
            elem_no = e.get("elem_no") or str(i + 1).zfill(4)
            elem_text = e.get("elem_text") or e.get("element_text") or ""
            steps.append({
                "_id": f"virtual-{gid}-{i+1}",
                "step_number": elem_no,
                "what": elem_text,
                "how": "",
                "why": "",
                "start_time": 0,
                "end_time": 0,
                "segment_video_path": "",
                "thumbnail_path": "",
                "elem_no": elem_no
            })

        # Try to infer station/qps from the first active/draft map.
        station_id = ""
        station = None
        qps_id = ""
        map_doc = await db.gspas_station_map.find_one({
            "$and": [
                {"$or": gid_or},
                {"status": {"$in": ["active", "draft"]}}
            ]
        }, sort=[("sequence", 1)])
        if map_doc:
            sid = map_doc.get("station_id")
            station_id = str(sid) if sid else ""
            if sid and ObjectId.is_valid(str(sid)):
                station = await db.stations.find_one({"_id": ObjectId(str(sid))})
            elif sid:
                station = await db.stations.find_one({"_id": sid})
            if not station and station_id:
                station = await db.stations.find_one({"_id": station_id})

            opid = str(map_doc.get("operator_id") or "")
            if opid:
                op = await db.operators.find_one({"_id": ObjectId(opid)}) if ObjectId.is_valid(opid) else None
                if not op:
                    op = await db.operators.find_one({"user_id": opid})
                if op:
                    qps_id = op.get("qps_id", "")

        return {
            "id": "",
            "wes_number": gspas.get("gspas_number", ""),
            "description": gspas.get("process_title", ""),
            "station_id": station_id,
            "station_number": (station.get("station_code") or station.get("station_number", "")) if station else "",
            "station_name": (station.get("name") or station.get("station_name", "")) if station else "",
            "qps_id": qps_id,
            "gspas_id": gid,
            "department": "",
            "area": "",
            "model": gspas.get("model_code", ""),
            "spec": "",
            "tool": "",
            "attachment": "",
            "nom": "",
            "var_field": "",
            "care_point": "",
            "video_path": "",
            "vtt_path": "",
            "transcript": "",
            "transcript_translations": {},
            "detected_language": "en",
            "uploaded_at": "",
            "steps": steps,
            "fmea": [],
            "causes": [],
            "cp": [],
            "reactions": []
        }

    video = None
    if ObjectId.is_valid(video_id):
        video = await videos_col.find_one({"_id": ObjectId(video_id)})
    
    if not video:
        video = await videos_col.find_one({"element_id": video_id}) or await videos_col.find_one({"wes_number": video_id})
    
    if not video: raise HTTPException(status_code=404, detail=f"Video not found for id={video_id}")
    elem = await get_elements_collection().find_one({"_id": ObjectId(video.get("element_id")) if ObjectId.is_valid(video.get("element_id")) else video.get("element_id")}) if video.get("element_id") else None
    station_id = video.get("station_id") or (elem.get("station_id") if elem else None)
    station = await get_stations_collection().find_one({"_id": ObjectId(station_id) if ObjectId.is_valid(station_id) else station_id}) if station_id else None
    steps = await get_video_steps_collection().find({"video_id": video["_id"]}).sort("step_number", 1).to_list(1000)
    
    # Enrichment: Find gspas linkage and fetch full APQP data
    fmea_records, causes_records, cp_records, reaction_records = [], [], [], []
    gid = elem.get("gspas_id") if elem else ""
    if not gid and steps:
        gid = steps[0].get("gspas_id", "")
    
    if gid:
        from database import get_database
        db = get_database()
        fmea_records = await db.gspas_fmea.find({"gspas_id": gid}).to_list(1000)
        causes_records = await db.gspas_fmea_causes.find({"gspas_id": gid}).to_list(1000)
        cp_records = await db.gspas_control_plan.find({"gspas_id": gid}).to_list(1000)
        reaction_records = await db.gspas_reaction_plan.find({"gspas_id": gid}).to_list(1000)

    return {
        "id": str(video["_id"]), "wes_number": video.get("wes_number", ""), "description": video.get("description", elem.get("description", "") if elem else ""),
        "station_id": station_id or "", "station_number": station.get("station_number", "") if station else "", "station_name": station.get("station_name", "") if station else "",
        "qps_id": video.get("qps_id", ""), "gspas_id": elem.get("gspas_id", "") if elem else "", "department": elem.get("department", "") if elem else "",
        "area": elem.get("area", "") if elem else "", "model": elem.get("model", "") if elem else "", "spec": elem.get("spec", "") if elem else "",
        "tool": elem.get("tool", "") if elem else "", "attachment": elem.get("attachment", "") if elem else "", "nom": elem.get("nom", "") if elem else "",
        "var_field": elem.get("var_field", "") if elem else "", "care_point": elem.get("care_point", "") if elem else "",
        "video_path": video.get("video_path", ""), "vtt_path": video.get("vtt_path", ""), "transcript": video.get("transcript", ""),
        "transcript_translations": video.get("transcript_translations", {}), "detected_language": video.get("detected_language", "en"),
        "uploaded_at": video["uploaded_at"].isoformat() if video.get("uploaded_at") else "", "steps": [serialize_doc(s) for s in steps],
        "fmea": [serialize_doc(f) for f in fmea_records], "causes": [serialize_doc(c) for c in causes_records], "cp": [serialize_doc(c) for c in cp_records], "reactions": [serialize_doc(r) for r in reaction_records],
    }

@app.get("/videos/{video_id}")
async def get_video_details(video_id: str, current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    video = await get_videos_collection().find_one({"_id": ObjectId(video_id) if ObjectId.is_valid(video_id) else video_id})
    if not video:
        # Fallback element_id find
        video = await get_videos_collection().find_one({"$or": [{"element_id": video_id}, {"wes_number": video_id}]})
        if not video: raise HTTPException(status_code=404, detail="Video not found")

    steps = await get_video_steps_collection().find({"video_id": video["_id"]}).sort("step_number", 1).to_list(1000)
    
    # Enrichment: Find gspas linkage and fetch full APQP data
    fmea_records, causes_records, cp_records, reaction_records = [], [], [], []
    elem_id = video.get("element_id")
    elem = await get_elements_collection().find_one({"_id": ObjectId(elem_id) if ObjectId.is_valid(elem_id) else elem_id}) if elem_id else None
    
    gid = elem.get("gspas_id") if elem else ""
    if not gid and steps:
        gid = steps[0].get("gspas_id", "")
    
    if gid:
        from database import get_database
        db = get_database()
        fmea_records = await db.gspas_fmea.find({"gspas_id": gid}).to_list(1000)
        causes_records = await db.gspas_fmea_causes.find({"gspas_id": gid}).to_list(1000)
        cp_records = await db.gspas_control_plan.find({"gspas_id": gid}).to_list(1000)
        reaction_records = await db.gspas_reaction_plan.find({"gspas_id": gid}).to_list(1000)

    return {
        "id": str(video["_id"]), 
        "wes_number": video.get("wes_number", ""), 
        "filename": video.get("filename", ""), 
        "video_path": video.get("video_path", ""), 
        "vtt_path": video.get("vtt_path", ""), 
        "transcript": video.get("transcript", ""), 
        "transcript_translations": video.get("transcript_translations", {}),
        "uploaded_at": video["uploaded_at"].isoformat() if video.get("uploaded_at") else "", 
        "detected_language": video.get("detected_language", "en"), 
        "steps": [serialize_doc(step) for step in steps],
        "fmea": [serialize_doc(f) for f in fmea_records],
        "causes": [serialize_doc(c) for c in causes_records],
        "cp": [serialize_doc(c) for c in cp_records],
        "reactions": [serialize_doc(r) for r in reaction_records],
        "gspas_id": gid,
        "elem_no": elem.get("elem_no") if elem else None
    }

@app.get("/videos/{video_id}/stream")
async def stream_video(video_id: str):
    video = await get_videos_collection().find_one({"_id": ObjectId(video_id) if ObjectId.is_valid(video_id) else video_id})
    if not video:
        # Fallback element_id or WES lookup
        video = await get_videos_collection().find_one({"$or": [{"element_id": video_id}, {"wes_number": video_id}]})
        if not video:
            raise HTTPException(status_code=404, detail="Video not found")
            
    video_path = video.get("video_path")
    if not video_path:
        raise HTTPException(status_code=400, detail="Video path not set for this video")
        
    filename = os.path.basename(video_path)
    file_path = os.path.join(uploads_dir, filename)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Video file not found")
        
    return FileResponse(file_path, media_type="video/mp4")

# ==================== TRANSLATION & Q&A ====================
@app.post("/translate", response_model=TranslateResponse)
async def translate_text(request: TranslateRequest):
    try:
        translator = GoogleTranslator(source='auto', target=request.target_language)
        translated = translator.translate(request.text)
        return TranslateResponse(translated_text=translated)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Translation failed: {str(e)}")

# @app.post("/ask-question", response_model=QAResponse)
# async def ask_question(request: QARequest):
#     try:
#         groq_api_key = os.getenv("GROQ_API_KEY")
#         if not groq_api_key: raise HTTPException(status_code=500, detail="GROQ_API_KEY not found")
#         llm = ChatGroq(groq_api_key=groq_api_key, model_name="llama-3.3-70b-versatile")
#         text_splitter = CharacterTextSplitter(separator="\n", chunk_size=1000, chunk_overlap=200, length_function=len)
#         texts = text_splitter.split_text(request.transcript)
#         embeddings = HuggingFaceEmbeddings(model_name="sentence-transformers/all-MiniLM-L6-v2")
#         vectorstore = FAISS.from_texts(texts, embeddings)
#         retriever = vectorstore.as_retriever()
#         qa_template = """Answer the question based only on the following context:\n{context}\n\nQuestion: {question}\n"""
#         prompt = ChatPromptTemplate.from_template(qa_template)
#         rag_chain = ({"context": retriever, "question": RunnablePassthrough()} | prompt | llm | StrOutputParser())
#         answer = rag_chain.invoke(request.question)
#         return QAResponse(answer=answer)
#     except Exception as e:
#         raise HTTPException(status_code=500, detail=f"Q&A failed: {str(e)}")

# ==================== WES NUMBER MANAGEMENT ====================
@app.put("/videos/{video_id}/wes-number", response_model=WESNumberResponse)
async def update_wes_number(video_id: str, wes_data: WESNumberUpdate, current_user: dict = Depends(get_current_user)):
    if current_user["role"] != "creator": raise HTTPException(status_code=403, detail="Only creators can edit WES numbers")
    videos = get_videos_collection()
    video = await videos.find_one({"_id": ObjectId(video_id) if ObjectId.is_valid(video_id) else video_id})
    if not video: raise HTTPException(status_code=404, detail="Video not found")
    existing = await videos.find_one({"wes_number": wes_data.wes_number})
    if existing and str(existing["_id"]) != video_id: raise HTTPException(status_code=400, detail=f"WES number '{wes_data.wes_number}' is already in use")

    # BUG 3 FIX: Update all relational collections to prevent orphaned WES data
    await videos.update_one({"_id": ObjectId(video_id) if ObjectId.is_valid(video_id) else video_id}, {"$set": {"wes_number": wes_data.wes_number}})

    if video.get("element_id"):
        elem_id = ObjectId(video["element_id"]) if ObjectId.is_valid(video["element_id"]) else video["element_id"]
        await get_elements_collection().update_one({"_id": elem_id}, {"$set": {"wes_number": wes_data.wes_number}})
        await get_station_element_map_collection().update_many({"element_id": str(elem_id)}, {"$set": {"wes_number": wes_data.wes_number}})

    return WESNumberResponse(video_id=video_id, wes_number=wes_data.wes_number, message="WES number updated globally")

@app.get("/videos/by-wes/{wes_number}", response_model=VideoByWESResponse)
async def get_video_by_wes(wes_number: str, current_user: dict = Depends(get_current_user)):
    video = await get_videos_collection().find_one({"wes_number": wes_number})
    if not video: raise HTTPException(status_code=404, detail=f"Video with WES number '{wes_number}' not found")
    steps = await get_video_steps_collection().find({"video_id": video["_id"]}).sort("step_number", 1).to_list(1000)
    
    # Enrichment: Find gspas linkage and fetch full APQP data
    fmea_records, causes_records, cp_records, reaction_records = [], [], [], []
    gid = elem.get("gspas_id") if elem else ""
    if not gid and steps:
        gid = steps[0].get("gspas_id", "")
    
    if gid:
        from database import get_database
        db = get_database()
        fmea_records = await db.gspas_fmea.find({"gspas_id": gid}).to_list(1000)
        causes_records = await db.gspas_fmea_causes.find({"gspas_id": gid}).to_list(1000)
        cp_records = await db.gspas_control_plan.find({"gspas_id": gid}).to_list(1000)
        reaction_records = await db.gspas_reaction_plan.find({"gspas_id": gid}).to_list(1000)

    return VideoByWESResponse(id=str(video["_id"]), wes_number=video.get("wes_number", ""), filename=video["filename"], video_path=video["video_path"], vtt_path=video["vtt_path"], transcript=video["transcript"], detected_language=video.get("detected_language", "en"), uploaded_at=video["uploaded_at"].isoformat(), steps=[serialize_doc(step) for step in steps])

@app.get("/videos/{video_id}/export")
async def export_video_data(video_id: str, current_user: dict = Depends(get_current_user)):
    video = await get_videos_collection().find_one({"_id": ObjectId(video_id) if ObjectId.is_valid(video_id) else video_id})
    if not video: raise HTTPException(status_code=404, detail="Video not found")
    steps = await get_video_steps_collection().find({"video_id": video["_id"]}).sort("step_number", 1).to_list(1000)
    
    # Enrichment: Find gspas linkage and fetch full APQP data
    fmea_records, causes_records, cp_records, reaction_records = [], [], [], []
    gid = elem.get("gspas_id") if elem else ""
    if not gid and steps:
        gid = steps[0].get("gspas_id", "")
    
    if gid:
        from database import get_database
        db = get_database()
        fmea_records = await db.gspas_fmea.find({"gspas_id": gid}).to_list(1000)
        causes_records = await db.gspas_fmea_causes.find({"gspas_id": gid}).to_list(1000)
        cp_records = await db.gspas_control_plan.find({"gspas_id": gid}).to_list(1000)
        reaction_records = await db.gspas_reaction_plan.find({"gspas_id": gid}).to_list(1000)

    step_ids = [step["_id"] for step in steps]
    comments = await get_comments_collection().find({"step_id": {"$in": step_ids}}).to_list(1000) if step_ids else []
    logs = await get_edit_logs_collection().find({"step_id": {"$in": step_ids}}).to_list(1000) if step_ids else []
    return {"wes_number": video.get("wes_number", ""), "video": serialize_doc(video), "steps": [serialize_doc(step) for step in steps], "comments": [serialize_doc(comment) for comment in comments], "edit_logs": [serialize_doc(log) for log in logs], "export_date": datetime.utcnow().isoformat()}

@app.get("/erp/stations/{station_id}/wes-next-number")
async def get_next_wes_number(station_id: str, qps_id: str, current_user: dict = Depends(get_current_user)):
    """
    H1 FIX: Returns the next sequential WES number for a given Station + QPS combo.
    Counts existing videos for that station, then returns WES-<station_number>-<qps_id>-<N+1>.
    """
    stations_col = get_stations_collection()
    try:
        station = await stations_col.find_one({"_id": ObjectId(station_id)})
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid station_id")
    if not station:
        raise HTTPException(status_code=404, detail="Station not found")

    # Count all existing WES for this station+QPS combo
    existing_count = await get_videos_collection().count_documents({
        "station_id": station_id,
        "qps_id": qps_id
    })
    # Also count ones that only have an element record (not yet a video)
    elem_count = await get_elements_collection().count_documents({
        "station_id": station_id
    })
    # Use the higher of the two counts so we never reuse a number
    next_num = max(existing_count, elem_count) + 1

    stn_number = station.get("station_number", station_id[:4]).replace(" ", "")
    safe_qps = qps_id.replace(" ", "-")
    wes_number = f"WES-{stn_number}-{safe_qps}-{next_num:03d}"

    return {"wes_number": wes_number, "next_sequence": next_num, "station_number": stn_number}



@app.get("/erp/stations/{station_id}/operators")
async def get_station_operators(station_id: str, current_user: dict = Depends(get_current_user)):
    from bson import ObjectId
    st = await get_stations_collection().find_one({"_id": ObjectId(station_id)}) if ObjectId.is_valid(station_id) else None
    or_conds = [
        {"station_id": station_id},
        {"working_station_ids": station_id}
    ]
    if st:
        if st.get("station_number"): or_conds.append({"station_number": st["station_number"]})
        if st.get("station_code"): or_conds.append({"station_code": st["station_code"]})
        # Try finding ST-001 if code is L1-ST-001
        if st.get("station_code") and "ST-" in st["station_code"]:
            or_conds.append({"station_number": "ST-" + st["station_code"].split("ST-")[1]})
            
    operators = await get_operators_collection().find({
        "$or": or_conds
    }).sort("qps_id", 1).to_list(None)
    # The frontend needs `id` to be the `_id` of the `operators` document (or `user_id`), 
    # but `m["operator_id"]` in `get_gspas_assignments` expects the `operators` object ID or `user_id`.
    return [{"id": str(op["_id"]), "qps_id": op.get("qps_id", ""), "name": op.get("operator_name", op.get("name", "")), "pno": op.get("pno", ""), "qualification_level": op.get("qualification_level", ""), "status": op.get("status", "Active")} for op in operators]

@app.get("/erp/operators/{operator_id}/wes")
async def get_operator_wes(operator_id: str, current_user: dict = Depends(get_current_user)):
    try:
        from database import get_database
        db = get_database()

        op = await get_operators_collection().find_one(
            {"_id": ObjectId(operator_id) if ObjectId.is_valid(operator_id) else operator_id}
        )
        if not op:
            raise HTTPException(status_code=404, detail="Operator not found")

        op_qps = op.get("qps_id", "")
        station_id = op.get("station_id", "")
        if not station_id and op.get("user_id"):
            # Fallback for records where station_id is only present on assignment docs.
            a = await db.operator_assignments.find_one(
                {"operator_user_id": str(op.get("user_id")), "qps_id": op_qps}
            )
            if a:
                station_id = a.get("station_id", "")
        if not station_id:
            raise HTTPException(status_code=400, detail="Operator has no station assignment")

        # Normalize station id for mixed schemas (ObjectId/string).
        station_variants: List = [station_id]
        if isinstance(station_id, str) and ObjectId.is_valid(station_id):
            station_variants.append(ObjectId(station_id))
        if isinstance(station_id, ObjectId):
            station_variants.append(str(station_id))

        # Prefer operator-specific mappings; fallback to station-level mappings.
        op_ids = [operator_id, str(op.get("_id", "")), str(op.get("user_id", ""))]
        map_query = {
            "station_id": {"$in": station_variants},
            "status": {"$in": ["active", "draft"]},
            "operator_id": {"$in": [x for x in op_ids if x]}
        }
        assigned_maps = await db.gspas_station_map.find(map_query).sort("sequence", 1).to_list(200)
        if not assigned_maps:
            assigned_maps = await db.gspas_station_map.find({
                "station_id": {"$in": station_variants},
                "status": {"$in": ["active", "draft"]}
            }).sort("sequence", 1).to_list(200)

        # Build unique gspas set preserving sequence order.
        gspas_ids = []
        seen_gspas = set()
        for m in assigned_maps:
            gid = str(m.get("gspas_id", "") or "")
            if gid and gid not in seen_gspas:
                seen_gspas.add(gid)
                gspas_ids.append(gid)

        result = []
        for gid in gspas_ids:
            try:
                gid_variants: List = [gid]
                if ObjectId.is_valid(gid):
                    gid_variants.append(ObjectId(gid))
                gspas = await db.gspas.find_one({"_id": ObjectId(gid)}) if ObjectId.is_valid(gid) else None
                if not gspas:
                    continue

                # Find latest creator-uploaded WES for this station+qps+gspas.
                v_query = {
                    "gspas_id": {"$in": gid_variants},
                    "station_id": {"$in": station_variants}
                }
                if op_qps:
                    v_query["qps_id"] = op_qps
                video = await get_videos_collection().find_one(
                    {**v_query, "review_status": "approved"},
                    sort=[("uploaded_at", -1)]
                )
                if not video:
                    video = await get_videos_collection().find_one(v_query, sort=[("uploaded_at", -1)])
                if not video:
                    # Fallback for version upgrades: reuse existing video by WES number
                    # (where creators used gspas_number as wes_number previously).
                    wes_no = gspas.get("gspas_number", "")
                    if wes_no:
                        video = await get_videos_collection().find_one({
                            "wes_number": wes_no,
                            "station_id": {"$in": station_variants}
                        }, sort=[("uploaded_at", -1)])
                    if not video and wes_no:
                        video = await get_videos_collection().find_one(
                            {"wes_number": wes_no},
                            sort=[("uploaded_at", -1)]
                        )

                elem_count = await db.gspas_elements_v2.count_documents({
                    "$or": [{"gspas_id": gid}, {"gspas_id": ObjectId(gid)}] if ObjectId.is_valid(gid) else [{"gspas_id": gid}]
                })

                if video:
                    result.append({
                        "id": str(video["_id"]),
                        "video_id": str(video["_id"]),
                        "is_virtual": False,
                        "has_video": True,
                        "wes_number": video.get("wes_number", gspas.get("gspas_number", "")),
                        "description": video.get("description", gspas.get("process_title", "")),
                        "gspas_id": gid,
                        "gspas_number": gspas.get("gspas_number", ""),
                        "department": video.get("department", ""),
                        "area": video.get("area", ""),
                        "model": video.get("model", ""),
                        "care_point": video.get("care_point", ""),
                        "station_number": op.get("station_number", ""),
                        "qps_id": op_qps,
                        "elements_count": elem_count
                    })
                else:
                    # Virtual WES row: element structure is available, video pending upload.
                    result.append({
                        "id": f"virtual:{gid}",
                        "video_id": None,
                        "is_virtual": True,
                        "has_video": False,
                        "wes_number": gspas.get("gspas_number", ""),
                        "description": gspas.get("process_title", ""),
                        "gspas_id": gid,
                        "gspas_number": gspas.get("gspas_number", ""),
                        "department": "",
                        "area": "",
                        "model": "",
                        "care_point": "",
                        "station_number": op.get("station_number", ""),
                        "qps_id": op_qps,
                        "elements_count": elem_count
                    })
            except Exception:
                logger.exception("Skipping malformed gspas mapping row in /erp/operators/{operator_id}/wes")
                continue

        return result
    except HTTPException:
        raise
    except Exception:
        logger.exception("Unhandled error in /erp/operators/{operator_id}/wes")
        return []

@app.get("/erp/wes/{wes_number}")
async def get_wes_by_number(wes_number: str, current_user: dict = Depends(get_current_user)):
    video = await get_videos_collection().find_one({"wes_number": wes_number})
    if not video: raise HTTPException(status_code=404, detail=f"WES {wes_number} not found")
    return {"id": str(video["_id"]), "wes_number": video.get("wes_number", ""), "description": video.get("description", "")}

# ==================== ADMIN API ENDPOINTS ====================

def require_admin(current_user: dict = Depends(get_current_user)):
    if current_user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return current_user

@app.get("/admin/overview")
async def admin_overview(current_user: dict = Depends(require_admin)):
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
    for role in ["creator", "approver", "auditor", "user"]:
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
async def admin_get_users(role: str, current_user: dict = Depends(require_admin)):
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
        # gemini.py stores user_id (ObjectId string) in uploaded_by field
        videos_count   = await videos_col.count_documents({"uploaded_by": uid})
        edits_count    = await edit_col.count_documents({"edited_by": uid})
        comments_count = await comments_col.count_documents({"approver_id": uid})
        stats[uid] = {"videos": videos_count, "edits": edits_count, "comments": comments_count}

    for u in users:
        u.pop("password_hash", None)

    return {"users": users, "stats": stats}

@app.get("/admin/user-activity/{user_id}")
async def admin_user_activity(user_id: str, current_user: dict = Depends(require_admin)):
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
async def admin_edit_logs(limit: int = 100, current_user: dict = Depends(require_admin)):
    """Return system-wide edit logs enriched with step and video context."""
    edit_col   = get_edit_logs_collection()
    steps_col  = get_video_steps_collection()
    videos_col = get_videos_collection()
    logs = []
    async for log in edit_col.find({}).sort("edited_at", -1).limit(limit):
        doc = serialize_doc(log)
        # Enrich with step + video metadata
        step_id = log.get("step_id")
        if step_id:
            try:
                step = await steps_col.find_one({"_id": step_id})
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
async def admin_all_videos(current_user: dict = Depends(require_admin)):
    """Return all WES videos in the system with step counts and station info.
    PERF FIX: Uses aggregation pipeline to avoid N+1 DB queries for step counts.
    """
    videos_col   = get_videos_collection()
    stations_col = get_stations_collection()

    # Single aggregation: join step counts and strip heavy fields in one pass
    pipeline = [
        {"$sort": {"uploaded_at": -1}},
        {"$limit": 200},
        {
            "$lookup": {
                "from": "video_steps",
                "localField": "_id",
                "foreignField": "video_id",
                "as": "_step_docs"
            }
        },
        {
            "$addFields": {
                "step_count": {"$size": "$_step_docs"}
            }
        },
        {
            "$project": {
                "_step_docs": 0,
                "transcript": 0,
                "transcript_translations": 0,
                "steps": 0
            }
        }
    ]

    raw_videos = await videos_col.aggregate(pipeline).to_list(200)

    # Bulk-fetch all unique station IDs in one query
    station_ids = list({v.get("station_id") for v in raw_videos if v.get("station_id")})
    station_map = {}
    for sid in station_ids:
        try:
            st = await stations_col.find_one({"_id": ObjectId(sid) if ObjectId.is_valid(sid) else sid})
            if st:
                station_map[sid] = st
        except Exception:
            pass

    videos = []
    for v in raw_videos:
        doc = serialize_doc(v)
        station_id = v.get("station_id", "")
        st = station_map.get(station_id)
        doc["station_number"] = st.get("station_number", "") if st else ""
        doc["station_name"]   = st.get("station_name", "") if st else ""
        videos.append(doc)

    return {"videos": videos, "total": len(videos)}

@app.get("/admin/video-detail/{video_id}")
async def admin_video_detail(video_id: str, current_user: dict = Depends(require_admin)):
    """Return full WES detail for admin view - includes all steps with multilingual content."""
    videos_col   = get_videos_collection()
    steps_col    = get_video_steps_collection()
    stations_col = get_stations_collection()
    comments_col = get_comments_collection()
    edit_col     = get_edit_logs_collection()

    video = None
    if ObjectId.is_valid(video_id):
        video = await videos_col.find_one({"_id": ObjectId(video_id)})
    if not video:
        video = await videos_col.find_one({"wes_number": video_id})
    if not video:
        raise HTTPException(status_code=404, detail="Video not found")

    station = None
    station_id = video.get("station_id", "")
    if station_id:
        try:
            station = await stations_col.find_one({"_id": ObjectId(station_id) if ObjectId.is_valid(station_id) else station_id})
        except Exception:
            pass

    steps = await steps_col.find({"video_id": video["_id"]}).sort("step_number", 1).to_list(1000)
    step_ids = [s["_id"] for s in steps]

    # Get comments per step
    all_comments = await comments_col.find({"step_id": {"$in": step_ids}}).to_list(1000) if step_ids else []
    comments_by_step = {}
    for c in all_comments:
        sid = str(c["step_id"])
        if sid not in comments_by_step:
            comments_by_step[sid] = []
        comments_by_step[sid].append({
            "id": str(c["_id"]), "comment": c.get("comment", ""),
            "by": c.get("approver_name", ""), "is_flagged": c.get("is_flagged", False),
            "created_at": c["created_at"].isoformat() if hasattr(c.get("created_at"), "isoformat") else str(c.get("created_at", ""))
        })

    # Get edit count per step
    edit_counts = {}
    async for log in edit_col.find({"step_id": {"$in": step_ids}}):
        sid = str(log["step_id"])
        edit_counts[sid] = edit_counts.get(sid, 0) + 1

    steps_out = []
    for s in steps:
        sid = str(s["_id"])
        steps_out.append({
            "_id": sid,
            "step_number": s.get("step_number"),
            "start_time": s.get("start_time", 0),
            "end_time": s.get("end_time", 0),
            "what": s.get("what", {}),
            "how": s.get("how", {}),
            "why": s.get("why", {}),
            "segment_video_path": s.get("segment_video_path", ""),
            "thumbnail_path": s.get("thumbnail_path", ""),
            "audit_status": s.get("audit_status", ""),
            "audited_by": s.get("auditor_name", ""),
            "audited_at": s["audited_at"].isoformat() if hasattr(s.get("audited_at"), "isoformat") else s.get("audited_at", ""),
            "comments": comments_by_step.get(sid, []),
            "edit_count": edit_counts.get(sid, 0)
        })

    return {
        "id": str(video["_id"]),
        "wes_number": video.get("wes_number", ""),
        "description": video.get("description", ""),
        "filename": video.get("filename", ""),
        "video_path": video.get("video_path", ""),
        "detected_language": video.get("detected_language", "multilingual"),
        "review_status": video.get("review_status", ""),
        "uploaded_at": video["uploaded_at"].isoformat() if hasattr(video.get("uploaded_at"), "isoformat") else str(video.get("uploaded_at", "")),
        "uploaded_by": video.get("uploaded_by", ""),
        "station_number": station.get("station_number", "") if station else "",
        "station_name": station.get("station_name", "") if station else "",
        "steps": steps_out,
        "step_count": len(steps_out),
        "fmea": video.get("fmea", [])
    }


# ==================== STATION INTELLIGENCE ====================

@app.get("/admin/stations-grid")
async def admin_stations_grid(current_user: dict = Depends(require_admin)):
    """
    Returns summary card data for all 25 stations for the 5x5 grid.
    Each station: total_wes, wes_done, wes_approved, flagged, operators, avg_training_pct
    """
    stations_col  = get_stations_collection()
    elements_col  = get_elements_collection()
    videos_col    = get_videos_collection()
    operators_col = get_operators_collection()
    progress_col  = get_user_progress_collection()
    steps_col     = get_video_steps_collection()
    comments_col  = get_comments_collection()

    stations = await stations_col.find({}).sort("station_number", 1).to_list(None)
    result = []

    for st in stations:
        sid = str(st["_id"])
        snum = st.get("station_number", "")

        # Total planned processes (elements)
        total_processes = await elements_col.count_documents({"station_id": sid})

        # WES with actual videos uploaded
        wes_done = await videos_col.count_documents({"station_id": sid})

        # Approved WES
        wes_approved = await videos_col.count_documents({"station_id": sid, "review_status": "approved"})

        # Flagged WES
        wes_flagged = await videos_col.count_documents({"station_id": sid, "review_status": "flagged"})

        # Operator count
        op_count = await operators_col.count_documents({"station_id": sid})

        # Training progress: get all videos for this station, then check progress
        videos = await videos_col.find({"station_id": sid}, {"_id": 1}).to_list(None)
        vid_ids = [v["_id"] for v in videos]

        trained_count = 0
        total_user_wes_pairs = 0

        # Get all users who could be trained at this station (operators linked + general users)
        operators = await operators_col.find({"station_id": sid}).to_list(None)
        user_ids_at_station = list(set([op.get("user_id", "") for op in operators if op.get("user_id")]))

        if vid_ids and user_ids_at_station:
            for uid in user_ids_at_station:
                for vid_id in vid_ids:
                    total_user_wes_pairs += 1
                    # Check if all steps of this video are completed by user
                    steps = await steps_col.find({"video_id": vid_id}, {"_id": 1}).to_list(None)
                    if not steps:
                        continue
                    step_ids = [s["_id"] for s in steps]
                    completed = await progress_col.count_documents({
                        "user_id": uid,
                        "step_id": {"$in": step_ids},
                        "completed": True
                    })
                    if completed >= len(step_ids):
                        trained_count += 1

        avg_training = round((trained_count / total_user_wes_pairs * 100), 1) if total_user_wes_pairs > 0 else 0

        # Health score: simple composite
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
            "station_number":  snum,
            "station_name":    st.get("station_name", ""),
            "line":            st.get("line", ""),
            "status":          st.get("status", "Active"),
            "total_processes": total_processes,
            "wes_done":        wes_done,
            "wes_pending":     total_processes - wes_done,
            "wes_approved":    wes_approved,
            "wes_flagged":     wes_flagged,
            "operator_count":  op_count,
            "avg_training_pct": avg_training,
            "health":          health,
        })

    return {"stations": result, "total": len(result)}


@app.get("/admin/station-intelligence/{station_id}")
async def admin_station_intelligence(station_id: str, current_user: dict = Depends(require_admin)):
    """
    Full drill-down for a single station:
    gspas ? QPS (operators) ? WES list with training%, status, audit, comments
    """
    stations_col  = get_stations_collection()
    gspas_col     = get_gspas_collection()
    elements_col  = get_elements_collection()
    videos_col    = get_videos_collection()
    steps_col     = get_video_steps_collection()
    operators_col = get_operators_collection()
    progress_col  = get_user_progress_collection()
    comments_col  = get_comments_collection()
    users_col     = get_users_collection()

    # Fetch station
    try:
        station = await stations_col.find_one({"_id": ObjectId(station_id) if ObjectId.is_valid(station_id) else station_id})
    except Exception:
        station = None
    if not station:
        station = await stations_col.find_one({"station_number": station_id})
    if not station:
        raise HTTPException(status_code=404, detail="Station not found")

    sid = str(station["_id"])

    # Fetch all operators at this station
    operators = await operators_col.find({"station_id": sid}).sort("qps_id", 1).to_list(None)
    operator_user_ids = [op.get("user_id", "") for op in operators if op.get("user_id")]

    # Also fetch regular users linked to this station (if they have station_id field)
    regular_users = await users_col.find({
        "role": "user",
        "station_id": sid
    }).to_list(None)
    # Combine unique user_ids
    all_user_ids_at_station = list(set(operator_user_ids + [str(u["_id"]) for u in regular_users]))

    # Fetch GSPAS assignments for this station (NEW: Use gspas_station_map)
    from database import get_database
    db = get_database()
    
    gspas_maps = await db.gspas_station_map.find({"station_id": ObjectId(sid)}).to_list(None)
    gspas_map = {}  # gspas_id_str -> gspas doc
    gspas_to_elements = {}  # gspas_id_str -> [gspas_elements_v2]
    
    # For each GSPAS assigned to this station
    for gm in gspas_maps:
        gspas_id = gm.get("gspas_id")
        if not gspas_id:
            continue
            
        gspas_id_str = str(gspas_id)
        
        # Fetch GSPAS document
        try:
            g = await gspas_col.find_one({"_id": ObjectId(gspas_id) if ObjectId.is_valid(str(gspas_id)) else gspas_id})
            if g:
                gspas_map[gspas_id_str] = g
        except Exception:
            pass
        
        # Fetch GSPAS elements (0010, 0020, 0050, etc.)
        gspas_elems = await db.gspas_elements_v2.find({"gspas_id": gspas_id_str}).sort("sort_no", 1).to_list(None)
        if gspas_elems:
            gspas_to_elements[gspas_id_str] = gspas_elems
    
    # Fallback: if no GSPAS maps, try generic elements
    if not gspas_maps:
        elements = await elements_col.find({"station_id": sid}).sort("wes_number", 1).to_list(None)
        for elem in elements:
            gid = str(elem.get("gspas_id", "")) or "none"
            if gid not in gspas_to_elements:
                gspas_to_elements[gid] = []
            gspas_to_elements[gid].append(elem)
        
        for gid in list(gspas_to_elements.keys()):
            if gid and gid != "none":
                try:
                    g = await gspas_col.find_one({"_id": ObjectId(gid) if ObjectId.is_valid(gid) else gid})
                    if g:
                        gspas_map[gid] = g
                except Exception:
                    pass

    # Fetch all videos for this station
    videos_list = await videos_col.find({"station_id": sid}).to_list(None)
    videos_by_wes = {v.get("wes_number", ""): v for v in videos_list}
    videos_by_elem = {v.get("element_id", ""): v for v in videos_list}
    # Index videos by gspas_id and elem_no for GSPAS elements
    videos_by_gspas_elem = {}
    for v in videos_list:
        gid = v.get("gspas_id", "")
        elem_no = v.get("elem_no", "")
        if gid and elem_no:
            key = f"{gid}_{elem_no}"
            videos_by_gspas_elem[key] = v

    # Build gspas ? QPS ? WES tree
    gspas_tree = []

    for gid, elems in gspas_to_elements.items():
        g_doc = gspas_map.get(gid, {})
        gspas_label = g_doc.get("gspas_number", "gspas") if g_doc else "Unassigned"
        g_model     = g_doc.get("model", "")
        g_variant   = g_doc.get("variant", "")
        g_revision  = g_doc.get("revision", "")

        # For this gspas, group WES by operator (QPS)
        # Each QPS operator is responsible for WES at this station
        # Map: operator -> list of WES under this gspas
        # Since all operators see all WES at a station, we show each QPS with all WES

        qps_rows = []
        for op in operators:
            qps_id   = op.get("qps_id", "")
            op_name  = op.get("name", "")
            op_uid   = op.get("user_id", "")
            op_level = op.get("qualification_level", "")

            wes_rows = []
            for elem in elems:
                # Support both GSPAS elements (elem_no) and generic elements (wes_number)
                elem_no = elem.get("elem_no")  # GSPAS element code like 0020, 0050
                wes_no = elem.get("wes_number", "")  # Generic element WES number
                
                # Use elem_no if available (GSPAS elements), otherwise wes_no
                display_no = elem_no or wes_no
                elem_id = str(elem.get("_id", "")) if "_id" in elem else f"{gid}_{elem_no}"
                
                # Support both elem_text (GSPAS) and description (generic)
                desc = elem.get("elem_text") or elem.get("description", "")

                # Check if video exists - try multiple identifiers
                video = None
                if elem_no and gid:
                    # Try GSPAS element lookup
                    video_key = f"{gid}_{elem_no}"
                    video = videos_by_gspas_elem.get(video_key)
                
                if not video and wes_no:
                    # Try generic element lookup
                    video = videos_by_wes.get(wes_no)
                
                if not video and "_id" in elem:
                    # Try by element ID
                    video = videos_by_elem.get(elem_id)

                if not video:
                    # No video uploaded yet
                    wes_rows.append({
                        "elem_no":        display_no,
                        "elem_id":        elem_id,
                        "description":    desc,
                        "status":         "not_started",
                        "status_label":   " Not Started",
                        "has_video":      False,
                        "video_id":       None,
                        "review_status":  "",
                        "step_count":     0,
                        "is_corrected":   False,
                        "last_audit":     "",
                        "last_auditor":   "",
                        "audit_status":   "not_audited",
                        "flagged_count":  0,
                        "trained":        False,
                        "training_pct":   0,
                        "trained_users":  0,
                        "total_users":    len(all_user_ids_at_station),
                        "uploaded_at":    "",
                    })
                    continue

                vid_id     = video["_id"]
                vid_id_str = str(vid_id)
                review     = video.get("review_status", "pending")
                is_corr    = video.get("is_corrected", False)
                last_audit = video.get("last_audit_date", "")
                last_auditor = video.get("last_auditor", "")

                # Derive enriched status
                if review == "approved":
                    status = "approved"
                    status_label = " Approved"
                elif review == "flagged":
                    status = "flagged"
                    status_label = " Correction Needed"
                elif review == "pending" and is_corr:
                    status = "resubmitted"
                    status_label = " Awaiting Re-review"
                elif review == "pending":
                    status = "pending"
                    status_label = " Pending Review"
                else:
                    status = "pending"
                    status_label = " Pending Review"

                # Flagged comments count
                steps_for_vid = await steps_col.find({"video_id": vid_id}, {"_id": 1}).to_list(None)
                step_ids = [s["_id"] for s in steps_for_vid]
                flagged_count = 0
                if step_ids:
                    flagged_count = await comments_col.count_documents({
                        "step_id": {"$in": step_ids},
                        "is_flagged": True,
                        "addressed": {"$ne": True}
                    })

                # Training for this specific operator (op_uid) on this WES
                op_trained = False
                if op_uid and step_ids:
                    completed = await progress_col.count_documents({
                        "user_id": op_uid,
                        "step_id": {"$in": step_ids},
                        "completed": True
                    })
                    op_trained = completed >= len(step_ids)

                # Training count across ALL users at station for this WES
                trained_users = 0
                if step_ids and all_user_ids_at_station:
                    for uid in all_user_ids_at_station:
                        completed = await progress_col.count_documents({
                            "user_id": uid,
                            "step_id": {"$in": step_ids},
                            "completed": True
                        })
                        if completed >= len(step_ids):
                            trained_users += 1

                total_users = len(all_user_ids_at_station)
                training_pct = round(trained_users / total_users * 100, 1) if total_users > 0 else 0

                # Audit check: any step audited?
                audit_status = "not_audited"
                if step_ids:
                    audited_steps = await steps_col.count_documents({
                        "_id": {"$in": step_ids},
                        "audit_status": "approved"
                    })
                    if audited_steps == len(step_ids):
                        audit_status = "fully_audited"
                    elif audited_steps > 0:
                        audit_status = "partially_audited"

                last_audit_str = ""
                if last_audit:
                    try:
                        last_audit_str = last_audit.isoformat() if hasattr(last_audit, "isoformat") else str(last_audit)
                    except Exception:
                        last_audit_str = str(last_audit)

                uploaded_at_str = ""
                ua = video.get("uploaded_at")
                if ua:
                    try:
                        uploaded_at_str = ua.isoformat() if hasattr(ua, "isoformat") else str(ua)
                    except Exception:
                        uploaded_at_str = str(ua)

                wes_rows.append({
                    "elem_no":       display_no,
                    "elem_id":       elem_id,
                    "video_id":      vid_id_str,
                    "description":   desc,
                    "status":        status,
                    "status_label":  status_label,
                    "has_video":     True,
                    "review_status": review,
                    "step_count":    len(step_ids),
                    "is_corrected":  is_corr,
                    "last_audit":    last_audit_str,
                    "last_auditor":  last_auditor,
                    "audit_status":  audit_status,
                    "flagged_count": flagged_count,
                    "op_trained":    op_trained,
                    "trained_users": trained_users,
                    "total_users":   total_users,
                    "training_pct":  training_pct,
                    "uploaded_at":   uploaded_at_str,
                })

            # QPS summary stats
            wes_done_count    = sum(1 for w in wes_rows if w["has_video"])
            wes_approved_count = sum(1 for w in wes_rows if w["status"] == "approved")
            op_trained_count  = sum(1 for w in wes_rows if w.get("op_trained", False))

            qps_rows.append({
                "qps_id":              qps_id,
                "operator_name":       op_name,
                "operator_user_id":    op_uid,
                "qualification_level": op_level,
                "total_wes":           len(wes_rows),
                "wes_done":            wes_done_count,
                "wes_approved":        wes_approved_count,
                "op_trained_wes":      op_trained_count,
                "wes_list":            wes_rows,
            })

        # gspas summary
        all_wes_in_gspas = [w for q in qps_rows for w in q["wes_list"]]
        # De-duplicate by elem_no for gspas totals
        seen = set()
        unique_wes = []
        for w in all_wes_in_gspas:
            if w["elem_no"] not in seen:
                seen.add(w["elem_no"])
                unique_wes.append(w)

        gspas_tree.append({
            "gspas_id":      gid,
            "gspas_number":  gspas_label,
            "model":         g_model,
            "variant":       g_variant,
            "revision":      g_revision,
            "total_wes":     len(unique_wes),
            "wes_done":      sum(1 for w in unique_wes if w["has_video"]),
            "wes_approved":  sum(1 for w in unique_wes if w["status"] == "approved"),
            "qps_list":      qps_rows,
        })

    # Station-level totals
    all_unique_wes = []
    seen_wes = set()
    
    # Collect all elements from all GSPAS
    for gid, elems in gspas_to_elements.items():
        for elem in elems:
            # Use elem_no for GSPAS elements, wes_number for generic
            elem_no = elem.get("elem_no") or elem.get("wes_number") or ""
            if elem_no not in seen_wes:
                seen_wes.add(elem_no)
                
                # Try to find video
                video = None
                if elem.get("elem_no") and gid:
                    video_key = f"{gid}_{elem.get('elem_no')}"
                    video = videos_by_gspas_elem.get(video_key)
                if not video:
                    video = videos_by_wes.get(elem.get("wes_number", ""))
                
                all_unique_wes.append({
                    "has_video": bool(video),
                    "status": video.get("review_status", "") if video else "not_started"
                })

    total_wes      = len(all_unique_wes)
    total_done     = sum(1 for w in all_unique_wes if w["has_video"])
    total_approved = sum(1 for w in all_unique_wes if w["status"] == "approved")
    total_flagged  = sum(1 for w in all_unique_wes if w["status"] == "flagged")

    return {
        "station": {
            "id":             sid,
            "station_number": station.get("station_number", ""),
            "station_name":   station.get("station_name", ""),
            "line":           station.get("line", ""),
            "area":           station.get("area", ""),
            "status":         station.get("status", "Active"),
        },
        "summary": {
            "total_processes": total_wes,
            "wes_done":        total_done,
            "wes_pending":     total_wes - total_done,
            "wes_approved":    total_approved,
            "wes_flagged":     total_flagged,
            "operator_count":  len(operators),
            "total_users":     len(all_user_ids_at_station),
        },
        "gspas_tree": gspas_tree,
    }


# ==================== HTML PAGES ====================
@app.get("/")
async def root(): return FileResponse(os.path.join(static_dir, "login.html"))
@app.get("/login")
async def login_page(): return FileResponse(os.path.join(static_dir, "login.html"))
@app.get("/register")
async def register_page(): return FileResponse(os.path.join(static_dir, "register.html"))
@app.get("/creator")
async def creator_page(): return FileResponse(os.path.join(static_dir, "creator.html"))
@app.get("/approver")
async def approver_page(): return FileResponse(os.path.join(static_dir, "approver.html"))
@app.get("/auditor")
async def auditor_page(): return FileResponse(os.path.join(static_dir, "auditor.html"))

# ================================================================
#  OPERATOR MANAGEMENT - Admin APIs
# ================================================================

@app.get("/admin/operators-list")
async def admin_list_operators(current_user: dict = Depends(require_admin)):
    """List all users with is_operator: True"""
    users_col = get_users_collection()
    ops_col   = get_operators_collection()
    assign_col = get_operator_assignments_collection()

    cursor = users_col.find({"is_operator": True}).sort("username", 1)
    users  = await cursor.to_list(length=500)

    result = []
    for u in users:
        uid = str(u["_id"])
        # Get operator record (working station etc)
        op_rec = await ops_col.find_one({"user_id": uid})
        # Get assignment count
        asgn_count = await assign_col.count_documents({"operator_user_id": uid})
        # Get training completion count
        prog_col = get_user_progress_collection()
        trained_count = await prog_col.count_documents({"user_id": uid, "completed": True})

        result.append({
            "_id":            uid,
            "username":       u.get("username", ""),
            "full_name":      u.get("full_name", ""),
            "qps_id":         u.get("qps_id", op_rec.get("qps_id", "") if op_rec else ""),
            "station_number": op_rec.get("station_number", "") if op_rec else "",
            "station_name":   op_rec.get("station_name", "") if op_rec else "",
            "working_station_ids": op_rec.get("working_station_ids", []) if op_rec else [],
            "assignment_count": asgn_count,
            "trained_wes":    trained_count,
            "created_at":     u.get("created_at", "").isoformat() if hasattr(u.get("created_at", ""), 'isoformat') else "",
        })
    return {"operators": result, "total": len(result)}


@app.get("/admin/workers-list")
async def admin_list_workers(current_user: dict = Depends(require_admin)):
    """List all users who are NOT operators (is_operator: False/missing) and role=user"""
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
            "created_at":  u.get("created_at", "").isoformat() if hasattr(u.get("created_at", ""), 'isoformat') else "",
        })
    return {"workers": result, "total": len(result)}


@app.get("/admin/operator-assignments/{user_id}")
async def admin_get_operator_assignments(user_id: str, current_user: dict = Depends(require_admin)):
    """Get all training assignments + working stations for an operator"""
    assign_col  = get_operator_assignments_collection()
    stations_col = get_stations_collection()
    ops_col     = get_operators_collection()
    prog_col    = get_user_progress_collection()
    elem_col    = get_elements_collection()

    assignments = await assign_col.find({"operator_user_id": user_id}).to_list(length=500)
    op_rec = await ops_col.find_one({"user_id": user_id})
    working_station_ids = op_rec.get("working_station_ids", []) if op_rec else []

    # Enrich each assignment with training status
    enriched = []
    for a in assignments:
        a_id = str(a["_id"])
        station_name = a.get("station_name", "")
        qps_id = a.get("qps_id", "")

        # Get all WES for this QPS
        wes_list = await elem_col.find({"qps_id": qps_id}).to_list(length=200)
        total_wes = len(wes_list)
        trained_wes = 0
        for w in wes_list:
            wid = str(w.get("video_id", "") or w.get("_id", ""))
            prog = await prog_col.find_one({"user_id": user_id, "video_id": wid, "completed": True})
            if prog:
                trained_wes += 1

        enriched.append({
            "_id":          a_id,
            "station_id":   a.get("station_id", ""),
            "station_number": a.get("station_number", ""),
            "station_name": station_name,
            "qps_id":       qps_id,
            "deadline":     a.get("deadline", "").isoformat() if hasattr(a.get("deadline", ""), 'isoformat') else a.get("deadline", ""),
            "assigned_at":  a.get("assigned_at", "").isoformat() if hasattr(a.get("assigned_at", ""), 'isoformat') else "",
            "total_wes":    total_wes,
            "trained_wes":  trained_wes,
            "completed":    trained_wes >= total_wes and total_wes > 0,
        })

    return {
        "operator_user_id": user_id,
        "working_station_ids": working_station_ids,
        "assignments": enriched,
        "total": len(enriched),
    }


class OperatorAssignPayload(BaseModel):
    operator_user_id: str
    # List of {station_id, qps_id} dicts to assign for training
    training_assignments: List[Dict]
    # List of station_ids as working stations
    working_station_ids: List[str]
    # Optional deadline ISO string
    deadline: Optional[str] = None


@app.post("/admin/assign-operator")
async def admin_assign_operator(payload: OperatorAssignPayload,
                                current_user: dict = Depends(require_admin)):
    """Assign training QPS + working stations to an operator (replaces previous)"""
    assign_col   = get_operator_assignments_collection()
    ops_col      = get_operators_collection()
    stations_col = get_stations_collection()

    uid = payload.operator_user_id
    deadline_dt = None
    if payload.deadline:
        try:
            deadline_dt = datetime.fromisoformat(payload.deadline.replace("Z", "+00:00"))
        except Exception:
            deadline_dt = None

    # Resolve station names for each training assignment
    new_assignments = []
    for ta in payload.training_assignments:
        sid  = ta.get("station_id", "")
        qpsi = ta.get("qps_id", "")
        if not sid or not qpsi:
            continue
        try:
            station = await stations_col.find_one({"_id": ObjectId(sid)})
        except Exception:
            station = None
        new_assignments.append({
            "operator_user_id": uid,
            "station_id":    sid,
            "station_number": station.get("station_number", "") if station else "",
            "station_name":  station.get("station_name", "") if station else "",
            "qps_id":        qpsi,
            "deadline":      deadline_dt,
            "assigned_by":   current_user.get("username", "admin"),
            "assigned_at":   datetime.utcnow(),
        })

    # Replace ALL existing assignments for this operator
    await assign_col.delete_many({"operator_user_id": uid})
    if new_assignments:
        await assign_col.insert_many(new_assignments)

    # Update working_station_ids on the operator record
    await ops_col.update_one(
        {"user_id": uid},
        {"$set": {"working_station_ids": payload.working_station_ids,
                  "updated_at": datetime.utcnow()}},
        upsert=True
    )
    # Also persist on user record for quick lookup
    await get_users_collection().update_one(
        {"_id": ObjectId(uid)},
        {"$set": {"working_station_ids": payload.working_station_ids}}
    )

    return {
        "ok": True,
        "assigned": len(new_assignments),
        "working_stations": len(payload.working_station_ids),
    }


@app.delete("/admin/operator-assignments/{assignment_id}")
async def admin_delete_assignment(assignment_id: str,
                                  current_user: dict = Depends(require_admin)):
    assign_col = get_operator_assignments_collection()
    try:
        r = await assign_col.delete_one({"_id": ObjectId(assignment_id)})
        return {"ok": r.deleted_count > 0}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


# -- Stations + QPS list for the assign modal ----------------------
@app.get("/admin/stations-for-assign")
async def admin_stations_for_assign(current_user: dict = Depends(require_admin)):
    """All stations with their QPS list - used by the ASSIGN modal"""
    try:
        stations_col = get_stations_collection()
        ops_col = get_operators_collection()

        stations = await stations_col.find({}).sort("station_code", 1).to_list(length=200)
        result = []
        for st in stations:
            sid = str(st["_id"])
            # All QPS for this station (from operators collection)
            ops = await ops_col.find({"station_id": sid}).sort("qps_id", 1).to_list(length=100)
            qps_list = [{"qps_id": o.get("qps_id", ""), "operator_name": o.get("operator_name", o.get("name", ""))} for o in ops]
            result.append({
                "id":             sid,
                "station_number": st.get("station_code", st.get("station_number", "")),
                "station_name":   st.get("name", st.get("station_name", "")),
                "line_code":      st.get("line_code", ""),
                "qps_list":       qps_list,
            })
        return {"stations": result}
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"stations-for-assign error: {str(e)}")


# -- User-facing: get my assignments (for operator training mode) ---
@app.get("/user/my-assignments")
async def user_my_assignments(current_user: dict = Depends(get_current_user)):
    """Returns the operator's assigned stations/QPS for training mode filter"""
    # current_user is the SESSION doc - it only has user_id/username/role.
    # We MUST look up the real user record to get is_operator.
    real_user_id = current_user.get("user_id", "")
    if not real_user_id:
        return {"is_operator": False, "assignments": [], "working_station_ids": []}

    users_col = get_users_collection()
    try:
        real_user = await users_col.find_one({"_id": ObjectId(real_user_id)})
    except Exception:
        real_user = None

    is_op = bool(real_user.get("is_operator", False)) if real_user else False
    if not is_op:
        # Workers see everything - return empty to signal no filter
        return {"is_operator": False, "assignments": [], "working_station_ids": []}

    uid = real_user_id   # operator_assignments stores operator_user_id = str(user._id)

    assign_col = get_operator_assignments_collection()
    ops_col    = get_operators_collection()

    assignments = await assign_col.find({"operator_user_id": uid}).to_list(length=500)
    op_rec = await ops_col.find_one({"user_id": uid})
    working_station_ids = op_rec.get("working_station_ids", []) if op_rec else []
    deadline = None
    if assignments:
        # Use the earliest deadline if multiple
        dates = [a["deadline"] for a in assignments if a.get("deadline")]
        if dates:
            deadline = min(dates).isoformat()

    result = [
        {
            "station_id":    a.get("station_id", ""),
            "station_number": a.get("station_number", ""),
            "station_name":  a.get("station_name", ""),
            "qps_id":        a.get("qps_id", ""),
            "deadline":      a.get("deadline", "").isoformat() if hasattr(a.get("deadline", ""), 'isoformat') else "",
        }
        for a in assignments
    ]
    return {
        "is_operator":        True,
        "assignments":        result,
        "working_station_ids": working_station_ids,
        "deadline":           deadline,
    }


@app.get("/user")
async def user_page(): return FileResponse(os.path.join(static_dir, "user.html"))
@app.get("/admin")
async def admin_html_page(): return FileResponse(os.path.join(static_dir, "admin.html"))

# ==================== APQP MASTER WORKBOOK API ====================
from fastapi import Query

@app.get("/apqp/stations")
async def get_apqp_stations():
    from database import get_database
    db = get_database()
    # Aggregate to get Station and Station_Name mapping efficiently
    cursor = db.wes_master.aggregate([
        {"$group": {"_id": "$Station", "Station_Name": {"$first": "$Station_Name"}}},
        {"$sort": {"_id": 1}}
    ])
    stations = await cursor.to_list(100)
    return [{"id": s["_id"], "station_number": s["_id"], "station_name": s.get("Station_Name", "")} for s in stations]

@app.get("/apqp/wes/{station}")
async def get_apqp_wes_for_station(station: str, operator: Optional[str] = Query(None), language: Optional[str] = Query(None)):
    from database import get_database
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
async def get_apqp_steps(wes_no: str):
    from database import get_database
    db = get_database()
    records = await db.gspas_elements.find({"WES_No": wes_no}).sort("Step", 1).to_list(1000)
    return [{
        "gspas_No": r.get("gspas_No"), "WES_No": r.get("WES_No"), "Step": r.get("Step"),
        "Description": r.get("Description"), "Tool": r.get("Tool"), "Duration_Sec": r.get("Duration_Sec")
    } for r in records]

@app.get("/apqp/failure-modes/{gspas_no}")
async def get_apqp_failure_modes(gspas_no: str):
    from database import get_database
    db = get_database()
    records = await db.pfmea.find({"gspas_No": gspas_no}).sort("RPN", -1).to_list(1000)
    return [{
        "PFMEA_ID": r.get("PFMEA_ID"), "Failure_Mode": r.get("Failure_Mode"), "Effect": r.get("Effect"),
        "Severity": r.get("Severity"), "RPN": r.get("RPN"), "SC": r.get("SC")
    } for r in records]

@app.get("/apqp/failure-modes-by-step")
async def get_apqp_failure_modes_by_step(station_id: str, step: str):
    from database import get_database
    from bson import ObjectId
    db = get_database()

    st = await db.stations.find_one({"_id": ObjectId(station_id) if ObjectId.is_valid(station_id) else station_id})
    if not st: return []
    st_num = st.get("station_number", "")
    
    gspas_records = await db.gspas_elements.find({"Station": st_num}).to_list(100)
    matched_gspas = None
    for r in gspas_records:
        if str(r.get("Step")) == str(step) or f"{r.get('Step')}" == f"{float(step):g}" if step.replace('.','',1).isdigit() else False:
            matched_gspas = r.get("gspas_No")
            break
            
    if not matched_gspas: return []
        
    records = await db.pfmea.find({"gspas_No": matched_gspas}).sort("RPN", -1).to_list(1000)
    
    # Deduplicate by Failure_Mode & Limit to 7 items 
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
        if len(deduped) >= 7:
            break
            
    return deduped

@app.get("/apqp/controls/{pfmea_id}")
async def get_apqp_controls(pfmea_id: str):
    from database import get_database
    db = get_database()
    records = await db.control_plan.find({"PFMEA_ID": pfmea_id}).to_list(1000)
    
    # Deduplicate by Characteristic & Limit to 8 items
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
        if len(deduped) >= 8:
            break
            
    return deduped
# ==================== END APQP MASTER WORKBOOK API ====================

# ==================== PFMEA & CONTROL PLAN BUILDER AI ====================

@app.post("/apqp/builder/suggest-failure-modes")
async def suggest_failure_modes(req: FailureModeSuggestionRequest):
    from database import get_ai_suggestions_collection
    col = get_ai_suggestions_collection()
    context_key = req.element_text.strip().lower()
    
    # Check history
    history = await col.find({"context_key": context_key, "type": "failure_modes"}).to_list(100)
    existing_fms = []
    for h in history:
        for s in h.get("suggestions", []):
            existing_fms.append(s.get("failure_mode"))

    if not req.refresh and history:
        # Return all unique previous suggestions combined
        merged = []
        seen = set()
        for h in history:
            for s in h.get("suggestions", []):
                if s["failure_mode"] not in seen:
                    merged.append(s)
                    seen.add(s["failure_mode"])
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
    Keep suggestions professional and industry-standard.
    Return ONLY valid JSON.
    """
    try:
        _fm_model = GenerativeModel(GEMINI_MODEL)
        response = await _fm_model.generate_content_async(
            prompt,
            generation_config=GenerationConfig(response_mime_type="application/json")
        )
        data = json.loads(response.text)
        # Persistent storage
        await col.insert_one({
            "context_key": context_key,
            "type": "failure_modes",
            "suggestions": data.get("suggestions", []),
            "created_at": datetime.utcnow()
        })
        return data
    except Exception as e:
        logger.error(f"Suggest FM Error: {e}")
        return {"suggestions": []}

@app.post("/apqp/builder/suggest-causes")
async def suggest_causes(req: CauseSuggestionRequest):
    from database import get_ai_suggestions_collection
    col = get_ai_suggestions_collection()
    context_key = f"{req.element_text.strip().lower()}|FM:{req.failure_mode.strip().lower()}"
    
    history = await col.find({"context_key": context_key, "type": "causes"}).to_list(100)
    existing_causes = []
    for h in history:
        for s in h.get("suggestions", []):
            existing_causes.append(s.get("cause"))

    if not req.refresh and history:
        merged = []
        seen = set()
        for h in history:
            for s in h.get("suggestions", []):
                if s["cause"] not in seen:
                    merged.append(s)
                    seen.add(s["cause"])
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
        _cause_model = GenerativeModel(GEMINI_MODEL)
        response = await _cause_model.generate_content_async(
            prompt,
            generation_config=GenerationConfig(response_mime_type="application/json")
        )
        data = json.loads(response.text)
        await col.insert_one({
            "context_key": context_key,
            "type": "causes",
            "suggestions": data.get("suggestions", []),
            "created_at": datetime.utcnow()
        })
        return data
    except Exception as e:
        logger.error(f"Suggest Causes Error: {e}")
        return {"suggestions": []}

@app.post("/apqp/builder/suggest-controls")
async def suggest_controls(req: ControlSuggestionRequest):
    from database import get_ai_suggestions_collection
    col = get_ai_suggestions_collection()
    context_key = f"{req.element_text.strip().lower()}|FM:{req.failure_mode.strip().lower()}|CAUSE:{req.cause.strip().lower()}"
    
    history = await col.find({"context_key": context_key, "type": "controls"}).to_list(100)
    existing_p = []
    existing_d = []
    for h in history:
        for s in h.get("prevention", []): existing_p.append(s)
        for s in h.get("detection", []): existing_d.append(s)

    if not req.refresh and history:
        p_merged = list(set(existing_p))
        d_merged = list(set(existing_d))
        return {"prevention": p_merged, "detection": d_merged}

    avoid_clause = ""
    if existing_p or existing_d:
        avoid_clause = f"\nSTRICTLY DIFFERENT CONTROL PLANS. DO NOT use these previously suggested prevention/detection methods: {', '.join(existing_p + existing_d)}"
    
    prompt = f"""
    For the following root cause and failure mode in a manufacturing element, suggest potential PREVENTION and DETECTION controls.
    
    Element: {req.element_text}
    Failure Mode: {req.failure_mode}
    Cause: {req.cause}
    {avoid_clause}
    
    Return a JSON object with two lists: "prevention" and "detection".
    Provide 3-5 high-quality engineering control methods for each.
    Return ONLY valid JSON.
    """
    try:
        _ctrl_model = GenerativeModel(GEMINI_MODEL)
        response = await _ctrl_model.generate_content_async(
            prompt,
            generation_config=GenerationConfig(response_mime_type="application/json")
        )
        data = json.loads(response.text)
        await col.insert_one({
            "context_key": context_key,
            "type": "controls",
            "prevention": data.get("prevention", []),
            "detection": data.get("detection", []),
            "created_at": datetime.utcnow()
        })
        return data
    except Exception as e:
        logger.error(f"Suggest Controls Error: {e}")
        return {"prevention": [], "detection": []}

@app.post("/apqp/builder/save")
async def save_pfmea(req: PFMEABuilderSaveRequest):
    from database import get_pfmea_details_collection, get_control_plan_details_collection
    pfmea_col = get_pfmea_details_collection()
    cp_col = get_control_plan_details_collection()
    
    try:
        for row in req.rows:
            pfmea_doc = {
                "element_id": req.element_id,
                "wes_number": req.wes_number,
                "failure_mode": row.failure_mode,
                "effect": row.effect,
                "cause": row.cause,
                "severity": row.severity,
                "occurrence": row.occurrence,
                "detection": row.detection_rating,
                "rpn": row.rpn,
                "created_at": datetime.utcnow()
            }
            res = await pfmea_col.insert_one(pfmea_doc)
            pfmea_id = str(res.inserted_id)
            
            cp_doc = {
                "pfmea_id": pfmea_id,
                "element_id": req.element_id,
                "wes_number": req.wes_number,
                "prevention": row.prevention,
                "detection": row.detection,
                "created_at": datetime.utcnow()
            }
            await cp_col.insert_one(cp_doc)
            
        return {"status": "success", "message": "PFMEA and Control Plan saved."}
    except Exception as e:
        logger.error(f"Save PFMEA Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# ====================================================================================
# FEATURE 1 - MASTER DATA FOUNDATION: Lines, Models, Stations CRUD
# ====================================================================================
from database import get_lines_collection, get_models_collection

# --- Pydantic models ----------------------------------------------------------------
class LineCreate(BaseModel):
    line_code: str
    name: str
    plant: str = "Pimpri"
    status: str = "active"

class LineUpdate(BaseModel):
    name: Optional[str] = None
    plant: Optional[str] = None
    status: Optional[str] = None

class ModelCreate(BaseModel):
    model_code: str
    name: str
    family: str
    line_codes: List[str] = ["L1", "L2"]
    status: str = "active"

class ModelUpdate(BaseModel):
    name: Optional[str] = None
    family: Optional[str] = None
    line_codes: Optional[List[str]] = None
    status: Optional[str] = None

class StationCreate(BaseModel):
    station_code: str
    station_number: str
    name: str
    line_code: str
    status: str = "active"

class StationUpdate(BaseModel):
    name: Optional[str] = None
    line_code: Optional[str] = None
    status: Optional[str] = None

# --- Helper: allow admin + creator -------------------------------------------------
def require_admin_or_creator(current_user: dict):
    if current_user["role"] not in ["admin", "creator"]:
        raise HTTPException(status_code=403, detail="Admin or Creator access required")

# --- LINES -------------------------------------------------------------------------
@app.get("/erp/lines")
async def erp_get_lines(current_user: dict = Depends(get_current_user)):
    col = get_lines_collection()
    lines = await col.find({}).sort("line_code", 1).to_list(100)
    return [serialize_doc(l) for l in lines]

@app.post("/erp/lines", status_code=201)
async def erp_create_line(data: LineCreate, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    col = get_lines_collection()
    if await col.find_one({"line_code": data.line_code}):
        raise HTTPException(status_code=400, detail=f"Line code '{data.line_code}' already exists")
    doc = {**data.dict(), "created_at": datetime.utcnow()}
    result = await col.insert_one(doc)
    return serialize_doc(await col.find_one({"_id": result.inserted_id}))

@app.put("/erp/lines/{line_id}")
async def erp_update_line(line_id: str, data: LineUpdate, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    col = get_lines_collection()
    updates = {k: v for k, v in data.dict().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    updates["updated_at"] = datetime.utcnow()
    await col.update_one({"_id": ObjectId(line_id)}, {"$set": updates})
    return serialize_doc(await col.find_one({"_id": ObjectId(line_id)}))

@app.delete("/erp/lines/{line_id}")
async def erp_delete_line(line_id: str, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    col = get_lines_collection()
    line = await col.find_one({"_id": ObjectId(line_id)})
    if line:
        st_count = await get_stations_collection().count_documents({"line_code": line.get("line_code")})
        if st_count > 0:
            raise HTTPException(status_code=409, detail=f"Line has {st_count} stations")
    result = await col.delete_one({"_id": ObjectId(line_id)})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Line not found")
    return {"message": "Line deleted"}

@app.get("/erp/lines/{line_id}/stations")
async def erp_line_stations(line_id: str, current_user: dict = Depends(get_current_user)):
    """Lookup: all stations belonging to a line (by line_id or line_code)"""
    col_lines = get_lines_collection()
    col_st = get_stations_collection()
    # Accept either ObjectId or line_code as line_id param
    if ObjectId.is_valid(line_id):
        line = await col_lines.find_one({"_id": ObjectId(line_id)})
        line_code = line["line_code"] if line else None
    else:
        line_code = line_id
    stations = await col_st.find({"line_code": line_code}).sort("station_code", 1).to_list(100)
    return [serialize_doc(s) for s in stations]

# --- MODELS ------------------------------------------------------------------------
@app.get("/erp/models")
async def erp_get_models(current_user: dict = Depends(get_current_user)):
    col = get_models_collection()
    models = await col.find({}).sort("model_code", 1).to_list(200)
    return [serialize_doc(m) for m in models]

@app.post("/erp/models", status_code=201)
async def erp_create_model(data: ModelCreate, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    col = get_models_collection()
    if await col.find_one({"model_code": data.model_code}):
        raise HTTPException(status_code=400, detail=f"Model code '{data.model_code}' already exists")
    doc = {**data.dict(), "created_at": datetime.utcnow()}
    result = await col.insert_one(doc)
    return serialize_doc(await col.find_one({"_id": result.inserted_id}))

@app.put("/erp/models/{model_id}")
async def erp_update_model(model_id: str, data: ModelUpdate, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    col = get_models_collection()
    updates = {k: v for k, v in data.dict().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    updates["updated_at"] = datetime.utcnow()
    await col.update_one({"_id": ObjectId(model_id)}, {"$set": updates})
    return serialize_doc(await col.find_one({"_id": ObjectId(model_id)}))

@app.delete("/erp/models/{model_id}")
async def erp_delete_model(model_id: str, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    col = get_models_collection()
    result = await col.delete_one({"_id": ObjectId(model_id)})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Model not found")
    return {"message": "Model deleted"}

@app.get("/erp/models/{model_id}/gspas")
async def erp_model_gspas(model_id: str, current_user: dict = Depends(get_current_user)):
    """Lookup: gspas records linked to this model (by model_code)"""
    from database import get_database
    col_models = get_models_collection()
    if ObjectId.is_valid(model_id):
        model = await col_models.find_one({"_id": ObjectId(model_id)})
        model_code = model["model_code"] if model else None
    else:
        model_code = model_id
    db = get_database()
    gspas = await db.gspas.find({"model_code": model_code}).to_list(200)
    return [serialize_doc(g) for g in gspas]

# --- STATIONS ----------------------------------------------------------------------
@app.get("/erp/stations")
async def erp_get_stations(
    line_code: Optional[str] = None,
    current_user: dict = Depends(get_current_user)
):
    col = get_stations_collection()
    query = {"line_code": line_code} if line_code else {}
    stations = await col.find(query).sort("station_code", 1).to_list(500)
    return [serialize_doc(s) for s in stations]

@app.post("/erp/stations", status_code=201)
async def erp_create_station(data: StationCreate, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    import re
    if not re.match(r"^L[12]-ST-\d{3}$", data.station_code):
        raise HTTPException(status_code=400, detail="station_code must match L[1-2]-ST-[001-025]")
    col = get_stations_collection()
    if await col.find_one({"station_code": data.station_code}):
        raise HTTPException(status_code=400, detail=f"Station code '{data.station_code}' already exists")
    # Resolve line_id
    line = await get_lines_collection().find_one({"line_code": data.line_code})
    doc = {
        **data.dict(),
        "line_id": str(line["_id"]) if line else None,
        "created_at": datetime.utcnow()
    }
    result = await col.insert_one(doc)
    return serialize_doc(await col.find_one({"_id": result.inserted_id}))

@app.put("/erp/stations/{station_id}")
async def erp_update_station(station_id: str, data: StationUpdate, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    col = get_stations_collection()
    updates = {k: v for k, v in data.dict().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    if "line_code" in updates:
        line = await get_lines_collection().find_one({"line_code": updates["line_code"]})
        updates["line_id"] = str(line["_id"]) if line else None
    updates["updated_at"] = datetime.utcnow()
    await col.update_one({"_id": ObjectId(station_id)}, {"$set": updates})
    return serialize_doc(await col.find_one({"_id": ObjectId(station_id)}))

@app.delete("/erp/stations/{station_id}")
async def erp_delete_station(station_id: str, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    col = get_stations_collection()
    result = await col.delete_one({"_id": ObjectId(station_id)})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Station not found")
    return {"message": "Station deleted"}

# ==================== END MASTER DATA (FEATURE 1) ====================

# ====================================================================================
# FEATURE 2 - STATION GROUPS
# ====================================================================================
from database import get_station_groups_collection

class StationGroupCreate(BaseModel):
    group_code: str
    group_name: str
    line_code: str
    status: str = "active"

class StationGroupUpdate(BaseModel):
    group_name: Optional[str] = None
    status: Optional[str] = None

class StationIdBody(BaseModel):
    station_id: str

@app.get("/erp/station-groups")
async def erp_get_station_groups(line_code: Optional[str] = None, current_user: dict = Depends(get_current_user)):
    col = get_station_groups_collection()
    query = {"line_code": line_code} if line_code else {}
    groups = await col.find(query).sort("group_code", 1).to_list(500)
    result = []
    for g in groups:
        gd = serialize_doc(g)
        gd["station_count"] = len(g.get("station_ids", []))
        result.append(gd)
    return result

@app.post("/erp/station-groups", status_code=201)
async def erp_create_station_group(data: StationGroupCreate, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    col = get_station_groups_collection()
    line = await get_lines_collection().find_one({"line_code": data.line_code})
    if not line:
        raise HTTPException(status_code=400, detail=f"Line '{data.line_code}' not found")
    if await col.find_one({"group_code": data.group_code}):
        raise HTTPException(status_code=400, detail=f"Group code '{data.group_code}' already exists")
    doc = {**data.dict(), "line_id": str(line["_id"]), "station_ids": [], "station_codes": [],
           "created_at": datetime.utcnow(), "created_by": current_user.get("username")}
    result = await col.insert_one(doc)
    return serialize_doc(await col.find_one({"_id": result.inserted_id}))

@app.put("/erp/station-groups/{group_id}")
async def erp_update_station_group(group_id: str, data: StationGroupUpdate, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    col = get_station_groups_collection()
    updates = {k: v for k, v in data.dict().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    updates["updated_at"] = datetime.utcnow()
    await col.update_one({"_id": ObjectId(group_id)}, {"$set": updates})
    return serialize_doc(await col.find_one({"_id": ObjectId(group_id)}))

@app.delete("/erp/station-groups/{group_id}")
async def erp_delete_station_group(group_id: str, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    col = get_station_groups_collection()
    await get_stations_collection().update_many({"group_id": group_id}, {"$unset": {"group_id": "", "group_code": ""}})
    result = await col.delete_one({"_id": ObjectId(group_id)})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Group not found")
    return {"message": "Group deleted"}

@app.put("/erp/station-groups/{group_id}/add-station")
async def erp_add_station_to_group(group_id: str, body: StationIdBody, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    col = get_station_groups_collection()
    group = await col.find_one({"_id": ObjectId(group_id)})
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")
    st_col = get_stations_collection()
    station = await st_col.find_one({"_id": ObjectId(body.station_id)})
    if not station:
        raise HTTPException(status_code=404, detail="Station not found")
    if station.get("line_code") != group.get("line_code"):
        raise HTTPException(status_code=400, detail="Station and group must be on the same line")
    existing = await col.find_one({"_id": {"$ne": ObjectId(group_id)}, "station_ids": body.station_id})
    if existing:
        raise HTTPException(status_code=400, detail=f"Station already belongs to group '{existing.get('group_code')}'")
    await col.update_one({"_id": ObjectId(group_id)},
        {"$addToSet": {"station_ids": body.station_id, "station_codes": station.get("station_code", "")}})
    await st_col.update_one({"_id": ObjectId(body.station_id)},
        {"$set": {"group_id": group_id, "group_code": group.get("group_code")}})
    return serialize_doc(await col.find_one({"_id": ObjectId(group_id)}))

@app.put("/erp/station-groups/{group_id}/remove-station")
async def erp_remove_station_from_group(group_id: str, body: StationIdBody, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    col = get_station_groups_collection()
    group = await col.find_one({"_id": ObjectId(group_id)})
    if not group:
        raise HTTPException(status_code=404, detail="Group not found")
    st_col = get_stations_collection()
    station = await st_col.find_one({"_id": ObjectId(body.station_id)})
    station_code = station.get("station_code", "") if station else ""
    await col.update_one({"_id": ObjectId(group_id)},
        {"$pull": {"station_ids": body.station_id, "station_codes": station_code}})
    await st_col.update_one({"_id": ObjectId(body.station_id)},
        {"$unset": {"group_id": "", "group_code": ""}})
    return serialize_doc(await col.find_one({"_id": ObjectId(group_id)}))

# ==================== END STATION GROUPS (FEATURE 2) ====================

# ====================================================================================
# FEATURE 3 - gspas DIGITAL MASTER
# ====================================================================================
from database import (get_gspas_tools_collection, get_gspas_parts_collection,
                      get_gspas_fmea_collection, get_gspas_cp_collection,
                      get_gspas_elements_v2_collection)

# -- Effectivity helper --------------------------------------------------------------
def _parse_date(d):
    if not d: return None
    if isinstance(d, datetime): return d.date()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try: return datetime.strptime(str(d).strip(), fmt).date()
        except: pass
    return None

def compute_eff_status(eff_in, eff_out) -> str:
    today = datetime.utcnow().date()
    ei, eo = _parse_date(eff_in), _parse_date(eff_out)
    if not ei: return "unknown"
    if eo and today > eo: return "red"
    if eo and (eo - today).days <= 30: return "yellow"
    if today < ei: return "yellow"
    return "green"

# -- Excel parsing helpers -----------------------------------------------------------
def _score_row(ws, keywords, row, max_col=50):
    kw = [k.lower().replace(" ", "").replace("_", "") for k in keywords]
    row_vals = [str(ws.cell(row, c).value or "").lower().replace(" ", "").replace("_", "") for c in range(1, min(ws.max_column or 1, max_col) + 1)]
    score = sum(1 for h in row_vals if any(k in h for k in kw))
    return score

def _score_sheet(ws, keywords, max_scan=15):
    best, best_row = 0, 1
    for r in range(1, min(max_scan, ws.max_row or 15) + 1):
        s = _score_row(ws, keywords, r)
        if s > best: best, best_row = s, r
    return best, best_row

def _find_header_row(ws, keywords, max_scan=15):
    _, r = _score_sheet(ws, keywords, max_scan)
    return r

def _col_map(ws, hr):
    return {c: str(ws.cell(hr, c).value or "").strip()
            for c in range(1, (ws.max_column or 1) + 1)
            if ws.cell(hr, c).value}

def _row_dict(ws, row, col_map):
    return {h: ws.cell(row, c).value for c, h in col_map.items()}

def _get(rd, *keys):
    norm = {str(k).lower().replace(" ", "").replace("_", "").replace("/", ""): v for k, v in rd.items() if k is not None}
    for key in keys:
        k_norm = key.lower().replace(" ", "").replace("_", "").replace("/", "")
        if k_norm in norm: return norm[k_norm]
    return None
    return None

# -- gspas AI Refinement --------------------------------------------------------------
async def refine_gspas_with_ai(raw_data_json: str) -> dict:
    """Uses Gemini to synthesize a perfectly linked gspas structure from raw sheet data."""
    # Truncate to stay within token limits
    truncated_data = raw_data_json[:25000]
    
    prompt = f"""
    You are a Manufacturing Data Architect. I will provide you with a raw JSON dump of multiple Excel sheets from a gspas (Global Standard Process Action Sheet) workbook.
    Your task is to SYNTHESIZE a perfectly structured, integrated JSON response.
    
    RULES:
    1. EXTRACT Global gspas metadata (Process No/gspas No, Process Title, Revision, Model, Line).
    2. EXTRACT all Elements (Elem No, Element Text, Sort No, etc.).
    3. LINK FMEA rows to Elements using 'Elem No' (match exact or logical partial).
    4. LINK Tools to Elements using 'Elem No'.
    5. LINK Control Plan (CP) rows to Elements using 'Elem No' or 'Process No'.
    6. LINK Parts to Elements using 'Elem No'.
    7. If a field is not found in the data, use a sensible default or empty string.
    
    OUTPUT FORMAT (respond with ONLY valid JSON, no markdown, no explanation):
    {{
      "gspas": {{ "gspas_number": "...", "process_title": "...", "revision": "...", "model": "...", "line": "..." }},
      "elements": [
        {{ 
          "elem_no": "...", "elem_text": "...", "sort_no": 1, 
          "fmea_effects": ["Effect 1", "Effect 2"],
          "control_plans": [{{ "characteristic": "...", "tolerance": "...", "frequency": "..." }}],
          "tools": [{{ "tool_name": "...", "qty": 1 }}],
          "parts": [{{ "part_name": "...", "part_number": "..." }}]
        }}
      ]
    }}
    
    RAW DATA:
    {truncated_data}
    """
    
    try:
        _refine_model = GenerativeModel(GEMINI_MODEL)
        response = await _refine_model.generate_content_async(
            prompt,
            generation_config=GenerationConfig(response_mime_type="application/json")
        )
        raw_text = response.text.strip()
        # Strip markdown fences if present
        if raw_text.startswith("```"):
            raw_text = raw_text.split("```")[1]
            if raw_text.startswith("json"):
                raw_text = raw_text[4:]
        result = json.loads(raw_text)
        logger.info(f"AI gspas Refinement succeeded. Elements found: {len(result.get('elements', []))}")
        return result
    except json.JSONDecodeError as e:
        logger.error(f"AI gspas Refinement: JSON parse failed: {e}. Raw response snippet: {response.text[:500] if 'response' in dir() else 'no response'}")
        return None
    except Exception as e:
        logger.error(f"AI gspas Refinement failed: {type(e).__name__}: {str(e)}")
        return None


@app.post("/erp/gspas/import-ai")
async def import_gspas_ai(
    file: UploadFile = File(...),
    station_id: Optional[str] = Form(None),
    operator_id: Optional[str] = Form(None),
    current_user: dict = Depends(get_current_user)
):
    require_admin_or_creator(current_user)
    import openpyxl, tempfile, os
    from database import get_database
    db = get_database()

    contents = await file.read()
    with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp:
        tmp.write(contents); tmp_path = tmp.name

    try:
        try:
            wb = openpyxl.load_workbook(tmp_path, data_only=True)
        except Exception as e:
            if os.path.exists(tmp_path): os.unlink(tmp_path)
            logger.error(f"Excel Load Failed: {e}")
            raise HTTPException(status_code=400, detail="Invalid Excel format. Please upload a standard .xlsx file.")

        raw_data = {}
        for sn in wb.sheetnames:
            ws = wb[sn]
            # Convert first 100 rows of each sheet to raw list of dicts
            rows = list(ws.values)
            if not rows: continue
            headers = [str(h) for h in rows[0]]
            sheet_data = []
            for r in rows[1:101]: # first 100 rows or so
                sheet_data.append(dict(zip(headers, r)))
            raw_data[sn] = sheet_data
        
        # AI Processing
        # HACK: raw_data contains datetime objects from Excel; sanitize them for JSON
        sanitized_raw = serialize_doc(raw_data)
        structured = await refine_gspas_with_ai(json.dumps(sanitized_raw))
        if not structured:
            raise HTTPException(status_code=500, detail="AI failed to structure gspas data.")
        
        g = structured.get("gspas", {})
        gn = g.get("gspas_number") or g.get("process_no")
        if not gn: gn = f"AI_IMPORT_{int(time.time())}"
        
        # Prepare gspas Doc
        gspas_doc = {
            "gspas_number": gn,
            "process_title": g.get("process_title") or "Unnamed AI Import",
            "model_code": g.get("model") or "all",
            "line_code": g.get("line") or "all",
            "revision": g.get("revision") or "1",
            "status": "pending_approval", # Creators' NEW imports should always go for approval
            "version": 1,
            "is_ai_generated": True,
            "created_at": datetime.utcnow()
        }
        
        # Archive old
        # Versioning Logic: Find the absolute maximum version regardless of status to avoid DuplicateKeyError
        existing = await db.gspas.find_one({"gspas_number": gn}, sort=[("version", -1)])
        
        if existing:
            gspas_doc["version"] = existing.get("version", 1) + 1
            gspas_doc["status"] = "pending_approval"
        else:
            gspas_doc["status"] = "active"
            gspas_doc["version"] = 1

        res = await db.gspas.insert_one(gspas_doc)
        gid = str(res.inserted_id)

        # -- Gap 3: Auto-map to station if provided --
        if station_id and operator_id:
            mapping = {
                "station_id": station_id,
                "operator_id": operator_id,
                "gspas_id": gid,
                "version": gspas_doc["version"],
                "status": "pending", # Must be approved before becoming 'active'
                "created_at": datetime.utcnow()
            }
            # If creator specified a station, we assume it's for that line
            st = await db.stations.find_one({"_id": ObjectId(station_id)}) if ObjectId.is_valid(station_id) else None
            if st: mapping["line_code"] = st.get("line_code")
            
            await db.gspas_station_map.insert_one(mapping)

        # Submit to Approval Queue if pending
        if gspas_doc["status"] == "pending_approval":
            await db.approval_queue.insert_one({
                "entity_type": "gspas_version",
                "entity_id": gid,
                "label": f"gspas {gn} V{gspas_doc['version']}",
                "status": "pending",
                "submitted_by": current_user.get("username"),
                "submitted_at": datetime.utcnow()
            })
        
        # Insert Elements and sub-collections
        elems_count = 0
        for i, e in enumerate(structured.get("elements", [])):
            eno = e.get("elem_no") or f"E{i+1}"
            elem_obj = {
                "gspas_id": gid,
                "elem_no": eno,
                "elem_text": e.get("elem_text", ""),
                "sort_no": e.get("sort_no", i+1),
                "created_at": datetime.utcnow()
            }
            await db.gspas_elements_v2.insert_one(elem_obj)
            elems_count += 1
            
            # Sub data
            if e.get("fmea_effects"):
                await db.gspas_fmea.insert_one({"gspas_id": gid, "elem_no": eno, "effects": e["fmea_effects"]})
            for t in e.get("tools", []):
                await db.gspas_tools.insert_one({"gspas_id": gid, "elem_no": eno, **t})
            for p in e.get("parts", []):
                await db.gspas_parts.insert_one({"gspas_id": gid, "elem_no": eno, **p})
            for cp in e.get("control_plans", []):
                await db.gspas_control_plan.insert_one({"gspas_id": gid, "elem_no": eno, **cp})

        return gspasAIImportResult(
            gspas_id=gid,
            gspas_number=gn, process_title=gspas_doc["process_title"],
            element_count=elems_count, stats={ "elements": elems_count },
            message="AI Successfully structured and imported gspas."
        )

    except Exception as e:
        logger.exception(f"GSPAS AI Import CRITICAL ERROR: {str(e)}")
        raise HTTPException(status_code=500, detail=f"GSPAS Import Failed: {str(e)}")

    finally:
        if os.path.exists(tmp_path): os.unlink(tmp_path)

# -- gspas Import (Manual) -----------------------------------------------------------
@app.post("/erp/gspas/import-excel")
async def import_gspas_excel(
    file: UploadFile = File(...),
    model_code: Optional[str] = None,
    line_code:  Optional[str] = None,
    current_user: dict = Depends(get_current_user)
):
    require_admin_or_creator(current_user)
    import openpyxl, tempfile, os
    from database import get_database
    db = get_database()

    contents = await file.read()
    with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp:
        tmp.write(contents); tmp_path = tmp.name

    try:
        wb = openpyxl.load_workbook(tmp_path, data_only=True)
    except Exception as e:
        if os.path.exists(tmp_path): os.unlink(tmp_path)
        raise HTTPException(status_code=400, detail=f"Cannot open Excel: {e}")

    stats = {"elements": 0, "tools": 0, "parts": 0, "fmea": 0, "control_plan": 0, "warnings": []}
    sheets = wb.sheetnames
    gspas_doc = None
    gspas_id_str = None

    try:
        # -- Step 1: Detect correct sheets --
        ws_main, ws_fmea, ws_cp = None, None, None
        hr1, hr2, hr3 = 1, 1, 1

        for sname in sheets:
            low = sname.lower().replace(" ", "")
            ws = wb[sname]
            # Main Elements Sheet
            if not ws_main and any(k in low for k in ["element", "grs", "wesmaster", "gspaselements"]):
                score, r = _score_sheet(ws, ["Elem No", "Description", "gspas No", "Step", "Sort", "Tool"])
                if score >= 1: ws_main, hr1 = ws, r
            # PFMEA
            if not ws_fmea and any(k in low for k in ["fmea", "pfmea"]):
                score, r = _score_sheet(ws, ["Failure Mode", "Effects", "Severity", "Occurrence"])
                if score >= 1: ws_fmea, hr2 = ws, r
            # Control Plan
            if not ws_cp and any(k in low for k in ["controlplan", "cp"]):
                score, r = _score_sheet(ws, ["Operation", "Control", "Characteristic", "Specification"])
                if score >= 1: ws_cp, hr3 = ws, r

        # Fallback to scoring if names didn't match
        if not ws_main:
            for sname in sheets:
                ws = wb[sname]; score, r = _score_sheet(ws, ["Sort No", "Elem No", "Record Typ", "Process No"])
                if score >= 3: ws_main, hr1 = ws, r; break
        if not ws_fmea:
            for sname in sheets:
                ws = wb[sname]; score, r = _score_sheet(ws, ["Failure Mode", "Potential Effects", "Severity"])
                if score >= 2: ws_fmea, hr2 = ws, r; break
        if not ws_cp:
            for sname in sheets:
                ws = wb[sname]; score, r = _score_sheet(ws, ["Control Method", "Sample Size", "Reaction Plan"])
                if score >= 2: ws_cp, hr3 = ws, r; break

        # Final fallback to index
        if not ws_main: ws_main, hr1 = wb[sheets[0]], _find_header_row(wb[sheets[0]], ["Sort", "Elem", "Process"])
        
        # -- Step 1.5: Global Metadata Extraction (Scan all candidate sheets) --
        for ws_cand in [ws_main, ws_fmea, ws_cp]:
            if not ws_cand or gspas_doc: continue
            cm_meta = _col_map(ws_cand, 1) # Simple guess for metadata at row 1
            rd_meta = _row_dict(ws_cand, 2, cm_meta)
            pno = _get(rd_meta, "Process No", "gspas No", "WES No", "ProcessNo")
            ptitle = _get(rd_meta, "Process Title", "Station Name", "Description", "Title")
            if pno:
                gspas_doc = {
                    "gspas_number": str(pno).strip(),
                    "process_no":   str(pno).strip(),
                    "process_title": str(ptitle or file.filename).strip(),
                    "model_code": model_code or str(_get(rd_meta, "Model", "Model Code") or "").strip(),
                    "line_code":  line_code or str(_get(rd_meta, "Line", "Line Code") or "").strip(),
                    "rev": str(_get(rd_meta, "Rev", "Revision") or "Rev A").strip(),
                    "eff_status": "green", "status": "draft", "version": 1,
                    "created_by": current_user.get("username"),
                    "created_at": datetime.utcnow(),
                }

        # -- Step 2: Process Main/Elements Sheet --
        if not ws_main: raise HTTPException(400, "Could not find Elements sheet")
        cm1 = _col_map(ws_main, hr1)
        elements, tools, parts = [], [], []

        for row in range(hr1 + 1, (ws_main.max_row or 0) + 1):
            rd = _row_dict(ws_main, row, cm1)
            if all(v is None or str(v).strip() == "" for v in rd.values()): continue
            
            # Create Master Doc from first valid row if still missing
            if gspas_doc is None:
                pno = _get(rd, "Process No", "ProcessNo", "gspas No", "gspasNo", "WES No", "WES_No")
                ptitle = _get(rd, "Process Title", "Title", "Description")
                gspas_doc = {
                    "gspas_number": str(pno or ws_main.title).strip(),
                    "process_no":   str(pno or ws_main.title).strip(),
                    "process_title": str(ptitle or file.filename).strip(),
                    "model_code": model_code, "line_code":  line_code,
                    "rev": str(_get(rd, "Rev", "Revision") or "Rev A").strip(),
                    "eff_status": "green", "status": "draft", "version": 1,
                    "created_by": current_user.get("username"),
                    "created_at": datetime.utcnow(),
                }

            # Normalize Record Type
            rec_raw = _get(rd, "Record Typ", "RecordTyp", "Record_Typ", "Type", "Record")
            rec = str(rec_raw or "").strip().lower()

            eno = str(_get(rd, "Elem No", "ElemNo", "Element No", "Elem_No", "Element_No") or "").strip()
            
            # If Record Typ is missing but Elem No exists, treat as an Element row (Simplified format)
            is_element = rec in ("element", "elem", "el", "record typ") or (not rec and eno)
            
            if is_element and eno:
                ei = _get(rd, "Eff In Date", "EffInDate", "Eff_In_Date", "PH Date", "Date")
                eo = _get(rd, "Eff Out Date", "EffOutDate", "Eff_Out_Date")
                elements.append({
                    "sort_no":    _get(rd, "Sort No", "SortNo", "Sort_No", "Step"),
                    "elem_no":    eno,
                    "elem_text":  str(_get(rd, "Element Text", "Elem Text", "ElemText", "Description", "Elem_Text") or "").strip(),
                    "elem_remarks": str(_get(rd, "Element Remarks", "Elem Remarks", "ElemRemarks", "Remarks") or "").strip(),
                    "elem_ros":   _get(rd, "Elem ROS", "ROS", "Elem_ROS"),
                    "elem_key":   _get(rd, "Elem Key", "Key", "Elem_Key", "Safety_Level"),
                    "elem_ins":   _get(rd, "Elem Ins", "Ins", "Elem_Ins"),
                    "elem_freq":  _get(rd, "Elem Freq", "Freq", "Elem_Freq"),
                    "ai_time":    _get(rd, "AI Time", "AITime", "AI_Time", "Duration_Sec"),
                    "eff_in_date": str(ei) if ei else None,
                    "eff_out_date": str(eo) if eo else None,
                    "eff_status": compute_eff_status(ei, eo),
                    "record_typ": "Element",
                })
                stats["elements"] += 1
                
                # Check for Tool/Part data in columns (Simplified Format)
                tn = _get(rd, "Tool Name", "ToolName", "Tool", "Tool_Name")
                if tn:
                    tools.append({
                        "elem_no": eno,
                        "tool_number": str(_get(rd, "Tool Number", "ToolNumber", "Tool No", "Tool_No") or "").strip(),
                        "tool_name": str(tn).strip(),
                        "nom": _get(rd, "Nom", "Tool Nom", "Nominal", "Tool_Spec"),
                        "tool_qty": _get(rd, "Tool Qty", "ToolQty", "Qty") or 1,
                        "tool_type": str(_get(rd, "Tool Type", "ToolType", "Type") or "").strip(),
                    })
                    stats["tools"] += 1
                
                pn = _get(rd, "Part Name", "PartName", "Part", "Component")
                if pn:
                    parts.append({
                        "elem_no": eno,
                        "part_name": str(pn).strip(),
                        "part_prefix": str(_get(rd, "Part Prefix", "PartPrefix", "Prefix") or "").strip(),
                        "part_base": str(_get(rd, "Part Base", "PartBase", "Base") or "").strip(),
                        "part_qty": _get(rd, "Part Qty", "PartQty", "Qty") or 1,
                    })
                    stats["parts"] += 1

            elif rec in ("part ucc", "part", "component", "pt"):
                parts.append({
                    "elem_no":    str(_get(rd, "Elem No", "ElemNo", "Element No") or "").strip(),
                    "part_prefix": str(_get(rd, "Part Prefix", "PartPrefix", "Prefix") or "").strip(),
                    "part_base":   str(_get(rd, "Part Base", "PartBase", "Base") or "").strip(),
                    "part_suffix": str(_get(rd, "Part Suffix", "PartSuffix", "Suffix") or "").strip(),
                    "part_name":   str(_get(rd, "Part Name", "PartName", "Name") or "").strip(),
                    "part_qty":    _get(rd, "Part Qty", "PartQty", "Qty"),
                    "part_side":   str(_get(rd, "Part Side", "Side") or "").strip(),
                })
                stats["parts"] += 1

            elif rec in ("tool", "tools", "tl", "equipment"):
                tools.append({
                    "elem_no":    str(_get(rd, "Elem No", "ElemNo", "Element No") or "").strip(),
                    "tool_number": str(_get(rd, "Tool Number", "ToolNumber", "Tool No", "Tool_No") or "").strip(),
                    "tool_name":   str(_get(rd, "Tool Name", "ToolName", "Tool_Name") or "").strip(),
                    "nom":   _get(rd, "Nom", "Tool Nom", "Nominal"),
                    "var":   _get(rd, "Var", "Tool Var", "Variance"),
                    "min_val": _get(rd, "Min Val", "MinVal", "Min"),
                    "tool_qty": _get(rd, "Tool Qty", "ToolQty", "Qty"),
                    "tool_type":  str(_get(rd, "Tool Type", "ToolType", "Type") or "").strip(),
                    "tool_class": str(_get(rd, "Tool Class", "ToolClass", "Class") or "").strip(),
                })
                stats["tools"] += 1

        if not gspas_doc:
            raise HTTPException(status_code=400, detail="Could not extract gspas master record from any sheet.")

        # Archive ANY old version if exists (rename to avoid unique index conflict even if already archived)
        existing = await db.gspas.find_one({"gspas_number": gspas_doc["gspas_number"]})
        if existing:
            old_v = existing.get("version", 1)
            archived_name = f"{existing['gspas_number']}_v{old_v}"
            await db.gspas.update_one(
                {"_id": existing["_id"]}, 
                {"$set": {
                    "status": "archived", 
                    "gspas_number": f"{archived_name}_archived_{int(time.time())}",
                    "archived_at": datetime.utcnow()
                }}
            )
            gspas_doc["version"] = old_v + 1
            stats["warnings"].append(f"Archived v{old_v} as {archived_name}; creating v{gspas_doc['version']}")

        res = await db.gspas.insert_one(gspas_doc)
        gspas_id_str = str(res.inserted_id)

        # Batch insert elements, tools, parts
        if elements:
            for e in elements: e["gspas_id"] = gspas_id_str
            await db.gspas_elements_v2.insert_many(elements)
        if tools:
            for t in tools: t["gspas_id"] = gspas_id_str
            await db.gspas_tools.insert_many(tools)
        if parts:
            for p in parts: p["gspas_id"] = gspas_id_str
            await db.gspas_parts.insert_many(parts)

        # -- Step 3: Process FMEA Sheet --
        if ws_fmea:
            cm2 = _col_map(ws_fmea, hr2)
            fmea_docs = []
            for row in range(hr2 + 1, (ws_fmea.max_row or 0) + 1):
                rd = _row_dict(ws_fmea, row, cm2)
                if all(v is None or str(v).strip() == "" for v in rd.values()): continue
                fm = _get(rd, "Failure Mode", "FailureMode", "Failure_Mode")
                if not fm: continue
                eff_raw = str(_get(rd, "Effect", "Effects", "Effect(s)", "Potential Effects") or "")
                prev_raw = str(_get(rd, "Prevention Controls", "Current Prevention Controls", "Prevention") or "")
                det_raw = str(_get(rd, "Detection Controls", "Current Detection Controls", "Detection") or "")
                fmea_docs.append({
                    "gspas_id": gspas_id_str,
                    "process_no": gspas_doc["process_no"],
                    "process_function": str(_get(rd, "Process Function", "ProcessFunction", "Function") or "").strip(),
                    "failure_mode": str(fm).strip(),
                    "effects": [e.strip() for e in eff_raw.split(";") if e.strip()],
                    "severity": _get(rd, "Severity", "Sev", "S"),
                    "class_": str(_get(rd, "Class") or "").strip(),
                    "occurrence": _get(rd, "Occurrence", "Occ", "O"),
                    "prevention_controls": [p.strip() for p in prev_raw.split(";") if p.strip()],
                    "detection_controls": [d.strip() for d in det_raw.split(";") if d.strip()],
                    "detection": _get(rd, "Detection", "Det", "D"),
                    "rpn": _get(rd, "RPN"),
                })
            if fmea_docs:
                await db.gspas_fmea.insert_many(fmea_docs)
                stats["fmea"] = len(fmea_docs)

        # -- Step 4: Process Control Plan Sheet --
        if ws_cp:
            cm3 = _col_map(ws_cp, hr3)
            cp_docs = []
            for row in range(hr3 + 1, (ws_cp.max_row or 0) + 1):
                rd = _row_dict(ws_cp, row, cm3)
                if all(v is None or str(v).strip() == "" for v in rd.values()): continue
                op = _get(rd, "Operation Description", "Description", "Operation", "Process Description")
                if not op: continue
                chars_raw = str(_get(rd, "Characteristics", "Characteristic", "Product/Process Characteristics") or "")
                cp_docs.append({
                    "gspas_id": gspas_id_str,
                    "process_no": gspas_doc["process_no"],
                    "station_number": str(_get(rd, "Station", "Station No", "StationNo", "Workstation") or "").strip(),
                    "operation_description": str(op).strip(),
                    "machine_device_jig_tools": str(_get(rd, "Machine Device Jig Tools", "Machine", "Tools", "Equipment") or "").strip(),
                    "pfmea_number": str(_get(rd, "PFMEA Number", "PFMEA No", "PFMEA_No") or "").strip(),
                    "characteristics": [c.strip() for c in chars_raw.split(";") if c.strip()],
                    "special_char_class": str(_get(rd, "Special Char Class", "SC", "Class", "Symbol") or "").strip(),
                    "specification_tolerance": str(_get(rd, "Specification Tolerance", "Specification", "Tolerance", "Prod/Proc Spec") or "").strip(),
                    "measurement_technique": str(_get(rd, "Measurement Technique", "Measurement", "Eval Method") or "").strip(),
                    "sample_size": str(_get(rd, "Sample Size", "Sample", "Size") or "").strip(),
                    "frequency": str(_get(rd, "Frequency", "Freq") or "").strip(),
                    "control": str(_get(rd, "Control", "Control Method") or "").strip(),
                    "control_record": str(_get(rd, "Control Process / Record", "Control Record", "ControlRecord") or "").strip(),
                    "process_reaction_plan": str(_get(rd, "Process Reaction Plan", "Reaction Plan", "Reaction") or "").strip(),
                })
            if cp_docs:
                await db.gspas_control_plan.insert_many(cp_docs)
                stats["control_plan"] = len(cp_docs)

    finally:
        if os.path.exists(tmp_path): os.unlink(tmp_path)

    return {"gspas_id": gspas_id_str, "gspas_number": gspas_doc.get("gspas_number"), "parse_stats": stats}

# -- gspas List & Get ----------------------------------------------------------------
@app.get("/erp/gspas")
async def erp_list_gspas(status: Optional[str] = None, model_code: Optional[str] = None,
                          is_local: Optional[bool] = None,
                          current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    status_norm = (status or "").strip().lower() if status else None
    model_norm = (model_code or "").strip()

    async def _load_collection(col_name: str):
        try:
            col = getattr(db, col_name)
            docs = await col.find({}).sort("created_at", -1).to_list(1000)
            for d in docs:
                d["_src"] = col_name
            return docs
        except Exception:
            return []

    # Always merge modern + legacy collections (do not short-circuit on first non-empty source).
    raw_records = []
    raw_records.extend(await _load_collection("gspas"))
    raw_records.extend(await _load_collection("process_sheets"))
    raw_records.extend(await _load_collection("process_sheet"))

    normalized_records = []
    for r in raw_records:
        rec = dict(r)
        rec["gspas_number"] = (
            r.get("gspas_number")
            or r.get("process_sheet_number")
            or r.get("process_no")
            or ""
        )
        rec["process_title"] = r.get("process_title") or r.get("title") or "Untitled"
        st = r.get("status")
        rec["status"] = st.lower() if isinstance(st, str) else "draft"

        # Infer local/global if legacy docs miss explicit is_local.
        if "is_local" not in rec:
            gno = str(rec.get("gspas_number", ""))
            rec["is_local"] = gno.startswith("LWES") or gno.startswith("LWES_")

        # Keep old list behavior: hide archived snapshots.
        gno = str(rec.get("gspas_number", ""))
        if rec["status"] == "archived":
            continue
        if "_archived_" in gno:
            continue
        if not gno:
            continue

        # Apply filters after normalization
        if status_norm and rec["status"] != status_norm:
            continue
        if model_norm and str(rec.get("model_code") or rec.get("model") or "") != model_norm:
            continue
        if is_local is not None and bool(rec.get("is_local")) != bool(is_local):
            continue

        if not rec.get("updated_at"):
            rec["updated_at"] = rec.get("created_at")
        normalized_records.append(rec)

    # Deduplicate by gspas_number, preferring modern `gspas` source, then newest version/timestamp.
    def _priority(x):
        src_rank = 0 if x.get("_src") == "gspas" else 1
        ver = int(x.get("version") or 1)
        ts = str(x.get("updated_at") or x.get("created_at") or "")
        return (src_rank, -ver, ts)

    dedup = {}
    for r in normalized_records:
        key = str(r.get("gspas_number"))
        if key not in dedup:
            dedup[key] = r
        else:
            if _priority(r) < _priority(dedup[key]):
                dedup[key] = r

    records = list(dedup.values())

    # Build fast lookup for dependency id -> gspas_number.
    id_to_num = {}
    for r in records:
        rid = str(r.get("_id", ""))
        if rid:
            id_to_num[rid] = r.get("gspas_number", "")

    result = []
    for r in records:
        rd = serialize_doc(r)
        rd["gspas_number"] = r.get("gspas_number", "")
        rd["process_title"] = r.get("process_title", "Untitled")
        rd["status"] = r.get("status", "draft")
        rd["is_local"] = bool(r.get("is_local"))

        deps = r.get("dependencies", [])
        resolved_nums = []
        for did in deps:
            did_str = str(did)
            if did_str in id_to_num and id_to_num[did_str]:
                resolved_nums.append(id_to_num[did_str])
                continue
            # fallback lookup across collections by id
            try:
                key = {"_id": ObjectId(did_str) if ObjectId.is_valid(did_str) else did}
                m = await db.gspas.find_one(key) or await db.process_sheets.find_one(key) or await db.process_sheet.find_one(key)
            except Exception:
                m = None
            if m:
                num = m.get("gspas_number") or m.get("process_sheet_number") or ""
                if num:
                    resolved_nums.append(num)
        rd["dependency_numbers"] = resolved_nums
        result.append(rd)

    # Stable newest-first ordering
    result.sort(key=lambda x: str(x.get("updated_at") or x.get("created_at") or ""), reverse=True)
    return result

@app.post("/erp/gspas/manual")
async def erp_manual_create_gspas(current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    from database import get_database
    db = get_database()
    
    # Generate a fresh local ID
    new_no = f"LWES-{int(time.time()) % 100000:05d}"
    new_doc = {
        "gspas_number": new_no,
        "process_title": "Untitled Local Process",
        "family": "Manual",
        "status": "draft",
        "version": 1,
        "is_local": True,
        "created_at": datetime.utcnow(),
        "created_by": current_user.get("username"),
        "dependencies": []
    }
    res = await db.gspas.insert_one(new_doc)
    # Add one empty element to start
    await db.gspas_elements_v2.insert_one({
       "gspas_id": str(res.inserted_id),
       "elem_no": "0010",
       "elem_text": "",
       "sort_no": 1,
       "eff_status": "green"
    })
    return {"gspas_id": str(res.inserted_id), "gspas_number": new_no}

@app.put("/erp/gspas/{gspas_id}/dependencies")
async def erp_update_gspas_dependencies(gspas_id: str, body: dict, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    from database import get_database
    db = get_database()
    deps = body.get("dependencies", []) # List of gspas IDs (ObjectIds)
    
    # 1. Circular check (Direct 1-level for now)
    for d_id in deps:
        if d_id == gspas_id:
            raise HTTPException(status_code=400, detail="A process cannot depend on itself.")
        
        prereq = await db.gspas.find_one({"_id": ObjectId(d_id)})
        if prereq and gspas_id in prereq.get("dependencies", []):
            raise HTTPException(status_code=400, detail=f"Circular dependency detected! {prereq.get('gspas_number')} already depends on this process.")

    await db.gspas.update_one(
        {"_id": ObjectId(gspas_id)},
        {"$set": {"dependencies": deps, "updated_at": datetime.utcnow()}}
    )
    return {"status": "success"}

@app.delete("/erp/gspas/{gspas_id}")
async def erp_delete_gspas(gspas_id: str, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    from database import get_database
    from bson import ObjectId
    db = get_database()
    
    # Search all collections that the listing route merges from
    found_doc = None
    found_col = None
    for col_name in ["gspas", "process_sheets", "process_sheet"]:
        col = getattr(db, col_name)
        try:
            doc = await col.find_one({"_id": ObjectId(gspas_id)})
            if doc:
                found_doc = doc
                found_col = col
                break
        except Exception:
            continue

    if not found_doc:
        raise HTTPException(status_code=404, detail="GSPAS record not found in any collection")
    
    v = found_doc.get("version", 1)
    gno = found_doc.get("gspas_number") or found_doc.get("process_sheet_number") or found_doc.get("process_no") or "UNKNOWN"
    archived_name = f"{gno}_v{v}_archived_{int(time.time())}"
    await found_col.update_one(
        {"_id": ObjectId(gspas_id)},
        {"$set": {"status": "archived", "gspas_number": archived_name, "archived_at": datetime.utcnow()}}
    )
    # Note: We don't delete elements/tools/parts to maintain integrity of records linked to this ID 
    # unless user wants a hard delete. For now, soft delete is safer.
    return {"status": "success", "message": f"Record {gno} archived successfully"}

@app.get("/erp/gspas/{gspas_id}/elements")
async def erp_get_gspas_elements(gspas_id: str, current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    id_vals = [gspas_id]
    if ObjectId.is_valid(gspas_id):
        id_vals.append(ObjectId(gspas_id))
    id_or = []
    for v in id_vals:
        id_or.append({"gspas_id": v})
        id_or.append({"process_sheet_id": v})

    els = await db.gspas_elements_v2.find({"$or": id_or}).sort("sort_no", 1).to_list(500)
    if not els:
        # Legacy collection fallback
        try:
            els = await db.process_sheet_elements_v2.find({"$or": id_or}).sort("sort_no", 1).to_list(500)
        except Exception:
            els = []

    norm = []
    for e in els:
        ed = serialize_doc(e)
        if not ed.get("elem_text"):
            ed["elem_text"] = ed.get("element_text", "")
        norm.append(ed)
    return norm

@app.get("/erp/gspas/{gspas_id}/structure")
async def erp_get_gspas_structure(gspas_id: str, current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    gspas = None
    if ObjectId.is_valid(gspas_id):
        gspas = await db.gspas.find_one({"_id": ObjectId(gspas_id)})
    if not gspas:
        # Legacy master fallback
        if ObjectId.is_valid(gspas_id):
            gspas = await db.process_sheets.find_one({"_id": ObjectId(gspas_id)})
        if not gspas and ObjectId.is_valid(gspas_id):
            gspas = await db.process_sheet.find_one({"_id": ObjectId(gspas_id)})
    if not gspas:
        raise HTTPException(status_code=404, detail="gspas not found")

    # Normalize legacy master fields.
    gspas = dict(gspas)
    if not gspas.get("gspas_number"):
        gspas["gspas_number"] = gspas.get("process_sheet_number", "")

    id_vals = [gspas_id]
    if ObjectId.is_valid(gspas_id):
        id_vals.append(ObjectId(gspas_id))
    id_or = []
    for v in id_vals:
        id_or.append({"gspas_id": v})
        id_or.append({"process_sheet_id": v})

    els  = await db.gspas_elements_v2.find({"$or": id_or}).sort("sort_no", 1).to_list(500)
    tls  = await db.gspas_tools.find({"$or": id_or}).to_list(500)
    pts  = await db.gspas_parts.find({"$or": id_or}).to_list(500)
    fmea = await db.gspas_fmea.find({"$or": id_or}).to_list(500)
    cp   = await db.gspas_control_plan.find({"$or": id_or}).to_list(500)
    dependencies = await db.gspas_dependencies.find({"$or": id_or}).to_list(500)
    videos = await db.wes_videos.find({"$or": id_or}).to_list(50)

    # Legacy detail fallback for older seeded data.
    if not els:
        try:
            els = await db.process_sheet_elements_v2.find({"$or": id_or}).sort("sort_no", 1).to_list(500)
        except Exception:
            els = []
    if not fmea:
        try:
            fmea = await db.process_sheet_fmea.find({"$or": id_or}).to_list(500)
        except Exception:
            fmea = []
    if not cp:
        try:
            cp = await db.process_sheet_control_plan.find({"$or": id_or}).to_list(500)
        except Exception:
            cp = []

    # Cross-version fallback: if this specific ID has no content, pull from sibling versions by gspas_number.
    if not els:
        gno = str(gspas.get("gspas_number") or "").strip()
        if gno:
            base_no = gno.split("_v")[0] if "_v" in gno else gno
            sibs = await db.gspas.find({"gspas_number": {"$regex": f"^{re.escape(base_no)}"}}).sort("updated_at", -1).to_list(50)
            for s in sibs:
                sid = str(s.get("_id", ""))
                if not sid:
                    continue
                sid_vals = [sid]
                if ObjectId.is_valid(sid):
                    sid_vals.append(ObjectId(sid))
                sid_or = []
                for v in sid_vals:
                    sid_or.append({"gspas_id": v})
                    sid_or.append({"process_sheet_id": v})
                probe_els = await db.gspas_elements_v2.find({"$or": sid_or}).sort("sort_no", 1).to_list(500)
                if not probe_els:
                    try:
                        probe_els = await db.process_sheet_elements_v2.find({"$or": sid_or}).sort("sort_no", 1).to_list(500)
                    except Exception:
                        probe_els = []
                if probe_els:
                    els = probe_els
                    if not fmea:
                        fmea = await db.gspas_fmea.find({"$or": sid_or}).to_list(500)
                        if not fmea:
                            try:
                                fmea = await db.process_sheet_fmea.find({"$or": sid_or}).to_list(500)
                            except Exception:
                                fmea = []
                    if not cp:
                        cp = await db.gspas_control_plan.find({"$or": sid_or}).to_list(500)
                        if not cp:
                            try:
                                cp = await db.process_sheet_control_plan.find({"$or": sid_or}).to_list(500)
                            except Exception:
                                cp = []
                    break
    tl_map = {}
    for t in tls: tl_map.setdefault(t.get("elem_no",""), []).append(serialize_doc(t))
    pt_map = {}
    for p in pts: pt_map.setdefault(p.get("elem_no",""), []).append(serialize_doc(p))
    elements = []
    for e in els:
        ed = serialize_doc(e); en = ed.get("elem_no","")
        if not ed.get("elem_text"):
            ed["elem_text"] = ed.get("element_text", "")
        ed["tools"] = tl_map.get(en, []);  ed["parts"] = pt_map.get(en, [])
        elements.append(ed)
    return {
        "gspas": serialize_doc(gspas), 
        "elements": elements,
        "tools": [serialize_doc(t) for t in tls],
        "parts": [serialize_doc(p) for p in pts],
        "fmea": [serialize_doc(f) for f in fmea],
        "control_plan": [serialize_doc(c) for c in cp],
        "dependencies": [serialize_doc(d) for d in dependencies],
        "videos": [serialize_doc(v) for v in videos]
    }

@app.post("/erp/gspas-doc/{collection}")
async def create_gspas_doc(collection: str, doc: dict, current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    if not hasattr(db, collection):
        raise HTTPException(status_code=400, detail="Invalid collection")
    doc["created_at"] = datetime.utcnow()
    res = await getattr(db, collection).insert_one(doc)
    return {"status": "ok", "_id": str(res.inserted_id)}

@app.put("/erp/gspas-doc/{collection}/{doc_id}")
async def update_gspas_doc(collection: str, doc_id: str, updates: dict, current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    if not hasattr(db, collection):
        raise HTTPException(status_code=400, detail="Invalid collection")
    if "_id" in updates: del updates["_id"]
    res = await getattr(db, collection).update_one({"_id": ObjectId(doc_id)}, {"$set": updates})
    if res.matched_count == 0: raise HTTPException(status_code=404, detail="Not found")
    return {"status": "ok", "modified": res.modified_count}

@app.delete("/erp/gspas-doc/{collection}/{doc_id}")
async def delete_gspas_doc(collection: str, doc_id: str, current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    if not hasattr(db, collection):
        raise HTTPException(status_code=400, detail="Invalid collection")
    res = await getattr(db, collection).delete_one({"_id": ObjectId(doc_id)})
    if res.deleted_count == 0: raise HTTPException(status_code=404, detail="Not found")
    return {"status": "ok"}

@app.get("/admin/wes/versions/{wes_number}")
async def get_wes_version_history(wes_number: str, current_user: dict = Depends(get_current_user)):
    require_admin_or_approver(current_user)
    from database import get_wes_versions_collection
    versions = await get_wes_versions_collection().find({"wes_number": wes_number}).sort("version", -1).to_list(100)
    return serialize_doc(versions)

@app.post("/admin/wes/rollback")
async def rollback_wes_version(body: dict, current_user: dict = Depends(get_current_user)):
    require_admin(current_user)
    wes_no = body.get("wes_number")
    version_id = body.get("version_id")
    if not wes_no or not version_id: raise HTTPException(status_code=400, detail="wes_number and version_id required")
    
    from database import get_wes_versions_collection, get_videos_collection
    ver = await get_wes_versions_collection().find_one({"_id": ObjectId(version_id)})
    if not ver: raise HTTPException(status_code=404, detail="Version not found")
    
    # Restore the video document from snapshot
    snapshot_data = ver["data"]
    if "_id" in snapshot_data: del snapshot_data["_id"]
    await get_videos_collection().update_one({"wes_number": wes_no}, {"$set": snapshot_data})
    
    return {"status": "rolled_back", "version": ver["version"]}

def require_admin_or_approver(current_user: dict):
    if current_user.get("role") not in ["admin", "approver"]:
        raise HTTPException(status_code=403, detail="Admin or Approver access required")

# =============== PROACTIVE CHANGE MANAGEMENT LOGIC ===============

def calculate_gspas_diff(old_elements: list, new_elements: list):
    """
    Compares two lists of GSPAS elements and identifies:
    - Added steps
    - Removed steps
    - Modified steps (text or metadata changes)
    """
    diff = {"added": [], "removed": [], "modified": []}
    
    old_map = {str(e.get("elem_no")): e for e in old_elements}
    new_map = {str(e.get("elem_no")): e for e in new_elements}
    
    # Identify Added and Modified
    for en, new_e in new_map.items():
        if en not in old_map:
            diff["added"].append(new_e)
        else:
            old_e = old_map[en]
            # Compare text content and other critical fields
            if (new_e.get("elem_text") != old_e.get("elem_text") or 
                new_e.get("va_nva") != old_e.get("va_nva") or
                new_e.get("work_pos") != old_e.get("work_pos")):
                diff["modified"].append({"old": old_e, "new": new_e})
                
    # Identify Removed
    for en, old_e in old_map.items():
        if en not in new_map:
            diff["removed"].append(old_e)
            
    return diff

@app.get("/admin/change-requests")
async def get_change_requests(current_user: dict = Depends(get_current_user)):
    require_admin_or_approver(current_user)
    from database import get_change_requests_collection
    reqs = await get_change_requests_collection().find().sort("submitted_at", -1).to_list(100)
    return serialize_doc(reqs)

@app.post("/admin/change-requests/{request_id}/approve")
async def approve_change_request(request_id: str, decision: ApprovalDecision, current_user: dict = Depends(get_current_user)):
    require_admin_or_approver(current_user)
    from database import get_database, get_change_requests_collection, get_wes_versions_collection, get_videos_collection, get_operator_tasks_collection, get_gspas_collection
    db = get_database()
    
    req = await get_change_requests_collection().find_one({"_id": ObjectId(request_id)})
    if not req: raise HTTPException(status_code=404, detail="Request not found")
    
    # 1. Snapshot Current WES (if exists)
    gspas = await db.gspas.find_one({"_id": ObjectId(req["gspas_id"])})
    gspas_no = gspas["gspas_number"] if gspas else "Unknown"
    
    video = await get_videos_collection().find_one({"gspas_number": gspas_no})
    if video:
        version_num = (await get_wes_versions_collection().count_documents({"wes_number": video.get("wes_number")})) + 1
        snapshot = {
            "wes_number": video.get("wes_number"),
            "version": version_num,
            "data": serialize_doc(video),
            "created_at": datetime.utcnow(),
            "created_by": current_user["username"],
            "status": "archived"
        }
        await get_wes_versions_collection().insert_one(snapshot)

    # 2. Update Request Status
    await get_change_requests_collection().update_one(
        {"_id": ObjectId(request_id)},
        {"$set": {
            "status": "approved",
            "reviewed_by": current_user["username"],
            "reviewed_at": datetime.utcnow(),
            "comments": decision.comments
        }}
    )
    
    # 3. Trigger Operator Tasks for Added Steps
    changes = req.get("changes", {})
    if changes.get("added"):
        await get_operator_tasks_collection().insert_one({
            "station_id": gspas.get("station_id", "STN-001"),
            "gspas_id": req["gspas_id"],
            "gspas_number": gspas_no,
            "type": "record_video",
            "description": f"New engineering steps added to GSPAS {gspas_no}. Please record updated WES video.",
            "status": "pending",
            "created_at": datetime.utcnow()
        })
        
    return {"status": "approved"}

@app.get("/admin/analytics/volatility")
async def get_volatility_analytics(current_user: dict = Depends(get_current_user)):
    require_admin(current_user)
    from database import get_database, get_change_requests_collection
    pipeline = [
        {"$match": {"status": "approved"}},
        {"$group": {
            "_id": "$gspas_id",
            "change_count": {"$sum": 1},
            "last_change": {"$max": "$reviewed_at"}
        }},
        {"$sort": {"change_count": -1}},
        {"$limit": 10}
    ]
    results = await get_change_requests_collection().aggregate(pipeline).to_list(10)
    db = get_database()
    for r in results:
        g = await db.gspas.find_one({"_id": ObjectId(r["_id"])})
        r["gspas_number"] = g["gspas_number"] if g else "Unknown"
        r["risk_level"] = "high" if r["change_count"] > 3 else "medium" if r["change_count"] > 1 else "low"
    return serialize_doc(results)

@app.get("/operator/tasks")
async def get_operator_tasks(current_user: dict = Depends(get_current_user)):
    from database import get_operator_tasks_collection
    tasks = await get_operator_tasks_collection().find({"status": "pending"}).sort("created_at", -1).to_list(100)
    return serialize_doc(tasks)

@app.post("/operator/tasks/{task_id}/complete")
async def complete_operator_task(task_id: str, current_user: dict = Depends(get_current_user)):
    from database import get_operator_tasks_collection
    await get_operator_tasks_collection().update_one(
        {"_id": ObjectId(task_id)},
        {"$set": {
            "status": "completed",
            "completed_at": datetime.utcnow()
        }}
    )
    return {"status": "ok"}

@app.get("/erp/gspas_structures_bulk")
async def erp_get_gspas_structures_bulk(current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    els  = await db.gspas_elements_v2.find().to_list(10000)
    fmea = await db.gspas_fmea.find().to_list(10000)
    cps  = await db.gspas_control_plan.find().to_list(10000)
    vids = await db.wes_videos.find().to_list(10000)
    
    result = {}
    for items, key in [(els, "elements"), (fmea, "fmea"), (cps, "control_plan"), (vids, "videos")]:
        for idx in items:
            gid = idx.get("gspas_id", "")
            if gid not in result: result[gid] = {"elements": [], "fmea": [], "control_plan": [], "videos": []}
            result[gid][key].append(serialize_doc(idx))
    return result

@app.put("/erp/gspas/{gspas_id}/structure")
async def erp_update_gspas_structure(gspas_id: str, body: dict, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    from database import get_database
    db = get_database()
    if not await db.gspas.find_one({"_id": ObjectId(gspas_id)}):
        raise HTTPException(status_code=404, detail="gspas not found")
    if "gspas" in body:
        upd = {k: v for k, v in body["gspas"].items() if k not in ["_id","created_at"]}
        upd.update({"updated_at": datetime.utcnow(), "updated_by": current_user.get("username")})
        await db.gspas.update_one({"_id": ObjectId(gspas_id)}, {"$set": upd})
    if "elements" in body:
        # PROACTIVE CHANGE DETECTION: Capture diff before wiping the old structure
        old_elements = await db.gspas_elements_v2.find({"gspas_id": gspas_id}).to_list(1000)
        new_elements = body["elements"]
        diff = calculate_gspas_diff(old_elements, new_elements)
        
        if diff["added"] or diff["removed"] or diff["modified"]:
            from database import get_change_requests_collection
            await get_change_requests_collection().insert_one({
                "gspas_id": gspas_id,
                "changes": serialize_doc(diff),
                "status": "pending",
                "submitted_at": datetime.utcnow(),
                "submitted_by": current_user.get("username", "system")
            })

        # Wipe old elements, tools, and parts for this gspas to ensure perfect sync
        await db.gspas_elements_v2.delete_many({"gspas_id": gspas_id})
        await db.gspas_tools.delete_many({"gspas_id": gspas_id})
        await db.gspas_parts.delete_many({"gspas_id": gspas_id})

        for e in body["elements"]:
            en = e.get("elem_no")
            # 1. Save Element
            ed = {k: v for k, v in e.items() if k not in ["_id", "tools", "parts"]}
            ed["gspas_id"] = gspas_id
            await db.gspas_elements_v2.insert_one(ed)

            # 2. Save Embedded Tools
            if "tools" in e and isinstance(e["tools"], list):
                for t in e["tools"]:
                    td = {k: v for k, v in t.items() if k != "_id"}
                    td["gspas_id"] = gspas_id
                    td["elem_no"] = en # Enforce linkage
                    await db.gspas_tools.insert_one(td)
            
            # 3. Save Embedded Parts
            if "parts" in e and isinstance(e["parts"], list):
                for p in e["parts"]:
                    pd = {k: v for k, v in p.items() if k != "_id"}
                    pd["gspas_id"] = gspas_id
                    pd["elem_no"] = en # Enforce linkage
                    await db.gspas_parts.insert_one(pd)

    # Legacy per-tab updates (optional, still useful if user uses separate tabs)
    if "tools" in body:
        await db.gspas_tools.delete_many({"gspas_id": gspas_id})
        for t in body["tools"]:
            td = {k: v for k, v in t.items() if k != "_id"}; td["gspas_id"] = gspas_id
            await db.gspas_tools.insert_one(td)
    if "parts" in body:
        await db.gspas_parts.delete_many({"gspas_id": gspas_id})
        for p in body["parts"]:
            pd = {k: v for k, v in p.items() if k != "_id"}; pd["gspas_id"] = gspas_id
            await db.gspas_parts.insert_one(pd)
    if "fmea" in body:
        await db.gspas_fmea.delete_many({"gspas_id": gspas_id})
        for f in body["fmea"]:
            fd = {k: v for k, v in f.items() if k != "_id"}; fd["gspas_id"] = gspas_id
            await db.gspas_fmea.insert_one(fd)
    if "gspas_cp_header" in body:
        await db.gspas.update_one({"_id": ObjectId(gspas_id)}, {"$set": {"cp_header": body["gspas_cp_header"]}})
    if "control_plan" in body or "cp" in body:
        cp_data = body.get("control_plan") or body.get("cp") or []
        await db.gspas_control_plan.delete_many({"gspas_id": gspas_id})
        for c in cp_data:
            cd = {k: v for k, v in c.items() if k != "_id"}; cd["gspas_id"] = gspas_id
            await db.gspas_control_plan.insert_one(cd)
    if "dependencies" in body:
        await db.gspas_dependencies.delete_many({"gspas_id": gspas_id})
        for d in body["dependencies"]:
            dd = {k: v for k, v in d.items() if k != "_id"}; dd["gspas_id"] = gspas_id
            await db.gspas_dependencies.insert_one(dd)
    return {"status": "ok", "message": "gspas structure updated successfully", "gspas_id": gspas_id}

@app.get("/erp/gspas/{gspas_id}/export-excel")
async def erp_export_gspas_excel(gspas_id: str, current_user: dict = Depends(get_current_user)):
    import openpyxl, tempfile, os
    from openpyxl.styles import Font, PatternFill
    from fastapi.responses import FileResponse
    from database import get_database
    db = get_database()
    gspas = await db.gspas.find_one({"_id": ObjectId(gspas_id)})
    if not gspas: raise HTTPException(status_code=404, detail="gspas not found")
    els  = await db.gspas_elements_v2.find({"gspas_id": gspas_id}).sort("sort_no", 1).to_list(500)
    tls  = await db.gspas_tools.find({"gspas_id": gspas_id}).to_list(500)
    pts  = await db.gspas_parts.find({"gspas_id": gspas_id}).to_list(500)
    fmea = await db.gspas_fmea.find({"gspas_id": gspas_id}).to_list(500)
    cp   = await db.gspas_control_plan.find({"gspas_id": gspas_id}).to_list(500)
    wb = openpyxl.Workbook()
    hdr_font = Font(bold=True, color="FFFFFF")
    hdr_fill = PatternFill("solid", fgColor="1E3A5F")
    def write_header(ws, headers):
        for c, h in enumerate(headers, 1):
            cell = ws.cell(1, c, h); cell.font = hdr_font; cell.fill = hdr_fill
    # Sheet 1
    ws1 = wb.active; ws1.title = "gspas"
    h1 = ["Sort No","Elem No","Record Typ","Elem Text","Process Function","Elem Remarks","AI Time","Eff In Date","Eff Out Date"]
    write_header(ws1, h1)
    for i, e in enumerate(els, 2):
        ws1.cell(i,1,e.get("sort_no")); ws1.cell(i,2,e.get("elem_no")); ws1.cell(i,3,"Element")
        ws1.cell(i,4,e.get("elem_text")); ws1.cell(i,5,e.get("process_function")); ws1.cell(i,6,e.get("elem_remarks"))
        ws1.cell(i,7,e.get("ai_time")); ws1.cell(i,8,e.get("eff_in_date")); ws1.cell(i,9,e.get("eff_out_date"))
    # Sheet 2 FMEA
    ws2 = wb.create_sheet("FMEA")
    h2 = ["Process Function","Failure Mode","Effects","Severity","Occurrence","Detection","RPN","Class"]
    write_header(ws2, h2)
    for i, f in enumerate(fmea, 2):
        ws2.cell(i,1,f.get("process_function")); ws2.cell(i,2,f.get("failure_mode"))
        ws2.cell(i,3,"; ".join(f.get("effects",[]))); ws2.cell(i,4,f.get("severity"))
        ws2.cell(i,5,f.get("occurrence")); ws2.cell(i,6,f.get("detection")); ws2.cell(i,7,f.get("rpn")); ws2.cell(i,8,f.get("class_",""))
    # Sheet 3 Dependencies
    ws3 = wb.create_sheet("Dependencies")
    h3 = ["gspas Number", "Process Title", "Status"]
    write_header(ws3, h3)
    deps = await db.gspas_dependencies.find({"gspas_id": gspas_id}).to_list(500)
    for i, d in enumerate(deps, 2):
        ws3.cell(i,1,d.get("gspas_number")); ws3.cell(i,2,d.get("process_title")); ws3.cell(i,3,d.get("status"))
    # Sheet 4 CP
    ws4 = wb.create_sheet("Control Plan")
    h4 = ["Part No","Char No","Product/Process","Spec/Tolerance","Measurement","Sample Size","Freq","Control Record","Method","Reaction"]
    write_header(ws4, h4)
    cp = await db.gspas_control_plan.find({"gspas_id": gspas_id}).to_list(500)
    for i, c in enumerate(cp, 2):
        ws4.cell(i,1,c.get("part_no")); ws4.cell(i,2,c.get("char_no"))
        ws4.cell(i,3,c.get("product_process")); ws4.cell(i,4,c.get("spec_tolerance"))
        ws4.cell(i,5,c.get("measurement")); ws4.cell(i,6,c.get("sample_size") or c.get("size"))
        ws4.cell(i,7,c.get("frequency") or c.get("freq")); ws4.cell(i,8,c.get("control_record"))
        ws4.cell(i,9,c.get("control_method") or c.get("method")); ws4.cell(i,10,c.get("reaction_plan") or c.get("reaction"))
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx"); wb.save(tmp.name); tmp.close()
    filename = f"{gspas.get('gspas_number','gspas')}_v{gspas.get('version',1)}.xlsx"
    return FileResponse(tmp.name, filename=filename, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ==================== END gspas (FEATURE 3) ====================

# ====================================================================================
# FEATURE 4 - PROCESS TREE & STATION ROUTING
# ====================================================================================

# Models handles AssignGspasBody, AssignElementsBody, MoveElementBody

class ElementAssignmentReq(BaseModel):
    element_id: str
    station_id: str
    operator_id: Optional[str] = None
    sequence: int = 1

class BulkAssignmentPayload(BaseModel):
    assignments: List[ElementAssignmentReq]

# -- Hierarchy helpers --------------------------------------------------------------
@app.get("/erp/lines")
async def erp_get_lines(current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    lines = await db.lines.find({}).sort("line_code", 1).to_list(100)
    return [serialize_doc(ln) for ln in lines]


@app.get("/erp/stations/{station_id}/gspas")
async def erp_get_station_gspas(station_id: str, current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    # Find active maps for this station, regardless of operator
    maps = await db.gspas_station_map.find({
        "station_id": station_id,
        "status": {"$ne": "archived"}
    }).to_list(100)
    
    results = []
    # Use a set to avoid duplicate gspas_ids if assigned to multiple operators
    seen = set()
    for m in maps:
        gid = m.get("gspas_id")
        if not gid or gid in seen:
            continue
        seen.add(gid)
        
        g = await db.gspas.find_one({"_id": ObjectId(gid)}) if ObjectId.is_valid(gid) else None
        if not g and ObjectId.is_valid(gid):
            g = await db.process_sheets.find_one({"_id": ObjectId(gid)})
        if not g and ObjectId.is_valid(gid):
            g = await db.process_sheet.find_one({"_id": ObjectId(gid)})
            
        if g:
            results.append({
                "gspas_id": str(g["_id"]),
                "gspas_number": g.get("gspas_number", "-"),
                "process_title": g.get("process_title", "-"),
                "version": m.get("version", 1),
                "map_id": str(m["_id"])
            })
    return results

@app.get("/erp/stations/{station_id}/operators/{operator_id}/gspas")
async def erp_get_assigned_gspas(station_id: str, operator_id: str, current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    # Find active maps for this station and operator
    maps = await db.gspas_station_map.find({
        "station_id": station_id,
        "operator_id": operator_id,
        "status": {"$ne": "archived"}
    }).to_list(100)
    
    results = []
    for m in maps:
        gid = m.get("gspas_id")
        g = await db.gspas.find_one({"_id": ObjectId(gid)}) if ObjectId.is_valid(gid) else None
        if not g and ObjectId.is_valid(gid):
            g = await db.process_sheets.find_one({"_id": ObjectId(gid)})
        if not g and ObjectId.is_valid(gid):
            g = await db.process_sheet.find_one({"_id": ObjectId(gid)})
            
        if g:
            results.append({
                "gspas_id": str(g["_id"]),
                "gspas_number": g.get("gspas_number", "-"),
                "process_title": g.get("process_title", "-"),
                "version": m.get("version", 1),
                "map_id": str(m["_id"])
            })
    return results

class ApprovalBody(BaseModel):
    gspas_id: Optional[str] = None
    station_id: Optional[str] = None
    notes: Optional[str] = None

# -- Tree views ----------------------------------------------------------------------
@app.get("/erp/tree")
async def erp_full_tree(line_code: Optional[str] = None, model_code: Optional[str] = None,
                         current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()

    async def _find_gspas_doc(gid_raw):
        gid = str(gid_raw or "")
        doc = None
        if ObjectId.is_valid(gid):
            doc = await db.gspas.find_one({"_id": ObjectId(gid)})
        if not doc and ObjectId.is_valid(gid):
            doc = await db.process_sheets.find_one({"_id": ObjectId(gid)})
        if not doc and ObjectId.is_valid(gid):
            doc = await db.process_sheet.find_one({"_id": ObjectId(gid)})
        if doc and not doc.get("gspas_number"):
            doc["gspas_number"] = doc.get("process_sheet_number", "")
        return doc

    async def _resolve_active_gspas(gid_raw, map_doc=None):
        gid = str(gid_raw or "")
        gdoc = await _find_gspas_doc(gid)
        if not gdoc:
            return gid, None

        gno = str(gdoc.get("gspas_number") or map_doc.get("gspas_number") if map_doc else gdoc.get("gspas_number") or "")
        gst = str(gdoc.get("status") or "").lower()
        looks_archived = ("_archived_" in gno) or (gst == "archived")
        if not looks_archived:
            return gid, gdoc

        # Mapping points to archived version; resolve latest non-archived sibling.
        base_no = gno.split("_v")[0] if "_v" in gno else gno
        if not base_no:
            return gid, gdoc

        sibs = await db.gspas.find({
            "gspas_number": {"$regex": f"^{re.escape(base_no)}"},
            "status": {"$nin": ["archived", "Archived", "ARCHIVED"]}
        }).sort("version", -1).to_list(20)

        if sibs:
            chosen = sibs[0]
            return str(chosen["_id"]), chosen
        return gid, gdoc

    line_q = {"line_code": line_code} if line_code else {}
    lines = await db.lines.find(line_q).sort("line_code", 1).to_list(10)
    result = []
    for ln in lines:
        lc = ln["line_code"]
        stations = await db.stations.find({"line_code": lc, "station_code": {"$exists": True}}).sort("station_code", 1).to_list(50)
        stn_list = []
        for st in stations:
            sid = str(st["_id"])
            maps = await db.gspas_station_map.find({
                "$and": [
                    {"station_id": {"$in": [sid, ObjectId(sid) if ObjectId.is_valid(sid) else sid]}},
                    {"status": {"$ne": "archived"}}
                ]
            }).sort("sequence", 1).to_list(50)
            if not maps:
                # Legacy fallback map collection support.
                try:
                    legacy_maps = await db.process_sheet_station_map.find({
                        "$and": [
                            {"station_id": {"$in": [sid, ObjectId(sid) if ObjectId.is_valid(sid) else sid]}},
                            {"status": {"$ne": "archived"}}
                        ]
                    }).sort("sequence", 1).to_list(50)
                except Exception:
                    legacy_maps = []
                # Normalize legacy map shape into current expected keys.
                for lm in legacy_maps:
                    if "gspas_id" not in lm:
                        lm["gspas_id"] = lm.get("process_sheet_id")
                    if "gspas_number" not in lm:
                        lm["gspas_number"] = lm.get("process_sheet_number")
                maps = legacy_maps
            gspas_list = []
            for m in maps:
                gid = m.get("gspas_id")
                resolved_gid, gr = await _resolve_active_gspas(gid, m)
                effective_gid = resolved_gid or str(gid or "")

                # If this mapping only resolves to archived/noisy record, skip from tree cards.
                if gr:
                    gno_chk = str(gr.get("gspas_number") or "")
                    gst_chk = str(gr.get("status") or "").lower()
                    if ("_archived_" in gno_chk) or (gst_chk == "archived"):
                        continue

                all_elems_count = await db.gspas_elements_v2.count_documents({
                    "$or": [
                        {"gspas_id": effective_gid},
                        {"gspas_id": ObjectId(effective_gid) if ObjectId.is_valid(effective_gid) else effective_gid},
                        {"process_sheet_id": effective_gid},
                        {"process_sheet_id": ObjectId(effective_gid) if ObjectId.is_valid(effective_gid) else effective_gid},
                    ]
                })
                if all_elems_count == 0:
                    try:
                        all_elems_count = await db.process_sheet_elements_v2.count_documents({
                            "$or": [
                                {"gspas_id": effective_gid},
                                {"gspas_id": ObjectId(effective_gid) if ObjectId.is_valid(effective_gid) else effective_gid},
                                {"process_sheet_id": effective_gid},
                                {"process_sheet_id": ObjectId(effective_gid) if ObjectId.is_valid(effective_gid) else effective_gid},
                            ]
                        })
                    except Exception:
                        all_elems_count = 0
                order = m.get("element_order") or {}
                summary = "Full Assignment"
                if order and len(order) < all_elems_count:
                    eids = [ObjectId(eid) for eid in order.keys() if ObjectId.is_valid(eid)]
                    assigned_elems = await db.gspas_elements_v2.find({"_id": {"$in": eids}}).to_list(100)
                    nos = sorted([str(e.get("elem_no") or "") for e in assigned_elems if e.get("elem_no")])
                    summary = ", ".join(nos) if nos else "Partial"

                wes = await db.videos.find_one({
                    "station_id": sid,
                    "$or": [
                        {"gspas_id": effective_gid},
                        {"gspas_id": gid},
                    ]
                })
                gspas_list.append({
                    "_id": effective_gid, "gspas_number": gr.get("gspas_number") if gr else (m.get("gspas_number") or "-"),
                    "process_title": gr.get("process_title") if gr else (m.get("process_title") or "-"),
                    "sequence": m.get("sequence"), "status": m.get("status"),
                    "assignment_summary": summary, "map_id": str(m["_id"]),
                    "wes_status": wes.get("review_status") if wes else None
                })
            stn_list.append({**serialize_doc(st), "gspas": gspas_list})
        result.append({**serialize_doc(ln), "stations": stn_list})
    return result

@app.get("/erp/station-hierarchy")
async def erp_station_hierarchy(current_user: dict = Depends(get_current_user)):
    try:
        from database import get_database
        db = get_database()
        all_lines = await db.lines.find().sort("line_code", 1).to_list(100)
        all_stations = await db.stations.find().to_list(2000)
        all_operators = await db.operators.find().to_list(2000)
        all_maps = await db.gspas_station_map.find({"status": {"$ne": "archived"}}).sort("sequence", 1).to_list(10000)
        if not all_maps:
            try:
                all_maps = await db.process_sheet_station_map.find({"status": {"$ne": "archived"}}).sort("sequence", 1).to_list(10000)
                for lm in all_maps:
                    if "gspas_id" not in lm:
                        lm["gspas_id"] = lm.get("process_sheet_id")
                    if "gspas_number" not in lm:
                        lm["gspas_number"] = lm.get("process_sheet_number")
            except Exception:
                all_maps = []
        
        line_to_stations = {}
        for st in all_stations:
            lc = st.get("line_code")
            if lc not in line_to_stations: line_to_stations[lc] = []
            line_to_stations[lc].append(st)
            
        station_to_maps = {}
        for m in all_maps:
            sid = str(m.get("station_id"))
            if sid not in station_to_maps: station_to_maps[sid] = []
            station_to_maps[sid].append(m)
            
        op_lookup = {str(o.get("id")): o for o in all_operators}
        for o in all_operators: op_lookup[str(o["_id"])] = o
        
        # New: Station ID -> List of Operators
        station_to_operators = {}
        for o in all_operators:
            sid = str(o.get("station_id") or "")
            if sid:
                if sid not in station_to_operators: station_to_operators[sid] = []
                station_to_operators[sid].append(o)
            
        hierarchy = []
        # Custom Order: Logistics -> L1 -> L2 -> OTA
        LINE_ORDER = {"LOGISTICS": 0, "L1": 1, "L2": 2, "OTA": 3}
        all_lines.sort(key=lambda x: LINE_ORDER.get(x.get("line_code"), 99))
        
        for ln in all_lines:
            lc = ln["line_code"]
            stn_list = []
            for st in line_to_stations.get(lc, []):
                sid = str(st["_id"])
                maps_for_stn = station_to_maps.get(sid, [])
                op_buckets = {}
                # Ensure all operators officially at this station are in the view
                for op in station_to_operators.get(sid, []):
                    op_buckets[str(op["_id"])] = []
                
                # Add those with actual gspas assignments
                for m in maps_for_stn:
                    op_id = str(m.get("operator_id") or "Default")
                    if op_id not in op_buckets: op_buckets[op_id] = []
                    op_buckets[op_id].append(m)
                
                op_list = []
                for op_id, op_maps in op_buckets.items():
                    op_info = op_lookup.get(op_id)
                    g_list = []
                    for m in op_maps:
                        gid = m.get("gspas_id")
                        gdoc = None
                        if ObjectId.is_valid(str(gid or "")):
                            gdoc = await db.gspas.find_one({"_id": ObjectId(str(gid))})
                        if gdoc and (str(gdoc.get("status") or "").lower() == "archived" or "_archived_" in str(gdoc.get("gspas_number") or "")):
                            # Skip archived snapshots in hierarchy cards.
                            continue
                        g_list.append({
                            "gspas_id": str(gid),
                            "map_id": str(m["_id"]),
                            "gspas_number": (gdoc.get("gspas_number") if gdoc else None) or m.get("gspas_number") or (str(gid)[:8] if gid else "Unknown"),
                            "process_title": (gdoc.get("process_title") if gdoc else None) or m.get("process_title") or "-",
                            "status": m.get("status"),
                            "summary": m.get("assignment_summary", "Full Assignment")
                        })
                    
                    op_qps = "General"
                    op_name = "Station Pool"
                    if op_info:
                        op_qps = op_info.get("qps_id") or "General"
                        if not op_qps and "qps_id" not in op_info: op_qps = op_id
                        op_name = op_info.get("name") or "Unknown"
                        
                    op_list.append({
                        "id": op_id,
                        "qps_id": op_qps,
                        "name": op_name,
                        "assignments": g_list
                    })
                stn_list.append({
                    "id": sid,
                    "station_code": st.get("station_code", "-"),
                    "name": st.get("name", ""),
                    "operators": op_list
                })
            hierarchy.append({"line_code": lc, "name": ln.get("name", ""), "stations": stn_list})
        return hierarchy
    except Exception as e:
        import traceback
        print(traceback.format_exc())
        return []

@app.get("/erp/gspas/{gspas_id}/tree")
async def erp_gspas_tree(gspas_id: str, current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    gspas = await db.gspas.find_one({"_id": ObjectId(gspas_id)})
    if not gspas: raise HTTPException(status_code=404, detail="gspas not found")
    maps = await db.gspas_station_map.find({"gspas_id": gspas_id, "status": {"$ne": "archived"}}).sort("sequence", 1).to_list(50)
    stations = []
    for m in maps:
        sid = m.get("station_id")
        st = await db.stations.find_one({"_id": ObjectId(sid)}) if ObjectId.is_valid(sid) else None
        stations.append({**serialize_doc(m), "station": serialize_doc(st) if st else {}})
    return {"gspas": serialize_doc(gspas), "stations": stations}

# Models handles ReorderBody

@app.post("/erp/stations/{station_id}/reorder-gspas")
async def reorder_gspas(station_id: str, body: ReorderBody, current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    for idx, mid in enumerate(body.map_ids):
        if ObjectId.is_valid(mid):
            await db.gspas_station_map.update_one(
                {"_id": ObjectId(mid), "station_id": station_id},
                {"$set": {"sequence": idx + 1}}
            )
    return {"status": "success"}

# -- Drag-drop routing ops -----------------------------------------------------------
@app.put("/erp/tree/assign-gspas")
async def erp_assign_gspas(body: AssignGspasBody, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    from database import get_database
    from bson.errors import InvalidId
    db = get_database()
    # Validate station + gspas exist
    try:
        st_query = {"_id": ObjectId(body.station_id)}
        gspas_query = {"_id": ObjectId(body.gspas_id)}
    except InvalidId:
        raise HTTPException(status_code=400, detail="Invalid Station or gspas ID (Undefined dropdown selected?)")
    if not await db.stations.find_one(st_query):
        raise HTTPException(status_code=404, detail="Station not found")
    gspas = await db.gspas.find_one({"_id": ObjectId(body.gspas_id)})
    if not gspas:
        gspas = await db.process_sheets.find_one({"_id": ObjectId(body.gspas_id)})
    if not gspas:
        gspas = await db.process_sheet.find_one({"_id": ObjectId(body.gspas_id)})
    if not gspas: raise HTTPException(status_code=404, detail="gspas not found")
    # Upsert the mapping
    now = datetime.utcnow()
    existing = await db.gspas_station_map.find_one({"gspas_id": body.gspas_id, "station_id": body.station_id})
    if existing:
        await db.gspas_station_map.update_one(
            {"_id": existing["_id"]},
            {"$set": {"sequence": body.sequence, "status": "draft", "operator_id": body.operator_id, "updated_at": now, "updated_by": current_user.get("username")}}
        )
        doc = await db.gspas_station_map.find_one({"_id": existing["_id"]})
    else:
        station = await db.stations.find_one({"_id": ObjectId(body.station_id)})
        insert_doc = {
            "gspas_id": body.gspas_id, "station_id": body.station_id,
            "line_code": station.get("line_code", ""), "sequence": body.sequence,
            "status": "draft", "version": 1, "operator_id": body.operator_id,
            "created_by": current_user.get("username"), "created_at": now
        }
        res = await db.gspas_station_map.insert_one(insert_doc)
        doc = await db.gspas_station_map.find_one({"_id": res.inserted_id})
    return serialize_doc(doc)

@app.put("/erp/tree/assign-elements")
async def erp_assign_elements(body: AssignElementsBody, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    from database import get_database
    db = get_database()
    updated = []
    for i, elem_id in enumerate(body.element_ids):
        seq = body.sequences[i] if body.sequences and i < len(body.sequences) else i + 1
        # Update or create station_element_map entry
        existing = await db.gspas_station_map.find_one({"gspas_id": body.gspas_id, "station_id": body.station_id})
        if not existing:
            raise HTTPException(status_code=400, detail="gspas not assigned to this station. Call assign-gspas first.")
        # Store element order in the map
        await db.gspas_station_map.update_one(
            {"gspas_id": body.gspas_id, "station_id": body.station_id},
            {"$set": {f"element_order.{elem_id}": seq, "updated_at": datetime.utcnow()}}
        )
        updated.append({"element_id": elem_id, "sequence": seq})
    return {"updated": updated, "station_id": body.station_id, "gspas_id": body.gspas_id}

@app.put("/erp/tree/move-element")
async def erp_move_element(body: MoveElementBody, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    from database import get_database
    db = get_database()
    # Remove from old station map
    await db.gspas_station_map.update_one(
        {"gspas_id": body.gspas_id, "station_id": body.from_station_id},
        {"$unset": {f"element_order.{body.element_id}": ""}}
    )
    # Ensure gspas is assigned to target station
    to_station = await db.stations.find_one({"_id": ObjectId(body.to_station_id)})
    existing = await db.gspas_station_map.find_one({"gspas_id": body.gspas_id, "station_id": body.to_station_id})
    if not existing:
        await db.gspas_station_map.insert_one({
            "gspas_id": body.gspas_id, "station_id": body.to_station_id,
            "line_code": to_station.get("line_code", "") if to_station else "",
            "sequence": body.new_sequence, "status": "draft", "version": 1,
            "created_by": current_user.get("username"), "created_at": datetime.utcnow()
        })
    await db.gspas_station_map.update_one(
        {"gspas_id": body.gspas_id, "station_id": body.to_station_id},
        {"$set": {f"element_order.{body.element_id}": body.new_sequence, "updated_at": datetime.utcnow()}}
    )
    return {"message": "Element moved", "element_id": body.element_id, "to_station": body.to_station_id}

# -- Approval flow -------------------------------------------------------------------
@app.post("/erp/tree/submit-approval")
async def erp_submit_approval(body: ApprovalBody, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    from database import get_database
    db = get_database()
    q = {"status": "draft"}
    if body.gspas_id:   q["gspas_id"]   = body.gspas_id
    if body.station_id: q["station_id"] = body.station_id
    maps = await db.gspas_station_map.find(q).to_list(100)
    if not maps: raise HTTPException(status_code=404, detail="No draft assignments found")
    count = 0
    for m in maps:
        await db.gspas_station_map.update_one(
            {"_id": m["_id"]},
            {"$set": {"status": "pending_approval", "submitted_by": current_user.get("username"),
                       "submitted_at": datetime.utcnow(), "notes": body.notes}}
        )
        # BUG: Insert into centralized approval_queue collection as well!
        st = await db.stations.find_one({"_id": ObjectId(m["station_id"])})
        gs = await db.gspas.find_one({"_id": ObjectId(m["gspas_id"])})
        label = f"Assign {gs.get('gspas_number','?')} to {st.get('station_number','?')}"
        await db.approval_queue.insert_one({
            "entity_type": "gspas_routing",
            "entity_id": str(m["_id"]),
            "label": label,
            "notes": body.notes,
            "status": "pending",
            "submitted_by": current_user.get("username"),
            "submitted_at": datetime.utcnow()
        })
        count += 1
    return {"message": f"{count} assignment(s) submitted for approval", "count": count}

@app.post("/erp/tree/approve/{map_id}")
async def erp_approve_routing(map_id: str, current_user: dict = Depends(get_current_user)):
    if current_user.get("role") not in ["admin", "approver"]:
        raise HTTPException(status_code=403, detail="Approver access required")
    from database import get_database
    db = get_database()
    doc = await db.gspas_station_map.find_one({"_id": ObjectId(map_id)})
    if not doc: raise HTTPException(status_code=404, detail="Assignment not found")
    now = datetime.utcnow()
    # Archive old active version if any
    old = await db.gspas_station_map.find_one(
        {"gspas_id": doc["gspas_id"], "station_id": doc["station_id"],
         "status": "active", "_id": {"$ne": ObjectId(map_id)}}
    )
    if old:
        old_v = old.get("version", 1)
        snapshot = dict(old)
        snapshot.pop("_id", None)
        snapshot["version"] = old_v
        snapshot["archived_at"] = now
        await db.routing_versions.insert_one(snapshot)
        await db.gspas_station_map.delete_one({"_id": old["_id"]})
    new_v = (doc.get("version", 1))
    await db.gspas_station_map.update_one(
        {"_id": ObjectId(map_id)},
        {"$set": {"status": "active", "version": new_v, "approved_by": current_user.get("username"), "approved_at": now}}
    )
    return serialize_doc(await db.gspas_station_map.find_one({"_id": ObjectId(map_id)}))

@app.get("/erp/tree/pending-approvals")
async def erp_pending_approvals(current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    maps = await db.gspas_station_map.find({"status": "pending_approval"}).sort("submitted_at", -1).to_list(100)
    result = []
    for m in maps:
        gspas = await db.gspas.find_one({"_id": ObjectId(m["gspas_id"])}) if ObjectId.is_valid(m.get("gspas_id","")) else None
        if not gspas and ObjectId.is_valid(m.get("gspas_id","")):
            gspas = await db.process_sheets.find_one({"_id": ObjectId(m["gspas_id"])})
        if not gspas and ObjectId.is_valid(m.get("gspas_id","")):
            gspas = await db.process_sheet.find_one({"_id": ObjectId(m["gspas_id"])})
        st = await db.stations.find_one({"_id": ObjectId(m["station_id"])}) if ObjectId.is_valid(m.get("station_id","")) else None
        result.append({
            **serialize_doc(m),
            "gspas_number": gspas.get("gspas_number") if gspas else "-",
            "station_code": st.get("station_code") if st else "-",
        })
    return result

@app.delete("/erp/tree/unassign-gspas")
async def erp_unassign_gspas(gspas_id: str, station_id: str, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    from database import get_database
    db = get_database()
    result = await db.gspas_station_map.delete_one({"gspas_id": gspas_id, "station_id": station_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Assignment not found")
    return {"message": "gspas unassigned from station"}

# ==================== END PROCESS TREE (FEATURE 4) ====================

# ====================================================================================
# FEATURE 5 - ENHANCED WES: timestamps + gspas enrichment helper
# ====================================================================================

class TimestampUpdate(BaseModel):
    start_time: Optional[float] = None
    end_time:   Optional[float] = None
    elem_no:    Optional[str]   = None

@app.put("/videos/{video_id}/steps/{step_id}/timestamps")
async def update_step_timestamps(video_id: str, step_id: str, body: TimestampUpdate,
                                  current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    updates: dict = {}
    if body.start_time is not None: updates["start_time"] = body.start_time
    if body.end_time   is not None: updates["end_time"]   = body.end_time
    if body.elem_no:                updates["elem_no"]    = body.elem_no
    if not updates:
        raise HTTPException(status_code=400, detail="Nothing to update")
    updates["updated_at"] = datetime.utcnow()
    updates["updated_by"] = current_user.get("username")
    await db.video_steps.update_one({"_id": ObjectId(step_id), "video_id": video_id}, {"$set": updates})
    return serialize_doc(await db.video_steps.find_one({"_id": ObjectId(step_id)}))

@app.get("/erp/wes-creation-context")
async def get_wes_creation_context(station_id: str, current_user: dict = Depends(get_current_user)):
    """Return all gspas assigned to a station for the WES creation form."""
    from database import get_database
    db = get_database()
    maps = await db.gspas_station_map.find({"station_id": station_id, "status": {"$in": ["active","draft"]}}).sort("sequence", 1).to_list(50)
    result = []
    for m in maps:
        gid = m.get("gspas_id")
        gspas = await db.gspas.find_one({"_id": ObjectId(gid)}) if ObjectId.is_valid(gid) else None
        elements = await db.gspas_elements_v2.find({"gspas_id": gid}).sort("sort_no", 1).to_list(100)
        if gspas:
            result.append({
                "gspas_id": gid,
                "gspas_number": gspas.get("gspas_number"),
                "process_title": gspas.get("process_title"),
                "rev": gspas.get("rev"),
                "sequence": m.get("sequence"),
                "elements": [{"elem_no": e.get("elem_no"), "elem_text": e.get("elem_text"),
                               "sort_no": e.get("sort_no"), "eff_status": e.get("eff_status")} for e in elements]
            })
    return result

# ==================== END FEATURE 5 ====================

# ====================================================================================
# FEATURE 6 - OPERATOR DASHBOARD ENDPOINTS
# ====================================================================================

@app.get("/operator/my-station")
async def operator_my_station(current_user: dict = Depends(get_current_user)):
    """Return the station and line for the currently logged-in operator (via QPS assignment)."""
    from database import get_database
    db = get_database()
    user_id = str(current_user.get("user_id", ""))
    # Look up QPS assignment → station
    assignment = await db.operator_assignments.find_one({"operator_user_id": user_id})
    if not assignment:
        # Fallback: check user record for station_number
        sn = current_user.get("station_number")
        station = await db.stations.find_one({"station_code": sn}) if sn else None
    else:
        station_id = assignment.get("station_id")
        station = await db.stations.find_one({"_id": ObjectId(station_id)}) if station_id else None
    if not station:
        return {"station": None, "assignment": None}
    line = await db.lines.find_one({"line_code": station.get("line_code")})
    return {"station": serialize_doc(station), "line": serialize_doc(line) if line else None,
            "assignment": serialize_doc(assignment) if assignment else None}

@app.get("/operator/my-processes")
async def operator_my_processes(current_user: dict = Depends(get_current_user)):
    """Return active gspas processes for the operator's station, filtered by effectivity."""
    from database import get_database
    from datetime import date
    db = get_database()
    # Find station for this operator
    my_station = await operator_my_station(current_user)
    station = my_station.get("station")
    if not station:
        return {"processes": [], "station": None}
    station_id = station["_id"]
    # Active gspas maps for this station, filtered by the logged-in operator when an operator record exists
    op = await db.operators.find_one({"user_id": str(current_user.get("user_id", ""))})
    map_query = {"station_id": station_id, "status": "active"}
    if op:
        operator_ids = [str(op["_id"])]
        if op.get("user_id"):
            operator_ids.append(str(op["user_id"]))
        map_query["$or"] = [
            {"operator_id": {"$in": operator_ids}},
            {"operator_id": {"$in": [None, "", []]}},
            {"operator_id": {"$exists": False}}
        ]
    maps = await db.gspas_station_map.find(map_query).sort("sequence", 1).to_list(50)
    if op and not maps:
        maps = await db.gspas_station_map.find(
            {"station_id": station_id, "status": "active"}
        ).sort("sequence", 1).to_list(50)
    processes = []
    from datetime import date
    today = date.today()
    for m in maps:
        gid = m.get("gspas_id")
        gspas = await db.gspas.find_one({"_id": ObjectId(gid)}) if ObjectId.is_valid(gid) else None
        if not gspas: continue
        # Get elements - filter out expired (eff_status=red)
        elements = await db.gspas_elements_v2.find(
            {"gspas_id": gid, "eff_status": {"$ne": "red"}}
        ).sort("sort_no", 1).to_list(100)
        # Get WES video if exists
        wes = await db.videos.find_one({"station_id": station_id, "gspas_id": gid, "review_status": "approved"})
        if not wes:
            wes = await db.videos.find_one({"wes_number": gspas.get("gspas_number")})
        
        # Check completion status for this user
        progress = await db.wes_progress.find_one({"user_id": str(current_user.get("user_id", "")), "video_id": str(wes["_id"])}) if wes else None
        completed_steps = progress.get("completed_steps_ids", []) if progress else []
        total_required = len([e for e in elements if e.get("eff_status") != "red"])
        is_completed = len(completed_steps) >= total_required if total_required > 0 else False

        processes.append({
            "sequence": m.get("sequence"),
            "gspas_id": gid,
            "gspas_number": gspas.get("gspas_number"),
            "process_title": gspas.get("process_title"),
            "rev": gspas.get("rev"),
            "family": gspas.get("family"),
            "is_local": gspas.get("is_local", False),
            "parent_id": gspas.get("parent_gspas_id"),
            "is_completed": is_completed,
            "dependencies": gspas.get("dependencies", []),  # Prerequisites (other gspas numbers)
            "elements": [{"elem_no": e.get("elem_no"), "elem_id": str(e["_id"]), "elem_text": e.get("elem_text"),
                          "sort_no": e.get("sort_no"), "eff_status": e.get("eff_status"),
                          "ai_time": e.get("ai_time"),
                          "is_done": str(e["_id"]) in completed_steps,
                          "dependencies": e.get("dependencies", [])} for e in elements],
            "wes_id": str(wes["_id"]) if wes else None,
            "wes_status": wes.get("review_status") if wes else None,
        })
    return {"processes": processes, "station": station}

# Fallback Catch-all for Frontend UI

# ==================== END OPERATOR DASHBOARD (FEATURE 6) ====================



# ====================================================================================
# FEATURE 7 - APPROVAL WORKFLOWS
# ====================================================================================

# Models handles ApprovalQueueSubmit and ApprovalDecision

@app.get("/erp/approval-queue")
async def get_approval_queue(entity_type: Optional[str] = None, status: str = "pending",
                              current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    q: dict = {"status": status}
    if entity_type: q["entity_type"] = entity_type
    items = await db.approval_queue.find(q).sort("submitted_at", -1).to_list(200)
    result = []
    for it in items:
        d = serialize_doc(it)
        # Enrich with human-readable labels
        if it.get("entity_type") == "gspas_routing":
            m = await db.gspas_station_map.find_one({"_id": ObjectId(it["entity_id"])}) if ObjectId.is_valid(it.get("entity_id","")) else None
            if m:
                gspas = await db.gspas.find_one({"_id": ObjectId(m.get("gspas_id",""))}) if ObjectId.is_valid(m.get("gspas_id","")) else None
                st    = await db.stations.find_one({"_id": ObjectId(m.get("station_id",""))}) if ObjectId.is_valid(m.get("station_id","")) else None
                d["label"] = f"{gspas.get('gspas_number','?') if gspas else '?'} ? {st.get('station_code','?') if st else '?'}"
        elif it.get("entity_type") in ("wes_version", "gspas_version"):
            obj = await db.videos.find_one({"_id": ObjectId(it["entity_id"])}) if it["entity_type"] == "wes_version" else await db.gspas.find_one({"_id": ObjectId(it["entity_id"])})
            if obj:
                d["label"] = it.get("label") or (f"WES {obj.get('wes_number')} V{obj.get('version')}" if it["entity_type"] == "wes_version" else f"gspas {obj.get('gspas_number')} V{obj.get('version')}")
                d["gspas_number"] = obj.get("gspas_number")
                d["version"] = obj.get("version")
            result.append(d)
        else:
            d["label"] = it.get("change_summary", {}).get("label", it["entity_id"])
            result.append(d)
    return result

@app.post("/erp/approval-queue", status_code=201)
async def submit_to_approval_queue(data: ApprovalQueueSubmit, current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    # Prevent duplicate pending submissions for same entity
    existing = await db.approval_queue.find_one({"entity_id": data.entity_id, "status": "pending"})
    if existing:
        return serialize_doc(existing)  # idempotent
    doc = {
        **data.dict(),
        "submitted_by": current_user.get("username"),
        "submitted_at": datetime.utcnow(),
        "status": "pending",
    }
    res = await db.approval_queue.insert_one(doc)
    return serialize_doc(await db.approval_queue.find_one({"_id": res.inserted_id}))

@app.post("/erp/approval-queue/{item_id}/approve")
async def approve_queue_item(item_id: str, body: ApprovalDecision, current_user: dict = Depends(get_current_user)):
    if current_user.get("role") not in ["admin", "approver"]:
        raise HTTPException(status_code=403, detail="Approver required")
    from database import get_database
    db = get_database()
    item = await db.approval_queue.find_one({"_id": ObjectId(item_id)})
    if not item: raise HTTPException(status_code=404, detail="Queue item not found")
    now = datetime.utcnow()
    await db.approval_queue.update_one({"_id": ObjectId(item_id)}, {"$set": {
        "status": "approved", "approver_id": str(current_user.get("_id","")),
        "decided_at": now, "comments": body.comments, "effective_date": body.effective_date
    }})
    # Side effects per entity_type
    et = item.get("entity_type")
    eid = item.get("entity_id")
    try:
        if et == "gspas_routing" and ObjectId.is_valid(eid):
            await db.gspas_station_map.update_one({"_id": ObjectId(eid)}, {"$set": {
                "status": "active", "approved_by": current_user.get("username"), "approved_at": now
            }})
        elif et == "wes_version" and ObjectId.is_valid(eid):
            # Activate this WES version, archive previous live version
            wv = await db.wes_versions.find_one({"_id": ObjectId(eid)})
            if wv:
                await db.videos.update_many(
                    {"_id": ObjectId(wv["video_id"]), "review_status": "approved"},
                    {"$set": {"review_status": "archived_version"}}
                )
                await db.videos.update_one({"_id": ObjectId(wv["video_id"])}, {"$set": {
                    "review_status": "approved", "approved_by": current_user.get("username"), "approved_at": now,
                    "version": wv.get("version", 2)
                }})
        elif et == "gspas_version" and ObjectId.is_valid(eid):
            # Activate new gspas version, archive old
            await _activate_gspas_version(db, eid, current_user.get("username"), now)
    except Exception as e:
        print(f"[APPROVAL ERROR] Failed to process side effects for {et}/{eid}: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Approval succeeded but side effects failed: {str(e)}")
    return serialize_doc(await db.approval_queue.find_one({"_id": ObjectId(item_id)}))

@app.post("/erp/approval-queue/{item_id}/reject")
async def reject_queue_item(item_id: str, body: ApprovalDecision, current_user: dict = Depends(get_current_user)):
    if current_user.get("role") not in ["admin", "approver"]:
        raise HTTPException(status_code=403, detail="Approver required")
    from database import get_database
    db = get_database()
    item = await db.approval_queue.find_one({"_id": ObjectId(item_id)})
    if not item: raise HTTPException(status_code=404, detail="Queue item not found")
    await db.approval_queue.update_one({"_id": ObjectId(item_id)}, {"$set": {
        "status": "rejected", "approver_id": str(current_user.get("_id","")),
        "decided_at": datetime.utcnow(), "comments": body.comments
    }})
    # If routing - revert to draft
    if item.get("entity_type") == "gspas_routing" and ObjectId.is_valid(item.get("entity_id","")):
        await db.gspas_station_map.update_one(
            {"_id": ObjectId(item["entity_id"])}, {"$set": {"status": "draft"}}
        )
    return serialize_doc(await db.approval_queue.find_one({"_id": ObjectId(item_id)}))

@app.get("/erp/approval-queue/stats")
async def approval_queue_stats(current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    pending_routing = await db.approval_queue.count_documents({"entity_type": "gspas_routing", "status": "pending"})
    pending_wes     = await db.approval_queue.count_documents({"entity_type": "wes_version",   "status": "pending"})
    pending_gspas   = await db.approval_queue.count_documents({"entity_type": "gspas_version", "status": "pending"})
    return {"pending_routing": pending_routing, "pending_wes": pending_wes,
            "pending_gspas": pending_gspas, "total_pending": pending_routing + pending_wes + pending_gspas}

# ==================== END APPROVAL WORKFLOWS (FEATURE 7) ====================

# ====================================================================================
# FEATURE 8 - VERSION CONTROL
# ====================================================================================

async def _activate_gspas_version(db, gspas_id: str, approved_by: str, now: datetime):
    """Archive the currently active version; activate the given draft version."""
    try:
        new_doc = await db.gspas.find_one({"_id": ObjectId(gspas_id)})
        if not new_doc: return
        gspas_number = new_doc.get("gspas_number")

        # Find old active version BEFORE archiving (needed for diff)
        old_active = await db.gspas.find_one({"gspas_number": gspas_number, "status": "active"})
        old_active_id = str(old_active["_id"]) if old_active else None
        old_version = old_active.get("version", 1) if old_active else 0

        # Archive old active
        await db.gspas.update_many(
            {"gspas_number": gspas_number, "status": "active"},
            {"$set": {"status": "archived", "archived_at": now}}
        )
        # Activate new
        await db.gspas.update_one(
            {"_id": ObjectId(gspas_id)},
            {"$set": {"status": "active", "approved_by": approved_by, "approved_at": now}}
        )
        # -- MIGRATE ASSIGNMENTS --
        # All station mapping that pointed to ANY old version of this gspas should now point to the NEW one
        # Note: station_id/gspas_id can be string or ObjectId in old records
        old_ids = await db.gspas.find({"gspas_number": gspas_number, "status": "archived"}).to_list(100)
        old_id_list = [str(o["_id"]) for o in old_ids] + [o["_id"] for o in old_ids]
        
        await db.gspas_station_map.update_many(
            {"gspas_id": {"$in": old_id_list}},
            {"$set": {"gspas_id": str(gspas_id)}} # Use string consistently for new assignments
        )

        # Auto-link: match existing video_steps to new elements by elem_no
        elements = await db.gspas_elements_v2.find({"gspas_id": gspas_id}).to_list(200)
        elem_map = {e.get("elem_no"): str(e["_id"]) for e in elements}
        steps = await db.video_steps.find({"gspas_id": gspas_id}).to_list(500)
        for step in steps:
            en = step.get("elem_no")
            if en and en in elem_map:
                await db.video_steps.update_one(
                    {"_id": step["_id"]},
                    {"$set": {"element_v2_id": elem_map[en], "link_status": "linked"}}
                )
            elif en:
                await db.video_steps.update_one(
                    {"_id": step["_id"]},
                    {"$set": {"link_status": "orphan_no_element"}}
                )

        # -- PROACTIVE CHANGE MANAGEMENT: Create notifications for affected users --
        try:
            await _create_gspas_change_notifications(
                db, gspas_id, gspas_number,
                old_active_id, old_version,
                new_doc.get("version", 2), approved_by, now
            )
        except Exception as e:
            print(f"[CHANGE-MGMT] Warning: Failed to create change notifications: {e}")
            import traceback; traceback.print_exc()
    except Exception as e:
        print(f"[ACTIVATE-GSPAS] Error activating GSPAS version {gspas_id}: {e}")
        import traceback
        traceback.print_exc()
        raise


# ====================================================================================
# FEATURE 9 - PROACTIVE CHANGE MANAGEMENT & NOTIFICATIONS
# ====================================================================================

async def _create_gspas_change_notifications(db, new_gspas_id: str, gspas_number: str,
                                              old_gspas_id: str, old_version: int,
                                              new_version: int, approved_by: str, now: datetime):
    """When a GSPAS version is approved, diff old vs new and notify affected users."""
    # 1. Build element diff
    old_elements = []
    if old_gspas_id:
        old_elements = await db.gspas_elements_v2.find({"gspas_id": old_gspas_id}).to_list(500)
    new_elements = await db.gspas_elements_v2.find({"gspas_id": new_gspas_id}).to_list(500)

    old_map = {str(e.get("elem_no", "")): str(e.get("elem_text") or e.get("element_text") or "")
               for e in old_elements if e.get("elem_no")}
    new_map = {str(e.get("elem_no", "")): str(e.get("elem_text") or e.get("element_text") or "")
               for e in new_elements if e.get("elem_no")}

    old_nos = set(old_map.keys())
    new_nos = set(new_map.keys())

    added = [{"elem_no": n, "elem_text": new_map[n]} for n in sorted(new_nos - old_nos)]
    removed = [{"elem_no": n, "elem_text": old_map[n]} for n in sorted(old_nos - new_nos)]
    modified = [{"elem_no": n, "old_text": old_map[n], "new_text": new_map[n]}
                for n in sorted(old_nos & new_nos) if old_map[n] != new_map[n]]

    change_summary = {"added": added, "removed": removed, "modified": modified,
                      "added_count": len(added), "removed_count": len(removed),
                      "modified_count": len(modified)}

    if not added and not removed and not modified:
        return  # No changes to notify about

    # 2. Find affected stations and operators
    maps = await db.gspas_station_map.find({
        "gspas_id": new_gspas_id, "status": {"$ne": "archived"}
    }).to_list(200)

    affected_stations = []
    affected_operators = []
    seen_stations = set()
    seen_operators = set()

    for m in maps:
        sid = m.get("station_id", "")
        if sid and sid not in seen_stations:
            seen_stations.add(sid)
            st = await db.stations.find_one({"_id": ObjectId(sid)}) if ObjectId.is_valid(sid) else None
            affected_stations.append({
                "station_id": sid,
                "station_code": st.get("station_code", "-") if st else "-"
            })

        op_id = m.get("operator_id")
        if op_id and op_id not in seen_operators:
            seen_operators.add(op_id)
            op_user = await db.users.find_one({"_id": ObjectId(op_id)}) if ObjectId.is_valid(op_id) else None
            if not op_user:
                op_rec = await db.operators.find_one({"_id": ObjectId(op_id)}) if ObjectId.is_valid(op_id) else None
                if op_rec:
                    op_user = await db.users.find_one({"_id": ObjectId(op_rec.get("user_id", ""))}) if op_rec.get("user_id") else None
            affected_operators.append({
                "user_id": op_id,
                "name": (op_user.get("full_name") or op_user.get("username", "Unknown")) if op_user else "Unknown",
                "qps_id": op_user.get("qps_id", "") if op_user else ""
            })

    # Also find operators at affected stations via operator_assignments
    for sid in seen_stations:
        station_ops = await db.operator_assignments.find({"station_id": sid}).to_list(50)
        for so in station_ops:
            uid = so.get("operator_user_id", "")
            if uid and uid not in seen_operators:
                seen_operators.add(uid)
                u = await db.users.find_one({"_id": ObjectId(uid)}) if ObjectId.is_valid(uid) else None
                affected_operators.append({
                    "user_id": uid,
                    "name": (u.get("full_name") or u.get("username", "Unknown")) if u else "Unknown",
                    "qps_id": u.get("qps_id", "") if u else ""
                })

    # 3. Create Change Tracker record
    videos_required = [e.get("elem_no") for e in added]  # New elements need videos
    tracker_doc = {
        "gspas_id": new_gspas_id,
        "gspas_number": gspas_number,
        "old_version": old_version,
        "new_version": new_version,
        "change_summary": change_summary,
        "affected_stations": affected_stations,
        "affected_operators": affected_operators,
        "approved_by": approved_by,
        "videos_required": videos_required,
        "videos_uploaded": [],
        "creator_acknowledged": False,
        "creator_acknowledged_at": None,
        "operator_acks": [
            {"user_id": op["user_id"], "name": op["name"], "qps_id": op.get("qps_id", ""),
             "acknowledged": False, "acknowledged_at": None}
            for op in affected_operators
        ],
        "status": "pending",
        "created_at": now,
        "completed_at": None
    }
    tracker_res = await db.gspas_change_tracker.insert_one(tracker_doc)
    tracker_id = str(tracker_res.inserted_id)

    # 4. Create notifications for CREATORS (users with role=creator)
    creators = await db.users.find({"role": "creator"}).to_list(50)
    for creator in creators:
        await db.notifications.insert_one({
            "user_id": str(creator["_id"]),
            "role": "creator",
            "type": "gspas_change",
            "title": f"GSPAS {gspas_number} updated to V{new_version}",
            "message": f"{len(added)} steps added, {len(removed)} removed, {len(modified)} modified. Upload WES videos for new steps.",
            "gspas_id": new_gspas_id,
            "gspas_number": gspas_number,
            "change_tracker_id": tracker_id,
            "change_summary": change_summary,
            "actions_required": ["upload_videos"] if added else ["review"],
            "is_read": False,
            "is_acknowledged": False,
            "acknowledged_at": None,
            "created_at": now
        })

    # 5. Create notifications for each OPERATOR at affected stations
    for op in affected_operators:
        stations_for_op = [s["station_code"] for s in affected_stations]
        await db.notifications.insert_one({
            "user_id": op["user_id"],
            "role": "operator",
            "type": "gspas_change",
            "title": f"Process Update: {gspas_number} V{new_version}",
            "message": f"Your process has been updated. {len(added)} new steps, {len(removed)} removed. Please review and acknowledge.",
            "gspas_id": new_gspas_id,
            "gspas_number": gspas_number,
            "change_tracker_id": tracker_id,
            "change_summary": change_summary,
            "affected_stations": stations_for_op,
            "actions_required": ["acknowledge"],
            "is_read": False,
            "is_acknowledged": False,
            "acknowledged_at": None,
            "created_at": now
        })

    # 6. Notify ADMIN about the new change tracker
    admins = await db.users.find({"role": "admin"}).to_list(10)
    for admin_user in admins:
        await db.notifications.insert_one({
            "user_id": str(admin_user["_id"]),
            "role": "admin",
            "type": "change_tracker_created",
            "title": f"Change Tracker: {gspas_number} V{old_version}→V{new_version}",
            "message": f"GSPAS approved. {len(affected_operators)} operators and {len(creators)} creators notified. Track progress in Change Tracker.",
            "gspas_id": new_gspas_id,
            "gspas_number": gspas_number,
            "change_tracker_id": tracker_id,
            "change_summary": change_summary,
            "is_read": False,
            "is_acknowledged": False,
            "created_at": now
        })

    print(f"[CHANGE-MGMT] Created tracker {tracker_id} for {gspas_number} V{old_version}→V{new_version}: "
          f"+{len(added)} -{len(removed)} ~{len(modified)} | "
          f"Notified {len(creators)} creators, {len(affected_operators)} operators, {len(admins)} admins")


# -- Notification API Endpoints --

@app.get("/notifications")
async def get_notifications(current_user: dict = Depends(get_current_user)):
    """Get all notifications for the current user."""
    from database import get_database
    db = get_database()
    user_id = str(current_user.get("user_id") or current_user.get("_id") or "")
    if not user_id:
        return []
    notifs = await db.notifications.find(
        {"user_id": user_id}
    ).sort("created_at", -1).to_list(100)
    return [serialize_doc(n) for n in notifs]


@app.get("/notifications/count")
async def get_notification_count(current_user: dict = Depends(get_current_user)):
    """Get unread notification count for badge display."""
    from database import get_database
    db = get_database()
    user_id = str(current_user.get("user_id") or current_user.get("_id") or "")
    if not user_id:
        return {"unread": 0, "total": 0}
    unread = await db.notifications.count_documents({"user_id": user_id, "is_read": False})
    total = await db.notifications.count_documents({"user_id": user_id})
    return {"unread": unread, "total": total}


@app.put("/notifications/{notif_id}/read")
async def mark_notification_read(notif_id: str, current_user: dict = Depends(get_current_user)):
    """Mark a notification as read."""
    from database import get_database
    db = get_database()
    if not ObjectId.is_valid(notif_id):
        raise HTTPException(status_code=400, detail="Invalid notification ID")
    user_id = str(current_user.get("user_id") or current_user.get("_id") or "")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    await db.notifications.update_one(
        {"_id": ObjectId(notif_id), "user_id": user_id},
        {"$set": {"is_read": True, "read_at": datetime.utcnow()}}
    )
    return {"ok": True}


@app.put("/notifications/read-all")
async def mark_all_notifications_read(current_user: dict = Depends(get_current_user)):
    """Mark all notifications as read for the current user."""
    from database import get_database
    db = get_database()
    user_id = str(current_user.get("user_id") or current_user.get("_id") or "")
    if not user_id:
        return {"ok": True, "marked": 0}
    result = await db.notifications.update_many(
        {"user_id": user_id, "is_read": False},
        {"$set": {"is_read": True, "read_at": datetime.utcnow()}}
    )
    return {"ok": True, "marked": result.modified_count}


@app.put("/notifications/{notif_id}/acknowledge")
async def acknowledge_notification(notif_id: str, current_user: dict = Depends(get_current_user)):
    """Acknowledge a change notification (operator/creator confirms they've reviewed)."""
    from database import get_database
    db = get_database()
    now = datetime.utcnow()
    user_id = str(current_user.get("user_id") or current_user.get("_id") or "")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")

    notif = await db.notifications.find_one({"_id": ObjectId(notif_id), "user_id": user_id})
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found")

    # Mark notification as acknowledged
    await db.notifications.update_one(
        {"_id": ObjectId(notif_id)},
        {"$set": {"is_acknowledged": True, "acknowledged_at": now, "is_read": True}}
    )

    # Update the change tracker
    tracker_id = notif.get("change_tracker_id")
    if tracker_id and ObjectId.is_valid(tracker_id):
        role = notif.get("role", "")
        if role == "creator":
            await db.gspas_change_tracker.update_one(
                {"_id": ObjectId(tracker_id)},
                {"$set": {"creator_acknowledged": True, "creator_acknowledged_at": now}}
            )
        elif role == "operator":
            # Update specific operator's ack in the tracker
            await db.gspas_change_tracker.update_one(
                {"_id": ObjectId(tracker_id), "operator_acks.user_id": user_id},
                {"$set": {"operator_acks.$.acknowledged": True, "operator_acks.$.acknowledged_at": now}}
            )

        # Check if ALL acknowledgments are done → mark tracker as completed
        tracker = await db.gspas_change_tracker.find_one({"_id": ObjectId(tracker_id)})
        if tracker:
            all_ops_acked = all(a.get("acknowledged") for a in tracker.get("operator_acks", []))
            creator_acked = tracker.get("creator_acknowledged", False)
            vids_done = set(tracker.get("videos_uploaded", [])) >= set(tracker.get("videos_required", []))
            new_status = "completed" if (all_ops_acked and creator_acked and vids_done) else "in_progress"
            await db.gspas_change_tracker.update_one(
                {"_id": ObjectId(tracker_id)},
                {"$set": {"status": new_status,
                          **({"completed_at": now} if new_status == "completed" else {})}}
            )

    return {"ok": True, "message": "Change acknowledged"}


@app.get("/notifications/{notif_id}/detail")
async def get_notification_detail(notif_id: str, current_user: dict = Depends(get_current_user)):
    """Get full detail of a notification including the change tracker data."""
    from database import get_database
    db = get_database()
    user_id = str(current_user.get("user_id") or current_user.get("_id") or "")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    notif = await db.notifications.find_one({"_id": ObjectId(notif_id), "user_id": user_id})
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found")

    result = serialize_doc(notif)

    # Include change tracker details
    tracker_id = notif.get("change_tracker_id")
    if tracker_id and ObjectId.is_valid(tracker_id):
        tracker = await db.gspas_change_tracker.find_one({"_id": ObjectId(tracker_id)})
        if tracker:
            result["tracker"] = serialize_doc(tracker)

    # Mark as read automatically when detail is viewed
    await db.notifications.update_one(
        {"_id": ObjectId(notif_id)},
        {"$set": {"is_read": True}}
    )

    return result


# -- Change Tracker Admin Endpoints --

@app.get("/admin/change-tracker")
async def admin_get_change_trackers(status: Optional[str] = None,
                                     current_user: dict = Depends(get_current_user)):
    """Admin view of all change trackers."""
    from database import get_database
    db = get_database()
    q = {}
    if status:
        q["status"] = status
    trackers = await db.gspas_change_tracker.find(q).sort("created_at", -1).to_list(200)
    result = []
    for t in trackers:
        td = serialize_doc(t)
        # Compute completion percentage
        ops = t.get("operator_acks", [])
        ops_done = sum(1 for o in ops if o.get("acknowledged"))
        ops_total = len(ops)
        vids_req = len(t.get("videos_required", []))
        vids_done = len(t.get("videos_uploaded", []))
        creator_done = 1 if t.get("creator_acknowledged") else 0

        total_tasks = ops_total + vids_req + 1  # +1 for creator ack
        done_tasks = ops_done + vids_done + creator_done
        td["completion_pct"] = round((done_tasks / max(total_tasks, 1)) * 100)
        td["ops_acked"] = ops_done
        td["ops_total"] = ops_total
        td["vids_done"] = vids_done
        td["vids_required"] = vids_req
        td["creator_done"] = bool(t.get("creator_acknowledged"))
        result.append(td)
    return result


@app.get("/admin/change-tracker/{tracker_id}")
async def admin_get_change_tracker_detail(tracker_id: str,
                                           current_user: dict = Depends(get_current_user)):
    """Detailed view of a single change tracker."""
    from database import get_database
    db = get_database()
    tracker = await db.gspas_change_tracker.find_one({"_id": ObjectId(tracker_id)})
    if not tracker:
        raise HTTPException(status_code=404, detail="Change tracker not found")
    return serialize_doc(tracker)

@app.get("/erp/gspas/{gspas_id}/versions")
async def get_gspas_versions(gspas_id: str, current_user: dict = Depends(get_current_user)):
    """List all versions (active + archived) of a gspas by its gspas_number."""
    from database import get_database
    db = get_database()
    gspas = await db.gspas.find_one({"_id": ObjectId(gspas_id)})
    if not gspas: raise HTTPException(status_code=404, detail="gspas not found")
    versions = await db.gspas.find(
        {"gspas_number": gspas.get("gspas_number")}
    ).sort("version", -1).to_list(50)
    result = []
    for v in versions:
        vd = serialize_doc(v)
        vd["element_count"] = await db.gspas_elements_v2.count_documents({"gspas_id": str(v["_id"])})
        result.append(vd)
    return result

@app.get("/erp/gspas/{gspas_id}/submit-version")
async def submit_gspas_version_for_approval(gspas_id: str, notes: Optional[str] = None,
                                             current_user: dict = Depends(get_current_user)):
    """Submit a draft gspas version to the approval queue."""
    require_admin_or_creator(current_user)
    from database import get_database
    db = get_database()
    gspas = await db.gspas.find_one({"_id": ObjectId(gspas_id)})
    if not gspas: raise HTTPException(status_code=404, detail="gspas not found")
    if gspas.get("status") != "draft":
        raise HTTPException(status_code=400, detail="Only draft versions can be submitted for approval")
    # Update gspas status
    await db.gspas.update_one({"_id": ObjectId(gspas_id)}, {"$set": {"status": "pending_approval"}})
    # Add to approval queue
    from database import get_database as _gdb
    db2 = _gdb()
    doc = {
        "entity_type": "gspas_version", "entity_id": gspas_id,
        "change_summary": {"label": f"{gspas['gspas_number']} v{gspas.get('version',1)}", "version": gspas.get("version", 1)},
        "submitted_by": current_user.get("username"), "submitted_at": datetime.utcnow(),
        "status": "pending", "notes": notes
    }
    existing = await db2.approval_queue.find_one({"entity_id": gspas_id, "status": "pending"})
    if not existing:
        await db2.approval_queue.insert_one(doc)
    return {"message": f"gspas {gspas['gspas_number']} v{gspas.get('version',1)} submitted for approval"}

@app.get("/videos/{video_id}/versions")
async def get_video_versions(video_id: str, current_user: dict = Depends(get_current_user)):
    """List all archived + current versions of a WES video."""
    from database import get_database
    db = get_database()
    video = await db.videos.find_one({"_id": ObjectId(video_id)})
    if not video: raise HTTPException(status_code=404, detail="Video not found")
    versions = await db.wes_versions.find({"video_id": video_id}).sort("version", -1).to_list(20)
    result = [serialize_doc(v) for v in versions]
    # Also include current live version
    current = serialize_doc(video)
    current["is_current"] = True
    result.insert(0, current)
    return result

@app.post("/videos/{video_id}/archive-version")
async def archive_video_version(video_id: str, current_user: dict = Depends(get_current_user)):
    """Snapshot current video into wes_versions before re-upload."""
    from database import get_database
    db = get_database()
    video = await db.videos.find_one({"_id": ObjectId(video_id)})
    if not video: raise HTTPException(status_code=404, detail="Video not found")
    snapshot = {k: v for k, v in video.items() if k != "_id"}
    snapshot["video_id"] = video_id
    snapshot["archived_at"] = datetime.utcnow()
    snapshot["version"] = video.get("version", 1)
    await db.wes_versions.insert_one(snapshot)
    # Increment version on live record
    new_v = video.get("version", 1) + 1
    await db.videos.update_one({"_id": ObjectId(video_id)}, {"$set": {"version": new_v, "review_status": "draft"}})
    return {"message": f"v{snapshot['version']} archived. Live is now v{new_v} (draft)", "new_version": new_v}

@app.get("/erp/orphans")
async def detect_orphans(gspas_id: Optional[str] = None, current_user: dict = Depends(get_current_user)):
    """
    Detect orphans:
    - Elements with no matching video_step (no video)
    - video_steps with elem_no that doesn't match any element (video but no element)
    """
    from database import get_database
    db = get_database()
    orphans = {"elements_without_video": [], "steps_without_element": []}
    # Query active gspas only
    gspas_q = {"status": "active"}
    if gspas_id: gspas_q["_id"] = ObjectId(gspas_id)
    gspas_list = await db.gspas.find(gspas_q).to_list(200)
    for gspas in gspas_list:
        gid = str(gspas["_id"])
        gno = gspas.get("gspas_number", "")
        elements = await db.gspas_elements_v2.find({"gspas_id": gid}).to_list(200)
        elem_nos = {e.get("elem_no") for e in elements}
        # Check each element has at least one video_step
        for e in elements:
            en = e.get("elem_no")
            step = await db.video_steps.find_one({"gspas_id": gid, "elem_no": en})
            if not step:
                orphans["elements_without_video"].append({
                    "gspas_number": gno, "gspas_id": gid,
                    "elem_no": en, "elem_text": e.get("elem_text",""),
                    "eff_status": e.get("eff_status","")
                })
        # Check each video_step has a matching element
        steps = await db.video_steps.find({"gspas_id": gid}).to_list(500)
        for s in steps:
            if s.get("elem_no") and s["elem_no"] not in elem_nos:
                orphans["steps_without_element"].append({
                    "gspas_number": gno, "gspas_id": gid,
                    "elem_no": s.get("elem_no"), "step_title": s.get("title",""),
                    "video_id": s.get("video_id","")
                })
    orphans["total"] = len(orphans["elements_without_video"]) + len(orphans["steps_without_element"])
    return orphans

# ==================== END VERSION CONTROL (FEATURE 8) ====================

@app.post("/videos/{video_id}/submit-approval")
async def submit_video_for_approval(video_id: str, current_user: dict = Depends(get_current_user)):
    """Sprint 1 Quick Win 4: Creator initiates WES approval workflow."""
    if current_user["role"] not in ["creator", "admin"]:
        raise HTTPException(status_code=403, detail="Only creators can submit WES versions for approval")
    from database import get_database
    db = get_database()
    vid = ObjectId(video_id) if ObjectId.is_valid(video_id) else video_id
    video = await db.videos.find_one({"_id": vid})
    if not video:
        raise HTTPException(status_code=404, detail="Video not found")
        
    status = video.get("review_status", "draft")
    if status == "pending_approval":
        return {"message": "Already pending approval"}
        
    await db.videos.update_one({"_id": vid}, {"$set": {"review_status": "pending_approval"}})
    
    # Create an approval_queue entry for approver to see
    doc = {
        "entity_type": "wes_version",
        "entity_id": str(vid),
        "wes_number": video.get("wes_number", "Unnumbered"),
        "submitted_by": current_user["username"],
        "submitted_at": datetime.utcnow().isoformat(),
        "status": "pending"
    }
    await db.approval_queue.insert_one(doc)
    return {"message": f"WES {video.get('wes_number')} submitted for approval successfully."}

@app.get("/erp/lines/{line_id}/models")
async def get_models_by_line(line_id: str, current_user: dict = Depends(get_current_user)):
    """Sprint 1 Quick Win 5: Fetch models that belong to a specific line."""
    from database import get_database
    db = get_database()
    # Handle id format (can be ObjectId or line_code string like 'L1')
    query = {}
    if ObjectId.is_valid(line_id):
        query = {"line_ids": line_id} # Assuming it's stored as IDs?
    else:
        query = {"line_ids": line_id} # Or straight code
        
    # Better: If we have the line object, we match by line code
    line = await db.lines.find_one({"_id": ObjectId(line_id)}) if ObjectId.is_valid(line_id) else await db.lines.find_one({"line_code": line_id})
    if line:
        code = line.get("line_code")
        lid = str(line["_id"])
        query = {"$or": [{"line_ids": lid}, {"line_ids": code}]}
    else:
        query = {"line_ids": line_id}
        
    models = await db.models.find(query).to_list(100)
    return [serialize_doc(m) for m in models]

@app.get("/erp/gspas/elements/{elem_no}/fmea")
async def get_fmea_for_element(elem_no: str, current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    # Elem_no can belong to multiple processes, so ideally it needs gspas_id or process_no, but per API spec:
    fmea = await db.gspas_fmea.find({"elem_no": elem_no}).to_list(100)
    return [serialize_doc(doc) for doc in fmea]

@app.get("/erp/gspas/elements/{elem_no}/control-plan")
async def get_cp_for_element(elem_no: str, current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    cp = await db.gspas_control_plan.find({"elem_no": elem_no}).to_list(100)
    return [serialize_doc(doc) for doc in cp]


@app.get("/erp/gspas/{gspas_id}/versions/{version}/diff")
async def get_gspas_version_diff(gspas_id: str, version: int, current_user: dict = Depends(get_current_user)):
    '''Mock diff endpoint between given version and version-1'''
    from database import get_database
    db = get_database()
    return {"added": 2, "removed": 0, "modified": 1, "details": "Diff generation API placeholder"}

async def _get_gspas_element_state(gspas_id: str):
    """Shared helper to get the fully stringified current state of elements of a gspas."""
    from database import get_database
    db = get_database()
    col_e = db["gspas_elements_v2"]
    col_maps = db["gspas_station_map"]
    col_stations = db["stations"]
    
    # Handle gspas ID lookup (both string and ObjectId)
    g_query = {"gspas_id": str(gspas_id)}
    if ObjectId.is_valid(str(gspas_id)):
        g_query = {"$or": [{"gspas_id": str(gspas_id)}, {"gspas_id": ObjectId(gspas_id)}]}
        
    elements_raw = await col_e.find(g_query).sort("sort_no", 1).to_list(1000)
    # Get active maps
    maps_raw = await col_maps.find({**g_query, "status": {"$ne": "archived"}}).to_list(100)
    
    # Pre-fetch stations
    stn_ids_raw = [str(m.get("station_id")) for m in maps_raw if m.get("station_id")]
    stations_raw = await col_stations.find({"_id": {"$in": [ObjectId(s) for s in stn_ids_raw if ObjectId.is_valid(s)]}}).to_list(100)
    stn_map = {str(s["_id"]): s for s in stations_raw}
    
    result = []
    for e in elements_raw:
        eid = str(e["_id"])
        placement = None
        for m in maps_raw:
            order = m.get("element_order")
            if order and isinstance(order, dict) and eid in order:
                sid = str(m.get("station_id", ""))
                st = stn_map.get(sid)
                placement = {
                    "station_id": sid,
                    "station_code": str(st.get("station_code", "Unknown")) if st else "Unknown",
                    "operator_id": str(m.get("operator_id")) if m.get("operator_id") else None,
                    "sequence": int(order.get(eid) or 1)
                }
                break
        result.append({
            "element_id": eid,
            "elem_no": str(e.get("elem_no") or "-"),
            "elem_text": str(e.get("elem_text") or ""),
            "sort_no": int(e.get("sort_no") or 0),
            "current_placement": placement
        })
    return result

@app.get("/erp/gspas/{gspas_id}/element-assignments")
async def get_granular_gspas_assignments(gspas_id: str, current_user: dict = Depends(get_current_user)):
    try:
        data = await _get_gspas_element_state(gspas_id)
        return data
    except Exception as e:
        logger.error(f"Error in element-assignments: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/erp/gspas/{gspas_id}/assignment-preview")
async def erp_assignment_preview(gspas_id: str, payload: BulkAssignmentPayload, current_user: dict = Depends(get_current_user)):
    try:
        from database import get_database
        db = get_database()
        
        # Get elements state
        current = await _get_gspas_element_state(gspas_id)
        curr_map = {str(c["element_id"]): c for c in current}
        
        # Get target stations
        target_stn_ids = []
        for a in payload.assignments:
            if a.station_id: target_stn_ids.append(str(a.station_id))
            
        stations_raw = await db["stations"].find({"_id": {"$in": [ObjectId(s) for s in list(set(target_stn_ids)) if ObjectId.is_valid(s)]}}).to_list(100)
        stn_map = {str(s["_id"]): s for s in stations_raw}
        
        diff = []
        for a in payload.assignments:
            eid = str(a.element_id)
            old_elem = curr_map.get(eid, {})
            new_st = stn_map.get(str(a.station_id))
            
            # Determine old station ID (cast to str)
            old_sid = None
            if old_elem.get("current_placement"): 
                old_sid = str(old_elem["current_placement"].get("station_id", ""))

            # Only report if changed
            if old_sid != str(a.station_id):
                diff.append({
                    "element_id": eid,
                    "elem_no": str(old_elem.get("elem_no") or "??"),
                    "elem_text": str(old_elem.get("elem_text") or ""),
                    "old_station": str(old_elem.get("current_placement", {}).get("station_code", "Unassigned")) if old_elem.get("current_placement") else "Unassigned",
                    "new_station": str(new_st.get("station_code", "Unknown")) if new_st else "Unknown",
                    "old_operator": str(old_elem.get("current_placement", {}).get("operator_id", "")) if old_elem.get("current_placement") else "Default",
                    "new_operator": str(a.operator_id) if a.operator_id else "Default"
                })
        return diff
    except Exception as ex:
        import traceback
        err_msg = f"Error in erp-assignment-preview: {str(ex)}\n{traceback.format_exc()}"
        logger.error(err_msg)
        raise HTTPException(status_code=500, detail=err_msg)

@app.post("/erp/gspas/{gspas_id}/bulk-assign-elements")
async def bulk_assign_elements(gspas_id: str, payload: BulkAssignmentPayload, current_user: dict = Depends(get_current_user)):
    """Apply bulk reassignment of elements across potentially multiple stations."""
    from database import get_database
    db = get_database()
    now = datetime.utcnow()
    username = current_user.get("username")
    
    # 1. Group payloads by station_id + operator_id (each unique pair needs a gspas_station_map)
    stn_op_groups = {}
    for a in payload.assignments:
        key = (a.station_id, a.operator_id)
        if key not in stn_op_groups: stn_op_groups[key] = []
        stn_op_groups[key].append(a)
    
    # 2. For each element, find its current map and $unset it
    elem_ids = [a.element_id for a in payload.assignments]
    # Find ALL maps for this gspas that are not archived
    all_maps = await db.gspas_station_map.find({"gspas_id": gspas_id, "status": {"$ne": "archived"}}).to_list(500)
    
    for m in all_maps:
        updates = {}
        for eid in elem_ids:
            if "element_order" in m and eid in m["element_order"]:
                updates[f"element_order.{eid}"] = ""
        if updates:
            await db.gspas_station_map.update_one({"_id": m["_id"]}, {"$unset": updates})
            
    # 3. Apply NEW assignments
    for (sid, opid), assignments in stn_op_groups.items():
        # Find or create map for this station + operator
        mapping = await db.gspas_station_map.find_one({
            "gspas_id": gspas_id, "station_id": sid, "operator_id": opid, "status": {"$ne": "archived"}
        })
        
        element_order_updates = { f"element_order.{a.element_id}": a.sequence for a in assignments }
        
        if mapping:
            await db.gspas_station_map.update_one(
                {"_id": mapping["_id"]},
                {"$set": {**element_order_updates, "updated_at": now, "updated_by": username}}
            )
        else:
            # Create new map
            station = await db.stations.find_one({"_id": ObjectId(sid)})
            await db.gspas_station_map.insert_one({
                "gspas_id": gspas_id, "station_id": sid, "operator_id": opid,
                "line_code": station.get("line_code") if station else "",
                "status": "draft", "version": 1, "sequence": 1,
                "created_at": now, "created_by": username,
                "element_order": { a.element_id: a.sequence for a in assignments }
            })
            
    # 4. Optional: Cleanup maps that are now empty? (Decided to keep them as draft shells)
    return {"status": "ok", "message": f"Successfully reassigned {len(payload.assignments)} elements", "count": len(payload.assignments)}

@app.get("/erp/approval-queue/counts")
async def get_approval_queue_counts(current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    pending = await db.approval_queue.count_documents({"status": "pending"})
    approved = await db.approval_queue.count_documents({"status": "approved"})
    rejected = await db.approval_queue.count_documents({"status": "rejected"})
    return {"pending": pending, "approved": approved, "rejected": rejected}



@app.get("/erp/gspas/{gspas_id}/assignments")
async def get_gspas_assignments(gspas_id: str, current_user: dict = Depends(get_current_user)):
    from database import get_database
    from bson import ObjectId
    db = get_database()
    # Robust search: handle both string and ObjectId for gspas_id
    maps = await db.gspas_station_map.find({
        "$and": [
            {"gspas_id": {"$in": [gspas_id, ObjectId(gspas_id) if ObjectId.is_valid(gspas_id) else gspas_id]}},
            {"status": {"$ne": "archived"}}
        ]
    }).to_list(100)
    res = []
    for m in maps:
        st = await db.stations.find_one({"_id": ObjectId(m["station_id"])}) if m.get("station_id") else None
        op = await db.operators.find_one({"_id": ObjectId(m["operator_id"])}) if m.get("operator_id") else None
        st_code = st.get("station_code") or st.get("station_number") or "Unknown Station" if st else "Unknown Station"
        res.append({
            "map_id": str(m["_id"]),
            "station_code": st_code,
            "station_name": st.get("name") if st else "",
            "operator_qps": op.get("qps_id") if op else "Any (Default)",
            "operator_name": op.get("name") if op else "Any",
            "sequence": m.get("sequence", 1)
        })
    return res

@app.delete("/erp/tree/assign-gspas/{map_id}")
async def delete_gspas_assignment(map_id: str, current_user: dict = Depends(get_current_user)):
    require_admin_or_creator(current_user)
    from database import get_database
    from bson.errors import InvalidId
    db = get_database()
    try:
        query = {"_id": ObjectId(map_id)}
    except InvalidId:
        raise HTTPException(400, "Invalid Map ID")
    await db.gspas_station_map.delete_one(query)
    return {"status": "ok"}

@app.get("/erp/gspas/{new_id}/compare")
async def erp_compare_gspas(new_id: str, current_user: dict = Depends(get_current_user)):
    from database import get_database, get_gspas_elements_v2_collection
    db = get_database()
    col_e = get_gspas_elements_v2_collection()
    
    v_new = await db.gspas.find_one({"_id": ObjectId(new_id)})
    if not v_new: raise HTTPException(404, "New gspas version not found")
    
    gn = v_new.get("gspas_number")
    v_old = await db.gspas.find_one({"gspas_number": gn, "status": "active"})
    if not v_old:
        # Fallback to previous version if none active
        v_old = await db.gspas.find_one({"gspas_number": gn, "version": v_new.get("version", 1) - 1})
        
    elems_new = await col_e.find({"gspas_id": new_id}).sort("sort_no", 1).to_list(200)
    elems_old = []
    if v_old:
        elems_old = await col_e.find({"gspas_id": str(v_old["_id"])}).sort("sort_no", 1).to_list(200)
        
    return {
        "v_new": { "meta": serialize_doc(v_new), "elements": [serialize_doc(e) for e in elems_new] },
        "v_old": { "meta": serialize_doc(v_old) if v_old else None, "elements": [serialize_doc(e) for e in elems_old] }
    }

# -- Favicon handler (prevent 404 in browser) --
@app.get("/favicon.ico")
async def favicon():
    favicon_path = os.path.join(static_dir, "favicon.ico")
    if os.path.exists(favicon_path):
        return FileResponse(favicon_path)
    # Return the JLR logo as favicon fallback
    logo_path = os.path.join(static_dir, "jlrrr.png")
    if os.path.exists(logo_path):
        return FileResponse(logo_path, media_type="image/png")
    from fastapi.responses import Response
    return Response(status_code=204)

# IMPORTANT: catch-all static mount MUST be the LAST route/mount in the file
app.mount("/", StaticFiles(directory=static_dir, html=True), name="root_static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("gemini:app", host="0.0.0.0", port=8005, reload=True)

