import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId
from datetime import datetime

# The legacy backend uses Manufacturing_ERP_Training
MONGO_URL = "mongodb://localhost:27017"
DB_NAME = "Manufacturing_ERP_Training"

client = AsyncIOMotorClient(MONGO_URL)
db = client[DB_NAME]

async def seed():
    print(f"?? Targeting DB: {DB_NAME}")

    # Step 1: Find the exact FBB00080 record
    gs = await db.gspas.find_one({"gspas_number": "FBB00080"})
    if not gs:
        print("? FBB00080 not found in Manufacturing_ERP_Training")
        # Let's list what's there
        async for g in db.gspas.find({}, {"gspas_number": 1, "process_title": 1}):
            print(f"  Found: [{str(g['_id'])}] {g.get('gspas_number')} | {g.get('process_title')}")
        return

    gspas_id = str(gs["_id"])
    print(f"? Found FBB00080 with ID: {gspas_id}")
    print(f"   Title: {gs.get('process_title')}")

    # Step 2: Clear old FMEA and CP for this gspas
    await db.gspas_fmea.delete_many({"gspas_id": gspas_id})
    await db.gspas_control_plan.delete_many({"gspas_id": gspas_id})
    print("?? Cleared old FMEA and CP data for FBB00080")

    # Step 3: Check what elements exist
    els = await db.gspas_elements_v2.find({"gspas_id": gspas_id}).to_list(100)
    print(f"\n?? Found {len(els)} existing elements:")
    for e in els:
        print(f"  elem_no={e.get('elem_no')} | {e.get('element_text', e.get('elem_text', ''))[:60]}")

    # Use real elem_nos from what's actually in the DB
    elem_list = [e.get("elem_no") for e in els]
    e1 = elem_list[0] if len(elem_list) > 0 else "0010"
    e2 = elem_list[1] if len(elem_list) > 1 else "0020"
    e3 = elem_list[2] if len(elem_list) > 2 else "0030"
    e4 = elem_list[3] if len(elem_list) > 3 else "0040"

    # Step 4: Seed rich FMEA data
    fmea_rows = [
        # Element 1 - FM1 with 2 causes
        {
            "gspas_id": gspas_id, "elem_no": e1,
            "failure_mode": "Incorrect Part Obtained",
            "effects": "Wrong component assembled; assembly fitment issues; rework required",
            "severity": 7, "class": "Q",
            "cause": "Bin mislabelling at supplier source",
            "prevention_controls": "Supplier barcode verification system",
            "detection_controls": "Visual part number check at pick", "rpn": 84
        },
        {
            "gspas_id": gspas_id, "elem_no": e1,
            "failure_mode": "Incorrect Part Obtained",
            "effects": "Wrong component assembled; assembly fitment issues; rework required",
            "severity": 7, "class": "Q",
            "cause": "Operator picks from wrong bin location",
            "prevention_controls": "Kanban signalling with colour coding",
            "detection_controls": "Scan-to-assemble confirmation", "rpn": 56
        },
        # Element 1 - FM2
        {
            "gspas_id": gspas_id, "elem_no": e1,
            "failure_mode": "Dented Mounting flange",
            "effects": "Bracket will not seat flush; potential water ingress",
            "severity": 8, "class": "S",
            "cause": "Forklift impact during bin transit",
            "prevention_controls": "Foam-lined protective bins",
            "detection_controls": "100% visual inspection at point of use", "rpn": 128
        },
        # Element 2 - FM1 with 2 causes
        {
            "gspas_id": gspas_id, "elem_no": e2,
            "failure_mode": "Grasp tool slippage",
            "effects": "Part drops; potential injury; component damage",
            "severity": 9, "class": "Safety",
            "cause": "Worn tool grip pads",
            "prevention_controls": "Weekly PM grip inspection",
            "detection_controls": "Operator tactile feedback", "rpn": 81
        },
        {
            "gspas_id": gspas_id, "elem_no": e2,
            "failure_mode": "Grasp tool slippage",
            "effects": "Part drops; potential injury; component damage",
            "severity": 9, "class": "Safety",
            "cause": "Incorrect torque on gripper",
            "prevention_controls": "Tool calibration schedule",
            "detection_controls": "Torque audit every shift", "rpn": 63
        },
        # Element 3 - FM1
        {
            "gspas_id": gspas_id, "elem_no": e3,
            "failure_mode": "Bracket misalignment on jig",
            "effects": "Hole mis-match on BIW; rework required",
            "severity": 6, "class": "Q",
            "cause": "Debris in locating pin pocket",
            "prevention_controls": "Jig cleaning checklist (daily)",
            "detection_controls": "Proximity sensor on jig (auto-reject)", "rpn": 36
        },
        # Element 4 - FM1 with 2 causes
        {
            "gspas_id": gspas_id, "elem_no": e4,
            "failure_mode": "Clip does not fully engage",
            "effects": "Loose bracket, rattle noise in vehicle",
            "severity": 8, "class": "Q",
            "cause": "Insertion angle outside spec (>15 deg)",
            "prevention_controls": "Guide rail on assembly aid",
            "detection_controls": "Smart tooling snap-confirmation", "rpn": 96
        },
        {
            "gspas_id": gspas_id, "elem_no": e4,
            "failure_mode": "Clip does not fully engage",
            "effects": "Loose bracket, rattle noise in vehicle",
            "severity": 8, "class": "Q",
            "cause": "Cold ambient temperature making clip brittle",
            "prevention_controls": "Shop temperature maintained >18°C",
            "detection_controls": "Pull test (5kg load, 100% check)", "rpn": 64
        },
    ]
    await db.gspas_fmea.insert_many(fmea_rows)
    print(f"\n? Inserted {len(fmea_rows)} FMEA records")

    # Step 5: Seed rich Control Plan data
    cp_rows = [
        {
            "gspas_id": gspas_id, "elem_no": e1,
            "product_characteristic": "Flange Flatness / Surface Integrity",
            "process_characteristic": "Bin Handling Method",
            "rating": "5", "stage": "Pre-Load Inspection",
            "specification_tolerance": "No visual deformation; = 0.3mm warp",
            "control_method": "Visual check + Manual Go/No-Go Gauge",
            "reaction_plan": "Quarantine entire batch; Notify QE immediately"
        },
        {
            "gspas_id": gspas_id, "elem_no": e1,
            "product_characteristic": "Part Number Verification",
            "process_characteristic": "Bin Location Accuracy",
            "rating": "3", "stage": "Parts Pick",
            "specification_tolerance": "Exact match to build schedule",
            "control_method": "Barcode scan-to-confirm system",
            "reaction_plan": "Lock station and reschedule kitting"
        },
        {
            "gspas_id": gspas_id, "elem_no": e2,
            "product_characteristic": "None",
            "process_characteristic": "Grip Tool Clamping Force",
            "rating": "4", "stage": "Tool Usage",
            "specification_tolerance": "20–25 Nm clamp force",
            "control_method": "Calibrated torque wrench (daily check)",
            "reaction_plan": "Remove tool from service; replace grip pad"
        },
        {
            "gspas_id": gspas_id, "elem_no": e3,
            "product_characteristic": "Bracket-to-BIW Location (X/Y/Z)",
            "process_characteristic": "Jig Pin Condition",
            "rating": "7", "stage": "Jig Clamping",
            "specification_tolerance": "±0.5mm on all datum points",
            "control_method": "Jig proximity sensor + CMM verify (1/shift)",
            "reaction_plan": "Clean pins; run CMM check; notify QE if out"
        },
        {
            "gspas_id": gspas_id, "elem_no": e3,
            "product_characteristic": "Clamp Seating Depth",
            "process_characteristic": "Pneumatic Supply Pressure",
            "rating": "6", "stage": "Fixture Lock",
            "specification_tolerance": "6.0 ± 0.3 Bar",
            "control_method": "Integrated pressure gauge on fixture",
            "reaction_plan": "Adjust airline regulator; re-check 3x"
        },
        {
            "gspas_id": gspas_id, "elem_no": e4,
            "product_characteristic": "Clip Engagement Status",
            "process_characteristic": "Operator Insertion Angle",
            "rating": "8", "stage": "Final Assembly",
            "specification_tolerance": "90 ± 10 deg perpendicular",
            "control_method": "Smart tool haptic snap-detection",
            "reaction_plan": "Remove and re-insert clip; tag vehicle for audit"
        },
        {
            "gspas_id": gspas_id, "elem_no": e4,
            "product_characteristic": "Bracket Retention Force",
            "process_characteristic": "None",
            "rating": "9", "stage": "Final Inspection",
            "specification_tolerance": "= 5 kg pull-off force (100% check)",
            "control_method": "Standard pull test gauge",
            "reaction_plan": "Re-clip; re-test; fail ? remove bracket and rework"
        },
    ]
    await db.gspas_control_plan.insert_many(cp_rows)
    print(f"? Inserted {len(cp_rows)} Control Plan records")
    print("\n?? FBB00080 fully seeded in Manufacturing_ERP_Training!")

if __name__ == "__main__":
    asyncio.run(seed())

