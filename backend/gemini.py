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

# --- GOOGLE GEMINI SDK ---
import google.generativeai as genai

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
    VideoResponse, EditLogResponse
)

# Load environment variables
load_dotenv()

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Configure Gemini API
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)
else:
    logger.error("CRITICAL: GEMINI_API_KEY is not set in the .env file!")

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

    for target_lang in target_langs:
        if target_lang == source_lang:
            continue
        try:
            translator = GoogleTranslator(source=source_lang, target=target_lang)
            translated_full = []
            for chunk in text_chunks:
                if chunk.strip():
                    translated_full.append(translator.translate(chunk))
            translations[target_lang] = "\n".join(translated_full)
        except Exception as e:
            logger.error(f"Translation error for {target_lang}: {str(e)}")
            translations[target_lang] = text  # Fallback to original on failure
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
    video_path: str
    vtt_path: str
    steps: List[Step]
    transcript: str
    video_id: str
    detected_language: str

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
    """Convert M.SS or MM.SS format to total seconds. E.g. 1.45 → 105.0"""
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
    logger.info("🚀 Application started successfully with Gemini")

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
    qps_id: str = Form(...),
    wes_number: Optional[str] = Form(None),
    wes_description: Optional[str] = Form(None),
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
    operator = await operators_col.find_one({"qps_id": qps_id, "station_id": station_id})
    if not operator:
        await operators_col.insert_one({"qps_id": qps_id, "station_id": station_id, "station_number": station.get("station_number", ""), "name": f"Operator {qps_id}", "status": "Active", "created_at": datetime.utcnow()})

    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = os.path.join(temp_dir, "video.mp4")
            vtt_path = os.path.join(temp_dir, "subtitles.vtt")
            
            # BUG 6b FIX: Stream upload in chunks to avoid RAM spikes with large files
            with open(video_path, "wb") as f:
                while chunk := await file.read(1024 * 1024):  # 1MB chunks
                    f.write(chunk)
            
            # --- GEMINI PROCESSING ---
            logger.info("Uploading video to Gemini API...")
            video_file = genai.upload_file(path=video_path)

            while video_file.state.name == 'PROCESSING':
                await asyncio.sleep(2)  # C2 FIX: was time.sleep() — blocked entire event loop
                video_file = genai.get_file(video_file.name)

            if video_file.state.name == 'FAILED':
                raise HTTPException(status_code=500, detail="Gemini failed to process the video.")

            # The Highly Engineered Prompt (Tone + Multilingual JSON Schema)
            prompt = """
            You are an expert automotive Quality Assurance engineer creating a Standard Operating Procedure (SOP).
            Watch this factory inspection video carefully. 
            
            TASK 1: Provide a full, continuous English narrative transcript of the entire process being performed.
            TASK 2: Break the continuous video down into distinct, logical steps based on the physical actions performed. Trigger a new step whenever a new component is grabbed or a distinct new action is performed.

            CRITICAL TONE DIRECTIVE FOR STEPS:
            Write the "how" and "why" as direct, step-by-step instructions addressed to the operator, as if a senior engineer is training them.
            DO NOT use third-person descriptions (e.g., "The worker picks up the bracket"). 
            INSTEAD, use the imperative mood (e.g., "Go to the bin and pick up the support bracket," or "Check the part number on the label"). Use automotive terminology appropriately (bolt, stud, bracket, torque).

            CRITICAL MULTILINGUAL DIRECTIVE:
            You must provide the 'what', 'how', and 'why' fields translated into English ('en'), Marathi ('mr'), Hindi ('hi'), Slovak ('sk'), Tamil ('ta'), and Telugu ('te').
            
            Return the output STRICTLY as a JSON object matching this schema:
            {
              "full_transcript_english": "The continuous narrative text of the whole video in English...",
              "steps": [
                {
                  "step_number": 1,
                  "start_time": 0.0,
                  "end_time": 5.5,
                  "what": {"en": "English title", "mr": "Marathi title", "hi": "Hindi title", "sk": "Slovak title", "ta": "Tamil title", "te": "Telugu title"},
                  "how": {"en": "English steps", "mr": "Marathi steps", "hi": "Hindi steps", "sk": "Slovak steps", "ta": "Tamil steps", "te": "Telugu steps"},
                  "why": {"en": "English reason", "mr": "Marathi reason", "hi": "Hindi reason", "sk": "Slovak reason", "ta": "Tamil reason", "te": "Telugu reason"}
                }
              ]
            }

            CRITICAL TIMESTAMP FORMAT:
            start_time and end_time MUST be in TOTAL SECONDS as a decimal number.
            Example: 1 minute 45 seconds = 105.0 (NOT 1.45).
            Example: 2 minutes 10 seconds = 130.0 (NOT 2.10).
            Example: 30 seconds = 30.0.
            Do NOT use MM:SS or M.SS format. Always use total elapsed seconds from the start of the video.
            """

            logger.info("Requesting structured step analysis from Gemini 2.5 Flash...")
            model = genai.GenerativeModel('gemini-2.5-flash')
            
            response = model.generate_content(
                [video_file, prompt],
                generation_config=genai.GenerationConfig(response_mime_type="application/json")
            )

            video_file.delete()

            try:
                # BUG 1 FIX: Strip Markdown code fences Gemini may wrap around JSON
                raw_text = response.text.strip()
                if raw_text.startswith("```json"):
                    raw_text = raw_text[7:]
                if raw_text.startswith("```"):
                    raw_text = raw_text[3:]
                if raw_text.endswith("```"):
                    raw_text = raw_text[:-3]
                gemini_data = json.loads(raw_text.strip())
                transcript = gemini_data.get("full_transcript_english", "No transcript provided.")
                steps_data = gemini_data.get("steps", [])
                logger.info(f"Gemini successfully extracted {len(steps_data)} steps.")
            except json.JSONDecodeError:
                raise HTTPException(status_code=500, detail="Gemini returned malformed JSON data.")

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

            # ── Upsert Element record ──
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

            # ── Upsert Video record ──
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

                # Safe to overwrite — no comments or audit decisions exist yet
                await videos.update_one({"_id": existing_video["_id"]}, {"$set": video_doc})
                await get_video_steps_collection().delete_many({"video_id": existing_video["_id"]})
            else:
                video_id = str((await videos.insert_one(video_doc)).inserted_id)

            video_steps = get_video_steps_collection()
            step_responses = []
            
            for step in steps_data:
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
                    continue
                
                segment_filename = f"{base_name}_step_{step_number}.mp4"
                segment_path = os.path.join(uploads_dir, segment_filename)

                try:
                    trim_video_segment(perm_video_path, segment_path, start_time, end_time)
                    thumbnail_filename = f"{base_name}_step_{step_number}_thumb.jpg"
                    thumbnail_path = os.path.join(uploads_dir, thumbnail_filename)
                    generate_thumbnail(perm_video_path, thumbnail_path, start_time + (end_time - start_time) / 2)
                except Exception as segment_err:
                    logger.error(f"Failed to generate segment for step {step_number}: {segment_err}")
                    continue

                step_doc = {
                    "video_id": ObjectId(video_id), "step_number": step_number,
                    "start_time": start_time, "end_time": end_time,
                    "what": what_dict, "how": how_dict, "why": why_dict,
                    "title": what_dict.get("en", f"Step {step_number}"),
                    "segment_video_path": f"/uploads/{segment_filename}", "thumbnail_path": f"/uploads/{thumbnail_filename}"
                }
                await video_steps.insert_one(step_doc)
                
                step_responses.append(Step(
                    number=step_number, start_time=start_time, end_time=end_time, 
                    text=how_dict.get("en", ""), title=what_dict.get("en", ""), 
                    segment_video_path=f"/uploads/{segment_filename}", thumbnail_path=f"/uploads/{thumbnail_filename}"
                ))
            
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
        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = os.path.join(temp_dir, "segment.mp4")
            with open(video_path, "wb") as f: f.write(await file.read())
            
            logger.info("Uploading custom step to Gemini API...")
            video_file = genai.upload_file(path=video_path)

            while video_file.state.name == 'PROCESSING':
                await asyncio.sleep(2)  # C2 FIX: second occurrence
                video_file = genai.get_file(video_file.name)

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
            model = genai.GenerativeModel('gemini-2.5-flash')
            response = model.generate_content([video_file, prompt], generation_config=genai.GenerationConfig(response_mime_type="application/json"))
            video_file.delete()

            # BUG 1 FIX: Strip Markdown code fences Gemini may wrap around JSON
            raw_cs_text = response.text.strip()
            if raw_cs_text.startswith("```json"): raw_cs_text = raw_cs_text[7:]
            if raw_cs_text.startswith("```"): raw_cs_text = raw_cs_text[3:]
            if raw_cs_text.endswith("```"): raw_cs_text = raw_cs_text[:-3]
            gemini_data = json.loads(raw_cs_text.strip())
            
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
    }

