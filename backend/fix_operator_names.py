import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId
import os
from dotenv import load_dotenv

load_dotenv()

MONGO_URL = os.getenv("MONGODB_URL", "mongodb://localhost:27017")
DB_NAME = os.getenv("DB_NAME", "Manufacturing_ERP_Training")

async def cleanup_operators():
    client = AsyncIOMotorClient(MONGO_URL)
    db = client[DB_NAME]
    operators_col = db.operators
    
    print(f"Connecting to {DB_NAME}...")
    
    operators = await operators_col.find().to_list(None)
    print(f"Found {len(operators)} operators.")
    
    for op in operators:
        op_id = op["_id"]
        qps_id = op.get("qps_id", "")
        name = op.get("name", "")
        station_id = op.get("station_id", "")
        
        changed = False
        new_qps_id = qps_id
        
        # 1. Clean up qps_id
        if " - " in qps_id:
            new_qps_id = qps_id.split(" - ")[0].strip()
            changed = True
        elif " — " in qps_id:
            new_qps_id = qps_id.split(" — ")[0].strip()
            changed = True
            
        # 2. Clean up name
        new_name = name
        if name.startswith("Operator "):
            actual_label = name.replace("Operator ", "").strip()
            if " - " in actual_label:
                # It's a redundant label like "Operator QPS-01-01 - Operator 1"
                # We want it to be "Operator QPS-01-01"
                clean_qps = actual_label.split(" - ")[0].strip()
                new_name = f"Operator {clean_qps}"
                changed = True
            elif " — " in actual_label:
                clean_qps = actual_label.split(" — ")[0].strip()
                new_name = f"Operator {clean_qps}"
                changed = True
        
        if changed:
            print(f"Cleaning up Operator {op_id}:")
            print(f"  Old QPS: {qps_id} -> New QPS: {new_qps_id}")
            print(f"  Old Name: {name} -> New Name: {new_name}")
            
            # Check for duplicates before updating
            if new_qps_id != qps_id:
                duplicate = await operators_col.find_one({"qps_id": new_qps_id, "station_id": station_id})
                if duplicate and str(duplicate["_id"]) != str(op_id):
                    print(f"  ! Duplicate found ({duplicate['_id']}). Deleting redundant record.")
                    await operators_col.delete_one({"_id": op_id})
                    continue
            
            await operators_col.update_one(
                {"_id": op_id},
                {"$set": {"qps_id": new_qps_id, "name": new_name}}
            )

    print("Cleanup complete.")

if __name__ == "__main__":
    asyncio.run(cleanup_operators())
