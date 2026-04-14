"""
Enhanced database.py with ERP collections
"""
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId
from datetime import datetime

import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# MongoDB Configuration
MONGO_URL = os.getenv("MONGODB_URL", "mongodb://localhost:27017")
DB_NAME = os.getenv("DB_NAME", "WES")

client = None
db = None

def get_database():
    global client, db
    if client is None:
        client = AsyncIOMotorClient(MONGO_URL)
        db = client[DB_NAME]
    return db

# =============== EXISTING COLLECTIONS ===============
def get_users_collection():
    return get_database().users

def get_videos_collection():
    return get_database().videos

def get_video_steps_collection():
    return get_database().video_steps

def get_edit_logs_collection():
    return get_database().edit_logs

def get_comments_collection():
    return get_database().comments

def get_user_progress_collection():
    return get_database().user_progress

def get_sessions_collection():
    return get_database().sessions

# =============== NEW ERP COLLECTIONS ===============
def get_lines_collection():
    return get_database().lines

def get_models_collection():
    return get_database().models

def get_stations_collection():
    return get_database().stations

def get_gspas_collection():
    return get_database().gspas

def get_elements_collection():
    return get_database().elements

def get_station_element_map_collection():
    return get_database().station_element_map

def get_operators_collection():
    return get_database().operators

def get_operator_assignments_collection():
    return get_database().operator_assignments

def get_pfmea_details_collection():
    return get_database().pfmea_details

def get_control_plan_details_collection():
    return get_database().control_plan_details

def get_execution_logs_collection():
    return get_database().execution_logs

def get_station_groups_collection():
    return get_database().station_groups

# ── Feature 3 GSPAS sub-collections ──────────────────────────────
def get_gspas_tools_collection():
    return get_database().gspas_tools

def get_gspas_parts_collection():
    return get_database().gspas_parts

def get_gspas_fmea_collection():
    return get_database().gspas_fmea

def get_gspas_cp_collection():
    return get_database().gspas_control_plan

def get_gspas_elements_v2_collection():
    return get_database().gspas_elements_v2

# ── Feature 7 & 8 collections ────────────────────────────────────
def get_approval_queue_collection():
    return get_database().approval_queue

def get_wes_versions_collection():
    return get_database().wes_versions

def get_ai_suggestions_collection():
    return get_database().ai_suggestions


# =============== HELPER FUNCTIONS ===============
def serialize_doc(doc):
    if doc is None:
        return None
    from datetime import date, time
    if isinstance(doc, (ObjectId, datetime, date, time)):
        return str(doc) if isinstance(doc, ObjectId) else doc.isoformat()
    if isinstance(doc, list):
        return [serialize_doc(d) for d in doc]
    if isinstance(doc, dict):
        new_doc = {}
        for key, value in doc.items():
            new_doc[key] = serialize_doc(value)
        return new_doc
    return doc