@app.get("/videos/{video_id}")
async def get_video_details(video_id: str, current_user: dict = Depends(get_current_user)):
    video = await get_videos_collection().find_one({"_id": ObjectId(video_id) if ObjectId.is_valid(video_id) else video_id})
    if not video: raise HTTPException(status_code=404, detail="Video not found")
    steps = await get_video_steps_collection().find({"video_id": ObjectId(video_id) if ObjectId.is_valid(video_id) else video_id}).sort("step_number", 1).to_list(1000)
    return {"id": str(video["_id"]), "wes_number": video.get("wes_number", ""), "filename": video["filename"], "video_path": video["video_path"], "vtt_path": video["vtt_path"], "transcript": video["transcript"], "uploaded_at": video["uploaded_at"].isoformat(), "detected_language": video.get("detected_language", "en"), "steps": [serialize_doc(step) for step in steps]}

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
    return VideoByWESResponse(id=str(video["_id"]), wes_number=video.get("wes_number", ""), filename=video["filename"], video_path=video["video_path"], vtt_path=video["vtt_path"], transcript=video["transcript"], detected_language=video.get("detected_language", "en"), uploaded_at=video["uploaded_at"].isoformat(), steps=[serialize_doc(step) for step in steps])

@app.get("/videos/{video_id}/export")
async def export_video_data(video_id: str, current_user: dict = Depends(get_current_user)):
    video = await get_videos_collection().find_one({"_id": ObjectId(video_id) if ObjectId.is_valid(video_id) else video_id})
    if not video: raise HTTPException(status_code=404, detail="Video not found")
    steps = await get_video_steps_collection().find({"video_id": video["_id"]}).sort("step_number", 1).to_list(1000)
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


