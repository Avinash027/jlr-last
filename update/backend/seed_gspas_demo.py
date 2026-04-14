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

async def seed_gspas_demo():
    print("🚀 Starting GSPAS Demo Seeding...")

    # 1. Clear existing data
    await db.gspas.delete_many({})
    await db.gspas_elements_v2.delete_many({})
    await db.gspas_fmea.delete_many({})
    await db.gspas_control_plan.delete_many({})
    print("🧹 Cleared old GSPAS data.")

    # Data for multiple GSPAS docs
    scenarios = [
        {
            "no": "FBB00080",
            "title": "REAR CENTRE BUMPER SUPPORT BRACKET TO BIW",
            "fam": "DEFENDER",
            "elements": [
                {"no": "0010", "text": "OBTAIN (CENTRE BUMPER SUPPORT) BRACKET", "func": "Manual Handling", "cs": "Safety"},
                {"no": "0020", "text": "LOAD BRACKET TO JIG PINS", "func": "Part Alignment", "cs": "Quality"},
                {"no": "0030", "text": "SECURE BRACKET WITH 2X M8 CLIPS", "func": "Fastening", "cs": "Safety"}
            ]
        },
        {
            "no": "FBB00095",
            "title": "FRONT RADIATOR GRILL INSTALLATION",
            "fam": "DISCOVERY",
            "elements": [
                {"no": "0010", "text": "PICK RADIATOR GRILL ASSY", "func": "Kitting", "cs": "Quality"},
                {"no": "0020", "text": "SNAP FIT LOWER RETAINERS", "func": "Engagement", "cs": "Quality"},
                {"no": "0030", "text": "TORQUE TOP 4 BOLTS", "func": "Fixing", "cs": "Safety"}
            ]
        }
    ]

    for sc in scenarios:
        gspas_id = str(ObjectId())
        gspas_doc = {
            "_id": ObjectId(gspas_id),
            "gspas_number": sc["no"],
            "version": "1",
            "process_title": sc["title"],
            "fam": sc["fam"],
            "status": "active",
            "created_at": datetime.utcnow()
        }
        await db.gspas.insert_one(gspas_doc)

        # Elements
        element_docs = []
        for el in sc["elements"]:
            element_docs.append({
                "gspas_id": gspas_id,
                "elem_no": el["no"],
                "element_text": el["text"],
                "process_function": el["func"],
                "elem_c_s": el["cs"]
            })
        await db.gspas_elements_v2.insert_many(element_docs)

        # FMEA - Demonstrating Multiple Causes per Failure Mode
        fmea_entries = []
        
        # Scenario 1, Element 10 - FM leads to multiple causes
        fmea_entries.append({
            "gspas_id": gspas_id,
            "elem_no": sc["elements"][0]["no"],
            "failure_mode": "Bracket Mounting Holes Misaligned",
            "effects": "Cannot fit clips downstream; Production delay",
            "severity": 8,
            "class": "Critical",
            "cause": "Supplied part out of spec (Tolerance stack-up)",
            "prevention_controls": "Supplier Quality incoming audit",
            "detection_controls": "Visual jig check at loading",
            "rpn": 72
        })
        fmea_entries.append({
            "gspas_id": gspas_id,
            "elem_no": sc["elements"][0]["no"],
            "failure_mode": "Bracket Mounting Holes Misaligned",
            "effects": "Cannot fit clips downstream; Production delay",
            "severity": 8,
            "class": "Critical",
            "cause": "Debris in jig fixture pin pockets",
            "prevention_controls": "Daily fixture cleaning checklist",
            "detection_controls": "Poka-yoke jig seating sensor",
            "rpn": 48
        })

        # Scenario 1, Element 30
        fmea_entries.append({
            "gspas_id": gspas_id,
            "elem_no": sc["elements"][2]["no"],
            "failure_mode": "Clip not fully seated (Loose Bracket)",
            "effects": "Bumper rattle / detachment in field",
            "severity": 9,
            "class": "Safety",
            "cause": "Operator fails to apply sufficient pressure",
            "prevention_controls": "Standard Work Instruction training",
            "detection_controls": "Audible click confirmation / supervisor check",
            "rpn": 180
        })
        
        await db.gspas_fmea.insert_many(fmea_entries)

        # Control Plans - Demonstrating Product vs Process Mapping
        control_plans = []
        
        # Link back to Elem 10 (which has the "Supplied part" and "Debris" causes)
        control_plans.append({
            "gspas_id": gspas_id,
            "elem_no": sc["elements"][0]["no"],
            "product_characteristic": "Critical Hole Position Accuracy",
            "process_characteristic": "—",
            "rating": "4", # Product rating -> D in Causes
            "stage": "Pre-Load Inspection",
            "spec": "X +/- 0.5mm",
            "check": "Manual Fixture Gauge",
            "reaction_plan": "Tag part as reject; Notify Quality Engineer"
        })
        control_plans.append({
            "gspas_id": gspas_id,
            "elem_no": sc["elements"][0]["no"],
            "product_characteristic": "—",
            "process_characteristic": "Jig pin seating depth",
            "rating": "3", # Process rating -> O in Causes
            "stage": "Loading Phase",
            "spec": "Must be flush to pin base",
            "check": "Electronic proximity sensor",
            "reaction_plan": "Clean fixture pins; reset station"
        })

        # Link to Elem 30
        control_plans.append({
            "gspas_id": gspas_id,
            "elem_no": sc["elements"][2]["no"],
            "product_characteristic": "Clip status",
            "process_characteristic": "Insertion Force Profile",
            "rating": "5",
            "stage": "Post-clipping",
            "spec": "Full insertion reached",
            "check": "Smart-tool tactile feedback",
            "reaction_plan": "Re-install clip; check for damage"
        })

        await db.gspas_control_plan.insert_many(control_plans)

    print(f"✅ Demo data seeded successfully for {len(scenarios)} GSPAS records.")

if __name__ == "__main__":
    asyncio.run(seed_gspas_demo())
