"""
migrate_v2.py — Full operator reseed + gspas assignment fix
Run once: python migrate_v2.py
"""
import asyncio
import bcrypt
from datetime import datetime
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId

import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

MONGO_URL = "mongodb+srv://Avinash:Avi12@cluster0.gwrwomo.mongodb.net/?appName=Cluster0"
DB_NAME   = "Manufacturing_ERP_Training"

STATION_NAMES = {
    1:  "Door Panel Trim",   2:  "Instrument Panel", 3:  "Seat Assembly",
    4:  "Engine Bay",        5:  "Wiring Harness",   6:  "Floor Assembly",
    7:  "Roof Lining",       8:  "Bumper Fitment",   9:  "Tyre Assembly",
    10: "Glass Installation",11: "Brake Assembly",   12: "Exhaust Fitment",
    13: "Fuel System",       14: "Suspension Assy",  15: "HVAC Install",
    16: "Final Inspection",  17: "Water Test",       18: "Audit Station",
    19: "STATION 19",        20: "STATION 20",       21: "STATION 21",
    22: "STATION 22",        23: "STATION 23",       24: "STATION 24",
    25: "STATION 25",
}

def hash_pw(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

async def run():
    client = AsyncIOMotorClient(MONGO_URL)
    db = client[DB_NAME]

    print("\n---------------------------------------")
    print("  JLR WES — Operator Migration v2")
    print("---------------------------------------\n")

    # ---------------------------------------------
    # STEP 1: Mark system/role accounts first (don't touch these)
    # ---------------------------------------------
    PROTECTED = {"ADMIN", "creator", "approver", "auditor", "operator"}
    print("Step 1: Protecting system accounts...")
    await db.users.update_many(
        {"username": {"$in": list(PROTECTED)}},
        {"$set": {"is_operator": False, "is_protected": True}}
    )
    print(f"  ? Protected {len(PROTECTED)} system accounts\n")

    # ---------------------------------------------
    # STEP 2: Delete all old operator user accounts
    # (operator1-5, op19_1 ... op25_5, any operatorX pattern)
    # ---------------------------------------------
    print("Step 2: Removing old operator user accounts...")
    old_patterns = [
        {"username": {"$regex": r"^operator\d+$"}},  # operator1, operator2 ...
        {"username": {"$regex": r"^op\d+_\d+$"}},    # op19_1, op19_2 ...
    ]
    deleted_total = 0
    for pat in old_patterns:
        r = await db.users.delete_many(pat)
        deleted_total += r.deleted_count
    print(f"  ? Deleted {deleted_total} old operator user accounts\n")

    # ---------------------------------------------
    # STEP 3: Clear operators collection entirely
    # ---------------------------------------------
    print("Step 3: Clearing operators collection...")
    r = await db.operators.delete_many({})
    print(f"  ? Removed {r.deleted_count} old operator records\n")

    # Clear any old operator assignments too
    r2 = await db.operator_assignments.delete_many({})
    print(f"  ? Removed {r2.deleted_count} old operator_assignments\n")

    # ---------------------------------------------
    # STEP 4: Load all 25 stations
    # ---------------------------------------------
    print("Step 4: Loading stations from DB...")
    stations_cursor = db.stations.find({}).sort("station_number", 1)
    all_stations = await stations_cursor.to_list(length=100)

    # Sort by ST-number
    def st_sort(s):
        try:
            return int(s.get("station_number", "ST-000").replace("ST-", ""))
        except:
            return 999
    all_stations.sort(key=st_sort)

    if len(all_stations) < 25:
        print(f"  ? Only {len(all_stations)} stations found — expected 25.")
        print("  ? Run seed_stations_19_25.py first if stations 19-25 are missing.\n")

    print(f"  ? Found {len(all_stations)} stations\n")

    # ---------------------------------------------
    # STEP 5: Create 50 operators — 2 per station
    # ---------------------------------------------
    print("Step 5: Creating 50 new operators (2 per station)...")
    operator_counter = 1
    operator_user_map = {}  # username -> user_id

    for station in all_stations[:25]:
        station_id  = str(station["_id"])
        station_num = station["station_number"]
        st_n = st_sort(station)
        station_name_key = STATION_NAMES.get(st_n, station.get("station_name", f"Station {st_n}"))

        for slot in range(1, 3):  # 2 operators per station
            username = f"operator{operator_counter}"
            full_name = f"Operator {operator_counter}"

            # Create user account
            user_doc = {
                "username":      username,
                "password_hash": hash_pw("123456"),
                "role":          "user",
                "full_name":     full_name,
                "is_operator":   True,
                "qps_id":        f"QPS-{st_n:02d}-{slot:02d}",
                "created_at":    datetime.utcnow(),
            }
            user_res = await db.users.insert_one(user_doc)
            user_id  = str(user_res.inserted_id)
            operator_user_map[username] = user_id

            # Create operator record
            op_doc = {
                "user_id":            user_id,
                "qps_id":             f"QPS-{st_n:02d}-{slot:02d}",
                "operator_name":      full_name,
                "username":           username,
                "station_id":         station_id,
                "station_number":     station_num,
                "station_name":       station.get("station_name", station_name_key),
                "working_station_ids": [station_id],   # default working station = seeded station
                "qualification_level": "L1",
                "created_at":         datetime.utcnow(),
            }
            await db.operators.insert_one(op_doc)

            print(f"  ? {username} ? {station_num} (QPS-{st_n:02d}-{slot:02d})")
            operator_counter += 1

    print(f"\n  ? Created {operator_counter - 1} operators\n")

    # ---------------------------------------------
    # STEP 6: Mark all remaining non-operator users as is_operator: False
    # ---------------------------------------------
    print("Step 6: Marking remaining users as is_operator: False...")
    r = await db.users.update_many(
        {"is_operator": {"$exists": False}},
        {"$set": {"is_operator": False}}
    )
    print(f"  ? Marked {r.modified_count} users as is_operator: False\n")

    # ---------------------------------------------
    # STEP 7: Fix unassigned elements ? assign to gspas
    # ---------------------------------------------
    print("Step 7: Fixing unassigned WES elements (no gspas_id)...")

    # Load all gspas
    all_gspas = await db.gspas.find({}).to_list(length=100)
    gspas_by_id = {str(g["_id"]): g for g in all_gspas}

    # Load all station-element maps to know which station each element belongs to
    # Elements have station_id field OR we can find via station_element_map
    elem_cursor = db.elements.find({"$or": [
        {"gspas_id": {"$exists": False}},
        {"gspas_id": None},
        {"gspas_id": ""},
    ]})
    unassigned = await elem_cursor.to_list(length=5000)
    print(f"  Found {len(unassigned)} unassigned elements")

    fixed = 0
    skipped = 0
    for elem in unassigned:
        elem_id = elem["_id"]
        # Find which station this element belongs to via station_element_map
        sem = await db.station_element_map.find_one({"element_id": str(elem_id)})
        if not sem:
            # Try matching by wes_number in elements that have station_id
            station_id_direct = elem.get("station_id")
            if not station_id_direct:
                skipped += 1
                continue
            station_obj_id = station_id_direct
        else:
            station_obj_id = sem.get("station_id")

        if not station_obj_id:
            skipped += 1
            continue

        # Find gspas linked to this station via operators collection
        # (operators have station_id and their elements are linked via gspas_id on the operator record)
        # OR find by looking at other elements at that station that DO have a gspas_id
        existing_elem = await db.elements.find_one({
            "station_id": station_obj_id,
            "gspas_id": {"$exists": True, "$ne": None, "$ne": ""},
        })

        if existing_elem:
            gspas_id_to_use = existing_elem["gspas_id"]
        else:
            # Fall back: find gspas via station_element_map and other elements
            # Use the first available gspas as fallback
            if all_gspas:
                gspas_id_to_use = str(all_gspas[0]["_id"])
            else:
                skipped += 1
                continue

        await db.elements.update_one(
            {"_id": elem_id},
            {"$set": {"gspas_id": gspas_id_to_use}}
        )
        fixed += 1

    print(f"  ? Fixed {fixed} elements, skipped {skipped} (no station mapping)\n")

    # ---------------------------------------------
    # STEP 8: Create indexes for operator_assignments
    # ---------------------------------------------
    print("Step 8: Creating indexes for operator_assignments...")
    await db.operator_assignments.create_index([("operator_user_id", 1), ("station_id", 1), ("qps_id", 1)])
    await db.operator_assignments.create_index("operator_user_id")
    await db.operators.create_index("user_id")
    print("  ? Indexes created\n")

    # ---------------------------------------------
    # DONE
    # ---------------------------------------------
    print("---------------------------------------")
    print("  Migration complete!")
    print(f"  • 50 operators created (operator1–50 / password: 123456)")
    print(f"  • 2 operators per station across 25 stations")
    print(f"  • {fixed} unassigned WES elements linked to gspas")
    print("---------------------------------------\n")

    client.close()

if __name__ == "__main__":
    asyncio.run(run())

