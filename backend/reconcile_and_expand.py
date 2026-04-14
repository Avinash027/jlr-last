import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
import os
from dotenv import load_dotenv
from bson import ObjectId
from datetime import datetime

load_dotenv()

async def reconcile_data():
    client = AsyncIOMotorClient(os.getenv("MONGODB_URL", "mongodb://localhost:27017"))
    db = client[os.getenv("DB_NAME", "Manufacturing_ERP_Training")]
    
    # -- 1. MAP OLD TO NEW --------------------------------------------------
    # Old codes were like "ST-001", new are "L1-ST-001"
    # Let's find all stations and create a mapping by core number
    all_stns = await db.stations.find().to_list(1000)
    old_id_to_new_id = {}
    
    # Identify the correct "New" L1 stations
    new_l1 = { s.get("station_code"): s["_id"] for s in all_stns if s.get("line_code") == "L1" and s.get("station_code", "").startswith("L1-ST-") }
    
    # Find matching "Old" stations
    for s in all_stns:
        code = s.get("station_code") or s.get("station_number") or ""
        # If code is "ST-001" or "st-001", find "L1-ST-001"
        import re
        m = re.search(r"ST[ \-]*(\d+)", code, re.IGNORECASE)
        if m and s.get("line_code") != "L1":
            num = m.group(1).zfill(3)
            target_code = f"L1-ST-{num}"
            if target_code in new_l1:
                old_id_to_new_id[str(s["_id"])] = str(new_l1[target_code])
                print(f"Mapping legacy {code} ({s['_id']}) -> {target_code} ({new_l1[target_code]})")

    # -- 2. DATA MIGRATION ---------------------------------------------------
    collections_to_fix = [
        ("pfmea_records", "station_id"),
        ("station_element_map", "station_id"),
        ("gspas_station_map", "station_id"),
        ("operators", "station_id"),
        ("videos", "station_id")
    ]
    
    for coll_name, field in collections_to_fix:
        print(f"Migrating {coll_name} field '{field}'...")
        for old_id, new_id in old_id_to_new_id.items():
            # Update both string and ObjectId formats
            await db[coll_name].update_many({field: old_id}, {"$set": {field: new_id}})
            await db[coll_name].update_many({field: ObjectId(old_id)}, {"$set": {field: new_id if isinstance(new_id, str) else str(new_id)}})
            
            # Also update name/code if present
            if coll_name == "pfmea_records":
                # Find matching record to get target name if needed
                target_st = await db.stations.find_one({"_id": ObjectId(new_id)})
                if target_st:
                    await db[coll_name].update_many({"station_id": new_id}, {"$set": {"station_number": target_st.get("station_code")}})

    # -- 3. GENERATE LINE 2 STATIONS -----------------------------------------
    print("\nGenerating Line 2 Stations...")
    l2_exists = await db.stations.count_documents({"line_code": "L2"})
    if l2_exists < 25:
        # Get Line 1 stations as template
        l1_stns = await db.stations.find({"line_code": "L1"}).sort("station_code", 1).to_list(100)
        for i in range(1, 26):
            code_num = str(i).zfill(3)
            code = f"L2-ST-{code_num}"
            existing = await db.stations.find_one({"station_code": code})
            if not existing:
                template = l1_stns[i-1] if i-1 < len(l1_stns) else {}
                new_st = {
                    "line_code": "L2",
                    "station_code": code,
                    "name": template.get("name", f"Line 2 Station {i}").replace("L1", "L2"),
                    "station_number": code,
                    "status": "active",
                    "created_at": datetime.utcnow()
                }
                await db.stations.insert_one(new_st)
                print(f" - Created {code}")
            else:
                print(f" - {code} already exists")
    else:
        print("Line 2 already has stations.")

    # -- 4. CLEANUP ----------------------------------------------------------
    print("\nCleaning up orphaned/invalid stations...")
    # Delete stations with None/Empty code that are not L1
    await db.stations.delete_many({"station_code": None, "line_code": {"$ne": "L1"}})
    # Also delete the old legacy stations we migrated FROM (keep them if you want, but user said migrate)
    for old_id in old_id_to_new_id.keys():
        await db.stations.delete_one({"_id": ObjectId(old_id)})
        print(f" - Removed legacy station ID {old_id}")

    print("\nReconciliation Complete.")

if __name__ == "__main__":
    asyncio.run(reconcile_data())

