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
DB_NAME = os.getenv("DB_NAME", "Manufacturing_ERP_Training")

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

# =============== HELPER FUNCTIONS ===============
def serialize_doc(doc):
    if doc is None:
        return None
    if isinstance(doc, list):
        return [serialize_doc(d) for d in doc]
    if "_id" in doc:
        doc["_id"] = str(doc["_id"])
    for key, value in doc.items():
        if isinstance(value, ObjectId):
            doc[key] = str(value)
        elif isinstance(value, datetime):
            doc[key] = value.isoformat()
    return doc

# =============== DATABASE INITIALIZATION ===============
async def init_db():
    try:
        import bcrypt
        db = get_database()

        # Create default users if not exist
        users = db.users
        existing = await users.find_one({"username": "creator"})
        if not existing:
            hashed_password = bcrypt.hashpw("creator123".encode('utf-8'), bcrypt.gensalt())
            await users.insert_one({
                "username": "creator",
                "password_hash": hashed_password.decode('utf-8'),
                "role": "creator",
                "full_name": "Default Creator",
                "created_at": datetime.utcnow()
            })
            print("✅ Default creator account created")

        # Create operator user if not exist
        operator_exists = await users.find_one({"username": "operator"})
        if not operator_exists:
            hashed_password = bcrypt.hashpw("operator123".encode('utf-8'), bcrypt.gensalt())
            await users.insert_one({
                "username": "operator",
                "password_hash": hashed_password.decode('utf-8'),
                "role": "user",
                "full_name": "Default Operator",
                "created_at": datetime.utcnow()
            })
            print("✅ Default operator account created")

        # Create ADMIN super user if not exist
        admin_exists = await users.find_one({"username": "ADMIN"})
        if not admin_exists:
            hashed_password = bcrypt.hashpw("ADMIN123".encode('utf-8'), bcrypt.gensalt())
            await users.insert_one({
                "username": "ADMIN",
                "password_hash": hashed_password.decode('utf-8'),
                "role": "admin",
                "full_name": "Super Administrator",
                "created_at": datetime.utcnow()
            })
            print("✅ ADMIN super user account created (username: ADMIN, password: ADMIN123)")

        # Create indexes for existing collections
        await users.create_index("username", unique=True)
        await db.video_steps.create_index("video_id")
        await db.comments.create_index([("entity_type", 1), ("entity_id", 1)])
        await db.user_progress.create_index([("user_id", 1), ("video_id", 1)])
        await db.videos.create_index("wes_number", unique=True, sparse=True)
        # Create indexes for new ERP collections
        await db.stations.create_index("station_number", unique=True)
        await db.gspas.create_index("gspas_number", unique=True)
        await db.elements.create_index("wes_number", unique=True, sparse=True)
        await db.elements.create_index([("gspas_id", 1), ("element_number", 1)])
        await db.station_element_map.create_index([("station_id", 1), ("element_id", 1)])
        await db.operators.create_index("qps_id", unique=True)
        await db.operators.create_index("user_id")
        await db.pfmea_details.create_index([("element_id", 1), ("wes_number", 1)])
        await db.control_plan_details.create_index([("element_id", 1), ("wes_number", 1)])
        await db.execution_logs.create_index("execution_id", unique=True)
        await db.execution_logs.create_index([("station_id", 1), ("operator_id", 1), ("timestamp", -1)])

        # Seed sample data for testing
        await seed_sample_data(db)

        print("✅ Database initialized successfully with ERP schema")
    except Exception as e:
        print(f"⚠️  Database initialization skipped or failed: {e}")

async def seed_sample_data(db):
    """Seed sample stations, GSPAS, and elements for testing"""

    # Check if already seeded
    existing_station = await db.stations.find_one({})
    if existing_station:
        print("ℹ️  Sample data already exists, skipping seed")
        return

    # Create 18 stations
    stations = []
    for i in range(1, 19):
        station = {
            "station_number": f"ST-{i:03d}",
            "station_name": f"Assembly Station {i}",
            "line": f"Line {'A' if i <= 9 else 'B'}",
            "area": "Assembly",
            "status": "Active",
            "created_at": datetime.utcnow()
        }
        result = await db.stations.insert_one(station)
        stations.append(result.inserted_id)
        print(f"  ✓ Created station: ST-{i:03d}")

    # Create sample GSPAS
    gspas_data = [
        {
            "gspas_number": "GSPAS-2026-001",
            "model": "XF",
            "variant": "Standard",
            "revision": "Rev A",
            "status": "Active",
            "effective_from": datetime.utcnow(),
            "effective_to": None,
            "created_at": datetime.utcnow()
        },
        {
            "gspas_number": "GSPAS-2026-002",
            "model": "F-PACE",
            "variant": "Premium",
            "revision": "Rev B",
            "status": "Active",
            "effective_from": datetime.utcnow(),
            "effective_to": None,
            "created_at": datetime.utcnow()
        }
    ]

    gspas_ids = []
    for gspas in gspas_data:
        result = await db.gspas.insert_one(gspas)
        gspas_ids.append(result.inserted_id)
        print(f"  ✓ Created GSPAS: {gspas['gspas_number']}")

    print("✅ Sample data seeded successfully")