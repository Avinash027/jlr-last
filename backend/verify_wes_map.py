import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId

URL = "mongodb://localhost:27017"
DB_NAME = "Manufacturing_ERP_Training"

async def main():
    client = AsyncIOMotorClient(URL)
    db = client[DB_NAME]
    
    maps = await db.station_element_map.find({}).to_list(10)
    print(f"Sample station_element_map records (total: {await db.station_element_map.count_documents({})})")
    
    for m in maps:
        s_id = m.get("station_id")
        e_id = m.get("element_id")
        wes_no = m.get("wes_number")
        
        # Verify station exists
        st_found = False
        try:
            st = await db.stations.find_one({"_id": ObjectId(s_id)}) if ObjectId.is_valid(s_id) else await db.stations.find_one({"_id": s_id})
            st_found = bool(st)
        except: pass
        
        # Verify element exists
        el_found = False
        try:
            el = await db.elements.find_one({"_id": ObjectId(e_id)}) if ObjectId.is_valid(e_id) else await db.elements.find_one({"_id": e_id})
            el_found = bool(el)
        except: pass
        
        print(f"  Map: {wes_no}")
        print(f"    station_id: {s_id} (found: {st_found})")
        print(f"    element_id: {e_id} (found: {el_found})")

    client.close()

if __name__ == "__main__":
    asyncio.run(main())

