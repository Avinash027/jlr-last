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

async def seed_gspas_fbb00080_full():
    print("🚀 Seeding High-Density Data for FBB00080...")

    # 1. Target GSPAS Number
    gspas_no = "FBB00080"
    
    # Clean only this GSPAS and its children to avoid clearing other demo data
    gs = await db.gspas.find_one({"gspas_number": gspas_no})
    if gs:
        gspas_id = str(gs["_id"])
        await db.gspas.delete_one({"_id": gs["_id"]})
        await db.gspas_elements_v2.delete_many({"gspas_id": gspas_id})
        await db.gspas_fmea.delete_many({"gspas_id": gspas_id})
        await db.gspas_control_plan.delete_many({"gspas_id": gspas_id})
    
    # 2. Re-create main record
    gspas_id = str(ObjectId())
    await db.gspas.insert_one({
        "_id": ObjectId(gspas_id),
        "gspas_number": gspas_no,
        "version": "1.2",
        "rev": "A",
        "process_title": "REAR CENTRE BUMPER SUPPORT BRACKET TO BIW",
        "family": "L663 DEFENDER",
        "status": "active",
        "created_at": datetime.utcnow()
    })

    # 3. Elements (Steps) - 5 steps
    elements = [
        {"no": "0010", "text": "OBTAIN (REAR BUMPER SUPPORT) BRACKET FROM RACK", "func": "Manual Handling", "cs": "Quality"},
        {"no": "0020", "text": "INSPECT BRACKET FOR SURFACE SCRATCHES", "func": "Quality Check", "cs": "Safety"},
        {"no": "0030", "text": "LOAD BRACKET TO JIG PINS AND ENGAGE CLAMPS", "func": "Fixturing", "cs": "Quality"},
        {"no": "0040", "text": "LOCATE 4X RETAINER CLIPS INTO MOUNT HOLES", "func": "Part Loading", "cs": "Quality"},
        {"no": "0050", "text": "VERIFY FULL SEATING OF CLIPS WITH TACTILE CHECK", "func": "Validation", "cs": "Safety"}
    ]
    for e in elements:
        await db.gspas_elements_v2.insert_one({
            "gspas_id": gspas_id,
            "elem_no": e["no"],
            "element_text": e["text"],
            "process_function": e["func"],
            "elem_c_s": e["cs"]
        })

    # 4. FMEA Rows (~8 points across different elements)
    fmea_entries = [
        # Element 0010 - FM1 (Multiple Causes)
        {
            "gspas_id": gspas_id, "elem_no": "0010", "failure_mode": "Dented Mounting Flange",
            "effects": "Bracket will not sit flush to body; potential air leak", "severity": 7, "class": "Q",
            "cause": "Impact damage during kitting transit", "prevention_controls": "Protective bin separators",
            "detection_controls": "Operator visual check at pick", "rpn": 70
        },
        {
            "gspas_id": gspas_id, "elem_no": "0010", "failure_mode": "Dented Mounting Flange",
            "effects": "Bracket will not sit flush to body; potential air leak", "severity": 7, "class": "Q",
            "cause": "Improper stacking on line-side rail", "prevention_controls": "Bin quantity limit (Max 5)",
            "detection_controls": "None currently established", "rpn": 120
        },
        # Element 0010 - FM2
        {
            "gspas_id": gspas_id, "elem_no": "0010", "failure_mode": "Incorrect Variant (LHD/RHD)",
            "effects": "Incompatible with chassis mounting point", "severity": 8, "class": "S",
            "cause": "Bin mislabel at supplier source", "prevention_controls": "Supplier Barcode validation",
            "detection_controls": "Variant visual ID (Color dot)", "rpn": 48
        },
        # Element 0030 - FM1
        {
            "gspas_id": gspas_id, "elem_no": "0030", "failure_mode": "Jig Seating Depth Incomplete",
            "effects": "Mis-aligned bumper; Gap/Flush issues", "severity": 6, "class": "Q",
            "cause": "Foreign debris in jig pin pocket", "prevention_controls": "Weekly PM cleaning",
            "detection_controls": "Jig seating proximity sensor", "rpn": 36
        },
        # Element 0040 - FM1 (Multiple Causes)
        {
            "gspas_id": gspas_id, "elem_no": "0040", "failure_mode": "Clip deformed during insertion",
            "effects": "Insufficient retention force; loose bumper", "severity": 9, "class": "Safety",
            "cause": "Angular insertion error by operator", "prevention_controls": "Standard OP training",
            "detection_controls": "Post-clipping pull test", "rpn": 135
        },
        {
            "gspas_id": gspas_id, "elem_no": "0040", "failure_mode": "Clip deformed during insertion",
            "effects": "Insufficient retention force; loose bumper", "severity": 9, "class": "Safety",
            "cause": "Clip material brittleness (Cold shop)", "prevention_controls": "Ambient temperature control",
            "detection_controls": "None established", "rpn": 180
        },
         # Element 0050 - FM1
        {
            "gspas_id": gspas_id, "elem_no": "0050", "failure_mode": "Skip tactile verification",
            "effects": "Undetected defect released to next line", "severity": 8, "class": "S",
            "cause": "High takt time pressure / distraction", "prevention_controls": "SWI visual reminder aids",
            "detection_controls": "Team leader periodic audit", "rpn": 96
        }
    ]
    await db.gspas_fmea.insert_many(fmea_entries)

    # 5. Control Plan (~8 data points)
    control_plans = [
        # Link back to Elem 0010 (Dents & Variants)
        {
            "gspas_id": gspas_id, "elem_no": "0010",
            "product_characteristic": "Flange Flatness Check", "process_characteristic": "Bin handling method",
            "rating": "3", "stage": "Loading", "spec": "No visual deformation",
            "check": "Go/No-Go Gauge", "reaction_plan": "Quarantine batch; Call Quality Lead"
        },
        {
            "gspas_id": gspas_id, "elem_no": "0010",
            "product_characteristic": "Variant Verification", "process_characteristic": "Bin Location",
            "rating": "2", "stage": "Pick from Bin", "spec": "Match label to build sheet",
            "check": "Scan-Match system", "reaction_plan": "Lock station; Re-scan bin"
        },
        # Link to Elem 0030 (Jig seating)
        {
            "gspas_id": gspas_id, "elem_no": "0030",
            "product_characteristic": "Bracket to BIW Gap", "process_characteristic": "Fixture Air Pressure",
            "rating": "4", "stage": "Clamping Phase", "spec": "6.0 Bar +/- 0.5",
            "check": "Integrated Pressure Gauge", "reaction_plan": "Adjust regulator; Check for leaks"
        },
        {
            "gspas_id": gspas_id, "elem_no": "0030",
            "product_characteristic": "Location Slot Depth", "process_characteristic": "Pin Condition",
            "rating": "5", "stage": "Alignment Check", "spec": "Must reach Z-stop",
            "check": "Proximity Sensor (Smart Jigs)", "reaction_plan": "Clear debris from pins; Reset Jig"
        },
        # Link to Elem 0040 (Clipping)
        {
            "gspas_id": gspas_id, "elem_no": "0040",
            "product_characteristic": "Clip status", "process_characteristic": "Insertion Angle",
            "rating": "6", "stage": "Mounting", "spec": "90 Deg perpendicular",
            "check": "Manual Feedback / Snap Sound", "reaction_plan": "Replace clip if snap not heard"
        },
        # Link to Elem 0050 (Verification)
        {
            "gspas_id": gspas_id, "elem_no": "0050",
            "product_characteristic": "Retention Reliability", "process_characteristic": "Auditing frequency",
            "rating": "7", "stage": "Final Inspection", "spec": "No movement under 5kg pull",
            "check": "Tactile Pull Test (100%)", "reaction_plan": "Re-clip part; Tag vehicle"
        },
        {
            "gspas_id": gspas_id, "elem_no": "0050",
            "product_characteristic": "Surface Integrity", "process_characteristic": "None",
            "rating": "2", "stage": "Visual Final", "spec": "Class-A surface (No scratches)",
            "check": "Visual Inspection", "reaction_plan": "Polish if possible; else replace"
        }
    ]
    await db.gspas_control_plan.insert_many(control_plans)

    print(f"✅ FBB00080 fully seeded with high-density demo data.")

if __name__ == "__main__":
    asyncio.run(seed_gspas_fbb00080_full())
