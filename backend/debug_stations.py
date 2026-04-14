import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
import os
from dotenv import load_dotenv

load_dotenv()

async def debug_stats():
    client = AsyncIOMotorClient(os.getenv("MONGODB_URL", "mongodb://localhost:27017"))
    db = client[os.getenv("DB_NAME", "Manufacturing_ERP_Training")]
    
    print("--- ALL STATIONS (ID, Code, Line) ---")
    stns = await db.stations.find().sort("line_code", 1).to_list(1000)
    for s in stns:
        print(f"ID: {s['_id']}, Line: {s.get('line_code')}, Code: {s.get('station_code') or s.get('station_number')}, Name: {s.get('name')}")

if __name__ == "__main__":
    asyncio.run(debug_stats())