@app.get("/erp/stations")
async def get_stations(current_user: dict = Depends(get_current_user)):
    stations = await get_stations_collection().find({"status": "Active"}).sort("station_number", 1).to_list(None)
    return [{"id": str(s["_id"]), "station_number": s.get("station_number", ""), "station_name": s.get("station_name", ""), "line": s.get("line", ""), "area": s.get("area", ""), "status": s.get("status", "Active")} for s in stations]

@app.get("/erp/stations/{station_id}/operators")
async def get_station_operators(station_id: str, current_user: dict = Depends(get_current_user)):
    operators = await get_operators_collection().find({"station_id": station_id}).sort("qps_id", 1).to_list(None)
    return [{"id": str(op["_id"]), "qps_id": op.get("qps_id", ""), "name": op.get("operator_name", op.get("name", "")), "pno": op.get("pno", ""), "qualification_level": op.get("qualification_level", ""), "status": op.get("status", "Active")} for op in operators]

@app.get("/erp/operators/{operator_id}/wes")
async def get_operator_wes(operator_id: str, current_user: dict = Depends(get_current_user)):
    op = await get_operators_collection().find_one({"_id": ObjectId(operator_id) if ObjectId.is_valid(operator_id) else operator_id})
    if not op: raise HTTPException(status_code=404, detail="Operator not found")
    mappings = await get_station_element_map_collection().find({"station_id": op.get("station_id", "")}).to_list(None)
    result, seen_video_ids = [], set()
    for elem_id in [m["element_id"] for m in mappings]:
        video = await get_videos_collection().find_one({"element_id": elem_id})
        if not video: continue
        vid_id = str(video["_id"])
        if vid_id in seen_video_ids: continue
        seen_video_ids.add(vid_id)
        elem = await get_elements_collection().find_one({"_id": ObjectId(elem_id) if ObjectId.is_valid(elem_id) else elem_id}) if elem_id else None
        result.append({"id": vid_id, "wes_number": video.get("wes_number", elem.get("wes_number", "") if elem else ""), "description": video.get("description", elem.get("description", "") if elem else ""), "element_id": elem_id, "gspas_number": elem.get("gspas_id", "") if elem else "", "department": elem.get("department", "") if elem else "", "area": elem.get("area", "") if elem else "", "model": elem.get("model", "") if elem else "", "care_point": elem.get("care_point", "") if elem else "", "station_number": op.get("station_number", "")})
    direct_videos = await get_videos_collection().find({"station_id": op.get("station_id", "")}).to_list(None)
    for video in direct_videos:
        vid_id = str(video["_id"])
        if vid_id in seen_video_ids: continue
        seen_video_ids.add(vid_id)
        elem_id = video.get("element_id", "")
        elem = await get_elements_collection().find_one({"_id": ObjectId(elem_id) if ObjectId.is_valid(elem_id) else elem_id}) if elem_id else None
        result.append({"id": vid_id, "wes_number": video.get("wes_number", elem.get("wes_number", "") if elem else ""), "description": video.get("description", elem.get("description", "") if elem else ""), "element_id": elem_id, "gspas_number": elem.get("gspas_id", "") if elem else "", "department": elem.get("department", "") if elem else "", "area": elem.get("area", "") if elem else "", "model": elem.get("model", "") if elem else "", "care_point": elem.get("care_point", "") if elem else "", "station_number": op.get("station_number", "")})
    return result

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
    """Return all WES videos in the system with step counts and station info."""
    videos_col   = get_videos_collection()
    steps_col    = get_video_steps_collection()
    stations_col = get_stations_collection()
    videos = []
    async for v in videos_col.find({}).sort("uploaded_at", -1).limit(200):
        doc = serialize_doc(v)
        doc.pop("steps", None)
        doc.pop("transcript", None)
        doc.pop("transcript_translations", None)
        # Add step count
        step_count = await steps_col.count_documents({"video_id": v["_id"]})
        doc["step_count"] = step_count
        # Resolve station number
        station_id = v.get("station_id", "")
        if station_id:
            try:
                station = await stations_col.find_one({"_id": ObjectId(station_id) if ObjectId.is_valid(station_id) else station_id})
                doc["station_number"] = station.get("station_number", "") if station else ""
                doc["station_name"]   = station.get("station_name", "") if station else ""
            except Exception:
                doc["station_number"] = ""
        videos.append(doc)
    return {"videos": videos, "total": len(videos)}

