#!/usr/bin/env python3
"""
db_check.py  — Run this from your backend folder to inspect all ERP collections.
Usage:  python db_check.py
"""
import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

MONGO_URL = "mongodb://localhost:27017"
DB_NAME   = "ManufacturingERPTraining"

async def check():
    client = AsyncIOMotorClient(MONGO_URL)
    db     = client[DB_NAME]

    collections = [
        "stations", "operators", "gspas", "elements",
        "stationelementmap", "videos", "users", "videosteps",
        "userprogress", "sessions"
    ]

    print("\n" + "="*55)
    print(f"  DATABASE: {DB_NAME}")
    print("="*55)

    for col_name in collections:
        col   = db[col_name]
        count = await col.count_documents({})
        sample = await col.find_one()

        if count == 0:
            status = "?  EMPTY"
        else:
            status = f"?  {count} document(s)"

        print(f"\n[{col_name}]  {status}")

        if sample:
            # Print keys only (no sensitive values)
            keys = list(sample.keys())
            print(f"   Fields : {keys}")

            # Print one readable sample per collection
            if col_name == "stations":
                print(f"   Sample : {sample.get('station_number')} — {sample.get('station_name')}")
            elif col_name == "operators":
                print(f"   Sample : qps_id={sample.get('qps_id')}  user_id={sample.get('user_id')}")
            elif col_name == "users":
                print(f"   Sample : username={sample.get('username')}  role={sample.get('role')}")
            elif col_name == "videos":
                print(f"   Sample : wes_number={sample.get('wes_number')}  file={sample.get('filename')}")
            elif col_name == "videosteps":
                print(f"   Sample : step_number={sample.get('step_number')}  video_id={sample.get('video_id')}")

    # Extra: show all user roles
    print("\n" + "-"*55)
    print("  USER ROLES BREAKDOWN")
    print("-"*55)
    for role in ["creator", "approver", "user"]:
        n = await db.users.count_documents({"role": role})
        print(f"   {role:10s} : {n} user(s)")

    # Extra: show all stations list
    print("\n" + "-"*55)
    print("  ALL STATIONS")
    print("-"*55)
    stations = await db.stations.find().sort("station_number", 1).to_list(100)
    if stations:
        for s in stations:
            print(f"   {s.get('station_number','?'):10s}  {s.get('station_name','?')}")
    else:
        print("   (none)")

    # Extra: show all videos
    print("\n" + "-"*55)
    print("  ALL VIDEOS (WES)")
    print("-"*55)
    videos = await db.videos.find().sort("uploaded_at", -1).to_list(50)
    if videos:
        for v in videos:
            print(f"   {v.get('wes_number','NO-WES-NUM'):25s}  {v.get('filename','?')}")
    else:
        print("   (none)")

    print("\n" + "="*55)
    client.close()

if __name__ == "__main__":
    asyncio.run(check())

