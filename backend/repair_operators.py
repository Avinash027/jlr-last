import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

URL = "mongodb://localhost:27017"
DB_NAME = "Manufacturing_ERP_Training"

async def main():
    client = AsyncIOMotorClient(URL)
    db = client[DB_NAME]
    
    # 1. Get all operators
    ops = await db.operators.find({}).to_list(None)
    print(f"Found {len(ops)} operators to repair.")
    
    fixed = 0
    skipped = 0
    
    for op in ops:
        st_num = op.get("station_number")
        if not st_num:
            skipped += 1
            print(f"  Skipped operator {op.get('qps_id')} (no station_number)")
            continue
            
        st = await db.stations.find_one({"station_number": st_num})
        if not st:
            skipped += 1
            print(f"  Station {st_num} not found to map operator {op.get('qps_id')}")
            continue
            
        new_id = str(st["_id"])
        if op.get("station_id") != new_id:
            await db.operators.update_one(
                {"_id": op["_id"]},
                {"$set": {"station_id": new_id}}
            )
            fixed += 1
            print(f"  ✓ Updated operator {op.get('qps_id')}: {op.get('station_id')} -> {new_id}")
            
    # Also repair operator assignments
    r_assign = await db.operator_assignments.find({}).to_list(None)
    for assign in r_assign:
        # Same logic if needed, but assignments might use operator_user_id
        pass
            
    print(f"\nDone! Fixed {fixed} operators, Skipped {skipped}.")
    client.close()

if __name__ == "__main__":
    asyncio.run(main())

