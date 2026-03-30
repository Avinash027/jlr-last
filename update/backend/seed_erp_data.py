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

async def seed_gspas_full():
    print("🚀 Starting GSPAS, FMEA, and CP Seeding...")

    # 1. Clear existing data
    await db.gspas.delete_many({})
    await db.gspas_elements_v2.delete_many({})
    await db.gspas_tools.delete_many({})
    await db.gspas_parts.delete_many({})
    await db.gspas_fmea.delete_many({})
    await db.gspas_control_plan.delete_many({})
    print("🧹 Cleared old GSPAS data.")

    # 2. Main GSPAS Document
    gspas_id = str(ObjectId())
    gspas_doc = {
        "_id": ObjectId(gspas_id),
        "gspas_number": "GSPAS-DEF-110-001",
        "version": "1.0",
        "process_title": "Front Bumper & Grille Assembly",
        "line_code": "L1",
        "my": "2024",
        "fam": "DEFENDER",
        "status": "active",
        "ph_owner": "Manufacturing Engineering",
        "created_at": datetime.utcnow()
    }
    await db.gspas.insert_one(gspas_doc)

    # 3. Elements (Steps)
    # Columns: Elem No, Record Typ, Sort No, Elem C/S, Element Text, Element Remarks...
    elements = [
        {
            "gspas_id": gspas_id,
            "elem_no": "10",
            "sort_no": 1,
            "element_text": "Retrieve Front Bumper Assembly from Rack",
            "element_remarks": "Handle with care to avoid paint scratches",
            "ai_time": 45,
            "elem_c_s": "Safety"
        },
        {
            "gspas_id": gspas_id,
            "elem_no": "20",
            "sort_no": 2,
            "element_text": "Align Bumper to Front Chassis Mounts",
            "element_remarks": "Ensure guide pins are engaged",
            "ai_time": 60,
            "elem_c_s": "Quality"
        },
        {
            "gspas_id": gspas_id,
            "elem_no": "30",
            "sort_no": 3,
            "element_text": "Torque 4x Bolt (M10) to 25Nm",
            "element_remarks": "Use calibrated DC tool",
            "ai_time": 120,
            "elem_c_s": "Safety"
        }
    ]
    await db.gspas_elements_v2.insert_many(elements)

    # 4. Tools
    # Columns: Tool Number, Tool Name, Tool C/S, Nom, Var, Min, Tool Qty, Tool Seq...
    tools = [
        {
            "gspas_id": gspas_id,
            "elem_no": "30",
            "tool_number": "T-DC-992",
            "tool_name": "DC Nut Runner (High Precision)",
            "nom": 25.0,
            "var": 2.5,
            "tool_qty": 1,
            "tool_class": "Primary"
        }
    ]
    await db.gspas_tools.insert_many(tools)

    # 5. Parts
    # Columns: Part Prefix, Part Base, Part Suffix, Part Name, Part C/S, Part Acty...
    parts = [
        {
            "gspas_id": gspas_id,
            "elem_no": "10",
            "part_base": "LR098822",
            "part_name": "BUMPER ASSY - FRONT",
            "part_qty": 1,
            "part_side": "Front"
        },
        {
            "gspas_id": gspas_id,
            "elem_no": "30",
            "part_base": "LR123000",
            "part_name": "BOLT M10 HEX HEAD",
            "part_qty": 4,
            "part_side": "Front"
        }
    ]
    await db.gspas_parts.insert_many(parts)

    # 6. FMEA (Failure Mode and Effects Analysis)
    # Columns: Process Function, Potential Failure Mode, Potential Effect(s) of Failure, Severity, Class...
    # Mapping 'Process Function' to Step Number for linkage.
    fmea_entries = [
        {
            "gspas_id": gspas_id,
            "fmea_id": "FMEA-BUMP-01",
            "elem_no": "30",
            "process_function": "Bolting Bumper to Chassis",
            "failure_mode": "Insufficient Torque Applied",
            "effects": ["Bumper loose during operation", "Safety hazard", "Customer Noise/Vibration"],
            "severity": 9,
            "class": "Critical",
            "cause": "Tool calibration error or operator skips step",
            "occurrence": 2,
            "prevention_controls": "Training and Visual Aid",
            "detection_controls": "DC Tool Torque Monitoring (Winteq)",
            "detection": 3,
            "rpn": 54
        },
        {
            "gspas_id": gspas_id,
            "fmea_id": "FMEA-BUMP-02",
            "elem_no": "20",
            "process_function": "Alignment of Bumper",
            "failure_mode": "Bumper misaligned with panel gap",
            "effects": ["Poor aesthetics", "Wind noise at high speed"],
            "severity": 5,
            "class": "Quality",
            "cause": "Guide pins worn or bent",
            "occurrence": 4,
            "prevention_controls": "Regular guide pin maintenance",
            "detection_controls": "Visual inspection by QA",
            "detection": 4,
            "rpn": 80
        }
    ]
    await db.gspas_fmea.insert_many(fmea_entries)

    # 7. CP (Control Plan)
    # Columns: GSPAS ref, Operation Description, Machine/Tools, Special char Class, Specification, Methods, Sample Size, Freq, Control Process, Reaction Plan...
    control_plans = [
        {
            "gspas_id": gspas_id,
            "fmea_id": "FMEA-BUMP-01", # Link to FMEA
            "elem_no": "30",
            "operation_description": "Final Torque Check on 4x Mounting Bolts",
            "tools_device": "Winteq DC Monitoring System",
            "special_char_class": "S",
            "specification_tolerance": "25Nm +/- 2.5",
            "evaluation_measurement_method": "Torque Transducer (Real-time)",
            "sample_size": "100%",
            "sample_frequency": "Every vehicle",
            "control": "Poka-Yoke Nut Runner Log",
            "reaction_plan": "Station Bypass Lockout / Team Leader Call"
        },
        {
            "gspas_id": gspas_id,
            "fmea_id": "FMEA-BUMP-02",
            "elem_no": "20",
            "operation_description": "Gap & Flush Measurement",
            "tools_device": "Feelers / Optical Scanner",
            "special_char_class": "Q",
            "specification_tolerance": "3.5mm +/- 0.5",
            "evaluation_measurement_method": "Feeler Gauge / Automated Vision",
            "sample_size": "1/10",
            "sample_frequency": "Every 10 vehicles",
            "control": "SPC Chart Charting",
            "reaction_plan": "Adjust Mount Points / Hold Units"
        }
    ]
    await db.gspas_control_plan.insert_many(control_plans)

    print(f"✅ Successfully seeded GSPAS documentation for {gspas_doc['gspas_number']}")
    print(f"   - {len(elements)} Elements")
    # print(f"   - {len(tools)} Tools")
    # print(f"   - {len(parts)} Parts")
    print(f"   - {len(fmea_entries)} FMEA records")
    print(f"   - {len(control_plans)} Control Plan entries")

if __name__ == "__main__":
    asyncio.run(seed_gspas_full())
