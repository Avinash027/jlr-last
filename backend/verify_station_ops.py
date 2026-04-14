import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId

URL = "mongodb://localhost:27017"
DB_NAME = "Manufacturing_ERP_Training"

async def main():
    client = AsyncIOMotorClient(URL)
    db = client[DB_NAME]
    
    # 1. Get a station
    station = await db.stations.find_one({})
    if not station:
        print("No stations found.")
        return
        
    s_id_str = str(station["_id"])
    s_num = station.get("station_number")
    print(f"Station: {s_num} (_id: {s_id_str}, type: {type(station['_id'])})")
    
    # 2. Find operators for this station
    ops_by_str = await db.operators.find({"station_id": s_id_str}).to_list(None)
    ops_by_id = await db.operators.find({"station_id": station["_id"]}).to_list(None)
    
    print(f"Operators found with STRING station_id: {len(ops_by_str)}")
    for op in ops_by_str[:2]:
        print(f"  - {op.get('operator_name')} (QPS: {op.get('qps_id')}) (station_id in doc: {op.get('station_id')})")
        
    print(f"Operators found with OBJECTID station_id: {len(ops_by_id)}")
    
    # 3. Print all operator station_ids to inspect formats
    all_ops = await db.operators.find({}).limit(5).to_list(None)
    print("\nSample Operator records:")
    for op in all_ops:
        print(f"  Name: {op.get('operator_name')}")
        print(f"  qps_id: {op.get('qps_id')}")
        print(f"  station_id: {op.get('station_id')} (type: {type(op.get('station_id'))})")
        print(f"  station_number: {op.get('station_number')}")
        
    client.close()

if __name__ == "__main__":
    asyncio.run(main())