@app.get("/admin/video-detail/{video_id}")
async def admin_video_detail(video_id: str, current_user: dict = Depends(require_admin)):
    """Return full WES detail for admin view — includes all steps with multilingual content."""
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
        "step_count": len(steps_out)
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
    GSPAS → QPS (operators) → WES list with training%, status, audit, comments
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

    # Fetch all elements (planned processes) for this station
    elements = await elements_col.find({"station_id": sid}).sort("wes_number", 1).to_list(None)

    # Fetch all videos for this station
    videos_list = await videos_col.find({"station_id": sid}).to_list(None)
    videos_by_wes = {v.get("wes_number", ""): v for v in videos_list}
    videos_by_elem = {v.get("element_id", ""): v for v in videos_list}

    # Derive GSPAS assignments
    # Each element has a gspas_id
    gspas_map = {}  # gspas_id_str -> gspas doc

    # Group elements by GSPAS
    gspas_to_elements = {}  # gspas_id_str -> [elements]
    for elem in elements:
        gid = str(elem.get("gspas_id", "")) or "none"
        if gid not in gspas_to_elements:
            gspas_to_elements[gid] = []
        gspas_to_elements[gid].append(elem)

    # Fetch GSPAS docs
    for gid in list(gspas_to_elements.keys()):
        if gid and gid != "none":
            try:
                g = await gspas_col.find_one({"_id": ObjectId(gid) if ObjectId.is_valid(gid) else gid})
                if g:
                    gspas_map[gid] = g
            except Exception:
                pass

    # Build GSPAS → QPS → WES tree
    gspas_tree = []

    for gid, elems in gspas_to_elements.items():
        g_doc = gspas_map.get(gid, {})
        gspas_label = g_doc.get("gspas_number", "GSPAS") if g_doc else "Unassigned"
        g_model     = g_doc.get("model", "")
        g_variant   = g_doc.get("variant", "")
        g_revision  = g_doc.get("revision", "")

        # For this GSPAS, group WES by operator (QPS)
        # Each QPS operator is responsible for WES at this station
        # Map: operator -> list of WES under this GSPAS
        # Since all operators see all WES at a station, we show each QPS with all WES

        qps_rows = []
        for op in operators:
            qps_id   = op.get("qps_id", "")
            op_name  = op.get("name", "")
            op_uid   = op.get("user_id", "")
            op_level = op.get("qualification_level", "")

            wes_rows = []
            for elem in elems:
                wes_no   = elem.get("wes_number", "")
                elem_id  = str(elem["_id"])
                desc     = elem.get("description", "")
                planned  = elem.get("planned", False) or not elem.get("has_video", False)

                # Check if video exists
                video = videos_by_wes.get(wes_no) or videos_by_elem.get(elem_id)

                if not video:
                    # No video uploaded yet
                    wes_rows.append({
                        "wes_number":     wes_no,
                        "elem_id":        elem_id,
                        "description":    desc,
                        "status":         "not_started",
                        "status_label":   "🔴 Not Started",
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
                    status_label = "✅ Approved"
                elif review == "flagged":
                    status = "flagged"
                    status_label = "🚩 Correction Needed"
                elif review == "pending" and is_corr:
                    status = "resubmitted"
                    status_label = "🔵 Awaiting Re-review"
                elif review == "pending":
                    status = "pending"
                    status_label = "🟡 Pending Review"
                else:
                    status = "pending"
                    status_label = "🟡 Pending Review"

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
                    "wes_number":    wes_no,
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

        # GSPAS summary
        all_wes_in_gspas = [w for q in qps_rows for w in q["wes_list"]]
        # De-duplicate by wes_number for GSPAS totals
        seen = set()
        unique_wes = []
        for w in all_wes_in_gspas:
            if w["wes_number"] not in seen:
                seen.add(w["wes_number"])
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
    for elem in elements:
        wn = elem.get("wes_number", "")
        if wn not in seen_wes:
            seen_wes.add(wn)
            video = videos_by_wes.get(wn)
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
#  OPERATOR MANAGEMENT — Admin APIs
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


# ── Stations + QPS list for the assign modal ──────────────────────
@app.get("/admin/stations-for-assign")
async def admin_stations_for_assign(current_user: dict = Depends(require_admin)):
    """All stations with their QPS list — used by the ASSIGN modal"""
    stations_col = get_stations_collection()
    ops_col = get_operators_collection()

    stations = await stations_col.find({}).sort("station_number", 1).to_list(length=100)
    result = []
    for st in stations:
        sid = str(st["_id"])
        # All QPS for this station (from operators collection)
        ops = await ops_col.find({"station_id": sid}).sort("qps_id", 1).to_list(length=100)
        qps_list = [{"qps_id": o["qps_id"], "operator_name": o.get("operator_name", "")} for o in ops]
        result.append({
            "id":           sid,
            "station_number": st["station_number"],
            "station_name": st.get("station_name", ""),
            "qps_list":     qps_list,
        })
    return {"stations": result}


# ── User-facing: get my assignments (for operator training mode) ───
@app.get("/user/my-assignments")
async def user_my_assignments(current_user: dict = Depends(get_current_user)):
    """Returns the operator's assigned stations/QPS for training mode filter"""
    # current_user is the SESSION doc — it only has user_id/username/role.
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
        # Workers see everything — return empty to signal no filter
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

# FALLBACK: Serve any other file from the frontend directory (for CSS, JS, images, etc.)
app.mount("/", StaticFiles(directory=static_dir), name="root_static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8005)