# =============== DATABASE INITIALIZATION ===============
async def init_db():
    try:
        import bcrypt
        db = get_database()

        # Create default users if not exist
        users = db.users
        
        # 1. CME (Chief Manufacturing Engineer)
        for uname in ["CME", "cme"]:
            if not await users.find_one({"username": uname}):
                p = "cme123" if uname == "CME" else "12345"
                hashed_p = bcrypt.hashpw(p.encode('utf-8'), bcrypt.gensalt())
                await users.insert_one({
                    "username": uname,
                    "password_hash": hashed_p.decode('utf-8'),
                    "role": "CME",
                    "full_name": f"CME Account ({uname})",
                    "created_at": datetime.utcnow()
                })
                print(f"✅ {uname} account created")

        # 2. Production / QA
        for uname in ["PROD", "prod"]:
            if not await users.find_one({"username": uname}):
                p = "prod123" if uname == "PROD" else "12345"
                hashed_p = bcrypt.hashpw(p.encode('utf-8'), bcrypt.gensalt())
                await users.insert_one({
                    "username": uname,
                    "password_hash": hashed_p.decode('utf-8'),
                    "role": "Production",
                    "full_name": f"Production Account ({uname})",
                    "created_at": datetime.utcnow()
                })
                print(f"✅ {uname} account created")

        # 3. Auditor
        for uname in ["auditor", "audit"]:
            if not await users.find_one({"username": uname}):
                p = "auditor123" if uname == "auditor" else "12345"
                hashed_p = bcrypt.hashpw(p.encode('utf-8'), bcrypt.gensalt())
                await users.insert_one({
                    "username": uname,
                    "password_hash": hashed_p.decode('utf-8'),
                    "role": "Auditor",
                    "full_name": f"Auditor Account ({uname})",
                    "created_at": datetime.utcnow()
                })
                print(f"✅ {uname} account created")

        # 4. User
        for uname in ["user", "shopuser"]:
            if not await users.find_one({"username": uname}):
                p = "12345"
                hashed_p = bcrypt.hashpw(p.encode('utf-8'), bcrypt.gensalt())
                await users.insert_one({
                    "username": uname,
                    "password_hash": hashed_p.decode('utf-8'),
                    "role": "User",
                    "full_name": f"User Account ({uname})",
                    "created_at": datetime.utcnow()
                })
                print(f"✅ {uname} account created")

        # ── Migrate: drop obsolete unique indexes that conflict with new schema ──
        for _idx in ("station_number_1",):
            try:
                await db.stations.drop_index(_idx)
                print(f"  ✓ Dropped old index: {_idx}")
            except Exception:
                pass

        # Create indexes for existing collections
        await users.create_index("username", unique=True)
        await db.video_steps.create_index("video_id")
        await db.comments.create_index([("entity_type", 1), ("entity_id", 1)])
        await db.user_progress.create_index([("user_id", 1), ("video_id", 1)])
        await db.videos.create_index("wes_number", unique=True, sparse=True)
        # Master data indexes
        await db.lines.create_index("line_code", unique=True)
        await db.models.create_index("model_code", unique=True)
        await db.stations.create_index("station_code", unique=True, sparse=True)
        # Feature 4: process tree & routing
        await db.gspas_station_map.create_index([("gspas_id", 1), ("station_id", 1)], unique=True)
        await db.gspas_station_map.create_index("station_id")
        await db.routing_versions.create_index([("gspas_id", 1), ("station_id", 1), ("version", -1)])
        # ERP indexes
        try: await db.gspas.drop_index("gspas_number_1")
        except: pass
        await db.gspas.create_index([("gspas_number", 1), ("version", 1)], unique=True)
        await db.elements.create_index("wes_number", unique=True, sparse=True)
        await db.elements.create_index([("gspas_id", 1), ("element_number", 1)])
        await db.station_element_map.create_index([("station_id", 1), ("element_id", 1)])
        await db.operators.create_index("qps_id", unique=True)
        await db.operators.create_index("user_id")
        await db.pfmea_details.create_index([("element_id", 1), ("wes_number", 1)])
        await db.control_plan_details.create_index([("element_id", 1), ("wes_number", 1)])
        await db.execution_logs.create_index("execution_id", unique=True)
        await db.execution_logs.create_index([("station_id", 1), ("operator_id", 1), ("timestamp", -1)])
        # Feature 2: station groups
        await db.station_groups.create_index("group_code", unique=True)
        # Feature 3: GSPAS sub-collections
        await db.gspas_elements_v2.create_index([("gspas_id", 1), ("sort_no", 1)])
        await db.gspas_tools.create_index("gspas_id")
        await db.gspas_parts.create_index("gspas_id")
        await db.gspas_fmea.create_index("gspas_id")
        await db.gspas_control_plan.create_index("gspas_id")
        # Feature 7: approval queue
        await db.approval_queue.create_index([("entity_type", 1), ("status", 1)])
        await db.approval_queue.create_index("entity_id")
        # Feature 8: WES versions
        await db.wes_versions.create_index([("video_id", 1), ("version", -1)])

        # Seed master data
        await seed_master_data(db)

        print("✅ Database initialized successfully with ERP schema")
    except Exception as e:
        print(f"⚠️  Database initialization skipped or failed: {e}")

async def seed_sample_data(db):
    """Legacy stub — delegate to new master data seeder"""
    await seed_master_data(db)


