
import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId
import os

async def seed_new_sections():
    client = AsyncIOMotorClient("mongodb://localhost:27017")
    db = client.Manufacturing_ERP_Training
    
    # Define Sections
    sections = [
        {
            "line_code": "LOGISTICS",
            "name": "Logistics operations",
            "checkpoints": ["JLC", "L block", "Decant"]
        },
        {
            "line_code": "OTA",
            "name": "OTA Check Points",
            "checkpoints": ["WAHA", "RBT", "DT", "WT", "PS", "PRE CAL", "CAL"]
        }
    ]
    
    for section in sections:
        line_code = section["line_code"]
        # Ensure Line exists
        await db.lines.update_one(
            {"line_code": line_code},
            {"$set": {"name": section["name"]}},
            upsert=True
        )
        
        for cp_name in section["checkpoints"]:
            # Ensure Station (Check Point) exists
            # We'll use cp_name as station_code
            stn = await db.stations.find_one({"station_code": cp_name, "line_code": line_code})
            if not stn:
                res = await db.stations.insert_one({
                    "station_code": cp_name,
                    "name": cp_name,
                    "line_code": line_code
                })
                stn_id = res.inserted_id
            else:
                stn_id = stn["_id"]
            
            # Add 2 QPS (operators) for each checkpoint
            for i in range(1, 3):
                qps_id = f"QPS-{line_code[:3]}-{cp_name[:3]}-{i:02d}"
                op_name = f"{cp_name} Operator {i}"
                await db.operators.update_one(
                    {"qps_id": qps_id},
                    {"$set": {
                        "name": op_name,
                        "station_id": str(stn_id),
                        "status": "active"
                    }},
                    upsert=True
                )
    
    print("Seeding completed successfully.")

if __name__ == "__main__":
    asyncio.run(seed_new_sections())
