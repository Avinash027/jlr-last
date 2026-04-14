import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId
from datetime import datetime
import os

# Connect to DB
MONGO_URL = "mongodb://localhost:27017"
DB_NAME = "WES"

client = AsyncIOMotorClient(MONGO_URL)
db = client[DB_NAME]

async def seed_aggressive_fbb00080():
    print("🧹 Starting Aggressive Cleanup for FBB00080...")
    
    # 1. Broad deletion for FBB00080 entries
    # Find all gspas with this number to get their IDs
    ids_to_purge = []
    async for gs in db.gspas.find({"gspas_number": "FBB00080"}):
        ids_to_purge.append(str(gs["_id"]))
    
    # Also find any with the name "FIT REAR CENTRE..." just in case
    async for gs in db.gspas.find({"process_title": {"$regex": "REAR CENTRE BUMPER SUPPORT", "$options": "i"}}):
        ids_to_purge.append(str(gs["_id"]))

    ids_to_purge = list(set(ids_to_purge)) # Unique list

    if ids_to_purge:
        print(f"🗑 Removing {len(ids_to_purge)} old records related to FBB00080...")
        await db.gspas.delete_many({"_id": {"$in": [ObjectId(i) for i in ids_to_purge]}})
        await db.gspas_elements_v2.delete_many({"gspas_id": {"$in": ids_to_purge}})
        await db.gspas_fmea.delete_many({"gspas_id": {"$in": ids_to_purge}})
        await db.gspas_control_plan.delete_many({"gspas_id": {"$in": ids_to_purge}})
    
    print("✅ Cleanup complete. Seeding fresh data...")

    # 2. Fresh GSPAS
    gspas_id = str(ObjectId())
    await db.gspas.insert_one({
        "_id": ObjectId(gspas_id),
        "gspas_number": "FBB00080",
        "version": "1.0",
        "rev": "A",
        "process_title": "FIT REAR CENTRE BUMPER SUPPORT BRACKET TO BIW",
        "family": "DEFENDER",
        "status": "active",
        "created_at": datetime.utcnow()
    })

    # 3. Fresh Elements
    elements_data = [
        {"no": "0010", "text": "OBTAIN AND INSPECT REAR SUPPORT BRACKET", "func": "Handling", "cs": "Safety"},
        {"no": "0020", "text": "LOAD BRACKET TO JIG PINS", "func": "Location", "cs": "Quality"},
        {"no": "0030", "text": "ENGAGE CLAMPS AND CLIP 4X FASTENERS", "func": "Assembly", "cs": "Quality"},
        {"no": "0040", "text": "FINAL TACTILE & GAP INSPECTION", "func": "Verification", "cs": "Quality"}
    ]
    for el in elements_data:
        await db.gspas_elements_v2.insert_one({
            "gspas_id": gspas_id,
            "elem_no": el["no"],
            "element_text": el["text"],
            "process_function": el["func"],
            "elem_c_s": el["cs"],
            "sort_no": int(el["no"])
        })

    # 4. Fresh FMEA
    fmea_data = [
        {
            "gspas_id": gspas_id, "elem_no": "0010", "failure_mode": "Dented Mounting Flange",
            "effects": "Bracket will not sit flush; water ingress", "severity": 8, "class": "S",
            "cause": "Bin impact during forklift transit", "prevention": "Protective foam packaging", "detection": "Visual Check", "rpn": 72
        },
        {
            "gspas_id": gspas_id, "elem_no": "0010", "failure_mode": "Dented Mounting Flange",
            "effects": "Bracket will not sit flush; water ingress", "severity": 8, "class": "S",
            "cause": "Operator dropping part from rack", "prevention": "Handling grip training", "detection": "Tactile check", "rpn": 128
        },
        {
            "gspas_id": gspas_id, "elem_no": "0030", "failure_mode": "Clip fail to engage",
            "effects": "Bumper rattle / Loose part", "severity": 9, "class": "Safety",
            "cause": "Insertion angle too high", "prevention": "Ergonomic guide rail", "detection": "Smart tool feedback", "rpn": 45
        }
    ]
    # Map fields for consistent frontend retrieval
    for f in fmea_data:
        await db.gspas_fmea.insert_one({
            "gspas_id": gspas_id,
            "elem_no": f["elem_no"],
            "failure_mode": f["failure_mode"],
            "effects": f["effects"],
            "severity": f["severity"],
            "class": f["class"],
            "cause": f["cause"],
            "prevention_controls": f["prevention"],
            "detection_controls": f["detection"],
            "rpn": f["rpn"]
        })

    # 5. Fresh CP
    cp_data = [
        {
            "gspas_id": gspas_id, "elem_no": "0010",
            "product_characteristic": "Flange Integrity", "process_characteristic": "Bin Level",
            "rating": "4", "stage": "Loading", "spec": "Zero deformation", "check": "Gauge J-101", "reaction_plan": "Reject batch"
        },
        {
            "gspas_id": gspas_id, "elem_no": "0030",
            "product_characteristic": "Installation Torque (Hand)", "process_characteristic": "Manual Force",
            "rating": "3", "stage": "Assembly", "spec": "90N Thrust", "check": "Snap Sound", "reaction_plan": "Re-install clip"
        }
    ]
    for cp in cp_data:
        await db.gspas_control_plan.insert_one({
            "gspas_id": gspas_id,
            "elem_no": cp["elem_no"],
            "product_characteristic": cp["product_characteristic"],
            "process_characteristic": cp["process_characteristic"],
            "rating": cp["rating"],
            "stage": cp["stage"],
            "specification_tolerance": cp["spec"],
            "control_method": cp["check"],
            "reaction_plan": cp["reaction_plan"]
        })

    print(f"✅ GSPAS FBB00080 re-seeded from scratch (ID: {gspas_id})")

if __name__ == "__main__":
    asyncio.run(seed_aggressive_fbb00080())