async def seed_master_data(db):
    """Seed Lines, Models, and 50 Stations per the Feature-1 spec."""

    # ── Lines ────────────────────────────────────────────────────────
    existing_line = await db.lines.find_one({})
    if not existing_line:
        lines = [
            {"line_code": "L1", "name": "Line 1", "plant": "Pimpri", "status": "active", "created_at": datetime.utcnow()},
            {"line_code": "L2", "name": "Line 2", "plant": "Pimpri", "status": "active", "created_at": datetime.utcnow()},
        ]
        for ln in lines:
            await db.lines.insert_one(ln)
        print("  ✓ Seeded 2 production lines")
    else:
        print("ℹ️  Lines already seeded")

    # ── Models ───────────────────────────────────────────────────────
    existing_model = await db.models.find_one({})
    if not existing_model:
        jlr_models = [
            {"model_code": "DEF90",  "name": "Defender 90",          "family": "Defender",      "line_codes": ["L1", "L2"], "status": "active"},
            {"model_code": "DEF110", "name": "Defender 110",         "family": "Defender",      "line_codes": ["L1", "L2"], "status": "active"},
            {"model_code": "DEF130", "name": "Defender 130",         "family": "Defender",      "line_codes": ["L1", "L2"], "status": "active"},
            {"model_code": "DIS5",   "name": "Discovery 5",          "family": "Discovery",     "line_codes": ["L1", "L2"], "status": "active"},
            {"model_code": "DISS",   "name": "Discovery Sport",      "family": "Discovery",     "line_codes": ["L1", "L2"], "status": "active"},
            {"model_code": "RRS",    "name": "Range Rover Standard", "family": "Range Rover",   "line_codes": ["L1", "L2"], "status": "active"},
            {"model_code": "RRSP",   "name": "Range Rover Sport",    "family": "Range Rover",   "line_codes": ["L1", "L2"], "status": "active"},
            {"model_code": "RRV",    "name": "Range Rover Velar",    "family": "Range Rover",   "line_codes": ["L1", "L2"], "status": "active"},
            {"model_code": "RREV",   "name": "Range Rover Evoque",   "family": "Range Rover",   "line_codes": ["L1", "L2"], "status": "active"},
        ]
        for m in jlr_models:
            m["created_at"] = datetime.utcnow()
            await db.models.insert_one(m)
        print("  ✓ Seeded 9 JLR vehicle models")
    else:
        print("ℹ️  Models already seeded")

    # ── Stations ─────────────────────────────────────────────────────
    existing_station = await db.stations.find_one({"station_code": {"$exists": True}})
    if not existing_station:
        station_names = [
            "Body Shell Reception",    "Frame & Chassis Prep",    "Engine Bay Preparation",
            "Front Suspension Assembly","Rear Suspension Assembly", "Engine Mounting",
            "Transmission Fitting",    "Brake System Installation","Fuel System Assembly",
            "Exhaust System Fitting",  "Electrical Harness Routing","Dashboard Assembly",
            "Interior Trim — Front",   "Interior Trim — Rear",    "Door Assembly",
            "Door Fitting & Alignment","Glass Installation",       "Seat Installation",
            "HVAC System Fitting",     "Final Electrical Check",   "Wheel & Tyre Fitment",
            "Fluid Filling Station",   "Quality Inspection Gate",  "Final Audit & Sign-off",
            "Vehicle Roll-off",
        ]
        for line_code in ["L1", "L2"]:
            line_rec = await db.lines.find_one({"line_code": line_code})
            line_id = str(line_rec["_id"]) if line_rec else None
            for i, sname in enumerate(station_names, 1):
                code = f"{line_code}-ST-{i:03d}"
                await db.stations.insert_one({
                    "station_code":   code,
                    "station_number": f"{i:03d}",
                    "name":           f"{line_code} {sname}",
                    "line_code":      line_code,
                    "line_id":        line_id,
                    "status":         "active",
                    "created_at":     datetime.utcnow(),
                })
        print("  ✓ Seeded 50 stations (25 × L1, 25 × L2)")
    else:
        print("ℹ️  New-schema stations already seeded")

    print("✅ Master data seeding complete")