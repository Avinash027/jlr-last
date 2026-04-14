#!/usr/bin/env python3
"""
seed_stations_19_25.py
Run from backend folder: python seed_stations_19_25.py

Adds:
  - Stations 19-25 (STATION 19 ... STATION 25)
  - 5 operators per new station (reusing same OPERATOR_NAMES, new QPS IDs)
  - 5 planned WES *elements* per station (no video — "planned process")
  - gspas assignments (cycling through existing gspas-2026-001..004)
  - Operator user-accounts in users collection (with qps_id tag)
"""

import asyncio, bcrypt
from motor.motor_asyncio import AsyncIOMotorClient
from datetime import datetime
from bson import ObjectId

MONGO_URL = "mongodb://localhost:27017"
DB_NAME   = "Manufacturing_ERP_Training"

NEW_STATION_NAMES = {
    19: "STATION 19",
    20: "STATION 20",
    21: "STATION 21",
    22: "STATION 22",
    23: "STATION 23",
    24: "STATION 24",
    25: "STATION 25",
}

OPERATOR_NAMES = [
    ("Vikram Rao",      "P-2024-2001"),
    ("Sneha Kulkarni",  "P-2024-2002"),
    ("Ramesh Nair",     "P-2024-2003"),
    ("Deepa Joshi",     "P-2024-2004"),
    ("Manoj Tiwari",    "P-2024-2005"),
]

WES_PROCESS_NAMES = [
    "Component Placement",
    "Torque Tightening",
    "Visual Inspection",
    "Clip & Fastener Fix",
    "Final Verification",
]

async def seed():
    client = AsyncIOMotorClient(MONGO_URL)
    db     = client[DB_NAME]

    print(f"\n{'='*60}")
    print(f"  ADDING STATIONS 19-25 to {DB_NAME}")
    print(f"{'='*60}\n")

    # -- Fetch existing gspas IDs ----------------------------------
    gspas_list = await db.gspas.find({}).to_list(None)
    if not gspas_list:
        print("  ? No gspas found in DB — run seed_db.py first!")
        client.close()
        return
    gspas_ids = [g["_id"] for g in gspas_list]
    print(f"  Found {len(gspas_ids)} gspas entries")

    # -- Fetch creator user_id for uploaded_by reference -----------
    creator = await db.users.find_one({"role": "creator"})
    creator_id = str(creator["_id"]) if creator else "unknown"

    total_stations = 0
    total_operators = 0
    total_elements = 0

    for st_num, st_name in NEW_STATION_NAMES.items():
        # Check if station already exists
        existing = await db.stations.find_one({"station_number": f"ST-{st_num:03d}"})
        if existing:
            print(f"  ??  Station ST-{st_num:03d} already exists, skipping")
            continue

        line  = "Line C"
        gspas = gspas_ids[(st_num - 1) % len(gspas_ids)]

        # -- Insert station --
        r_st = await db.stations.insert_one({
            "station_number": f"ST-{st_num:03d}",
            "station_name":   st_name,
            "line":           line,
            "area":           "Assembly",
            "status":         "Active",
            "gspas_id":       gspas,
            "created_at":     datetime.utcnow(),
        })
        station_id = r_st.inserted_id
        total_stations += 1
        print(f"\n  ? Created Station ST-{st_num:03d} — {st_name}")

        # -- Insert 5 operators per station --
        for oi, (fname, pno) in enumerate(OPERATOR_NAMES):
            qps_id = f"QPS-{st_num:02d}-{oi+1:02d}"

            # Check for duplicate QPS
            if await db.operators.find_one({"qps_id": qps_id}):
                print(f"     ??  QPS {qps_id} exists, skipping")
                continue

            # Create user account for operator (with qps_id tag)
            uname = f"op{st_num}_{oi+1}"
            existing_user = await db.users.find_one({"username": uname})
            if not existing_user:
                hp = bcrypt.hashpw(b"operator123", bcrypt.gensalt())
                r_u = await db.users.insert_one({
                    "username":     uname,
                    "password_hash": hp.decode(),
                    "role":         "user",
                    "full_name":    fname,
                    "pno":          pno,
                    "qps_id":       qps_id,          # marks them as operator
                    "station_id":   str(station_id),
                    "created_at":   datetime.utcnow(),
                })
                user_id = str(r_u.inserted_id)
            else:
                user_id = str(existing_user["_id"])

            # Insert into operators collection
            await db.operators.insert_one({
                "qps_id":              qps_id,
                "user_id":             user_id,
                "name":                fname,
                "pno":                 pno,
                "station_id":          str(station_id),
                "station_number":      f"ST-{st_num:03d}",
                "qualification_level": "Level 1",
                "status":              "Active",
                "created_at":          datetime.utcnow(),
            })
            total_operators += 1
            print(f"     ? Operator {qps_id} — {fname}  (login: {uname} / operator123)")

        # -- Insert 5 planned WES elements (no video) --
        for wi, proc_name in enumerate(WES_PROCESS_NAMES):
            wes_no   = f"WES-{st_num:02d}-{wi+1:02d}"
            elem_no  = f"ELEM-{st_num:02d}-{wi+1:02d}"
            desc     = f"{st_name} — {proc_name}"

            # Skip if element already exists
            if await db.elements.find_one({"wes_number": wes_no}):
                print(f"     ??  WES {wes_no} already exists, skipping")
                continue

            r_elem = await db.elements.insert_one({
                "element_number":   elem_no,
                "wes_number":       wes_no,
                "description":      desc,
                "gspas_id":         str(gspas),
                "station_id":       str(station_id),
                "station_number":   f"ST-{st_num:03d}",
                "department":       "Assembly",
                "area":             "Body",
                "care_point":       f"Ensure correct procedure for {proc_name}",
                "has_video":        False,          # ? planned, no video yet
                "has_fmea":         False,
                "has_control_plan": False,
                "planned":          True,           # ? marks as planned process
                "status":           "Active",
                "created_at":       datetime.utcnow(),
            })

            # Station-element map
            await db.station_element_map.insert_one({
                "station_id":  str(station_id),
                "element_id":  str(r_elem.inserted_id),
                "wes_number":  wes_no,
                "created_at":  datetime.utcnow(),
            })

            total_elements += 1
            print(f"     ?? Planned WES {wes_no} — {proc_name} (no video yet)")

    print(f"\n{'='*60}")
    print(f"  DONE!")
    print(f"  Stations added  : {total_stations}")
    print(f"  Operators added : {total_operators}")
    print(f"  Elements added  : {total_elements}")
    print(f"{'='*60}\n")
    print("  New operator logins: op19_1 ... op25_5 / operator123")
    print()

    # Also mark existing elements as planned=False if no video
    # (so the flag is consistent for old data too)
    result = await db.elements.update_many(
        {"planned": {"$exists": False}, "has_video": True},
        {"$set": {"planned": False}}
    )
    print(f"  Backfilled 'planned' flag on {result.modified_count} existing elements")

    client.close()

if __name__ == "__main__":
    asyncio.run(seed())

