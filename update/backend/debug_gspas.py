import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId

MONGO_URL = "mongodb://localhost:27017"
client = AsyncIOMotorClient(MONGO_URL)

async def inspect():
    for db_name in ["WES", "JLR"]:
        db = client[db_name]
        colls = await db.list_collection_names()
        if "gspas" not in colls:
            print(f"[{db_name}] - no gspas collection")
            continue
        
        count = await db.gspas.count_documents({})
        print(f"\n=== DB: {db_name} | {count} gspas records ===")
        
        async for g in db.gspas.find({}, {"gspas_number": 1, "process_title": 1, "status": 1}):
            gid = str(g["_id"])
            fe = await db.gspas_elements_v2.count_documents({"gspas_id": gid})
            ff = await db.gspas_fmea.count_documents({"gspas_id": gid})
            fc = await db.gspas_control_plan.count_documents({"gspas_id": gid})
            print(f"  [{gid}] No={g.get('gspas_number')} | elements={fe} fmea={ff} cp={fc}")
        
        # Show first FMEA doc field names
        first_fmea = await db.gspas_fmea.find_one({})
        if first_fmea:
            first_fmea.pop("_id", None)
            print(f"\n  FMEA sample keys: {list(first_fmea.keys())}")
            print(f"  FMEA sample: gspas_id={first_fmea.get('gspas_id')}, cause='{first_fmea.get('cause')}', elem_no={first_fmea.get('elem_no')}")
        
        # Show first CP doc field names
        first_cp = await db.gspas_control_plan.find_one({})
        if first_cp:
            first_cp.pop("_id", None)
            print(f"\n  CP sample keys: {list(first_cp.keys())}")
            print(f"  CP gspas_id={first_cp.get('gspas_id')}, product_char='{first_cp.get('product_characteristic')}', process_char='{first_cp.get('process_characteristic')}'")

asyncio.run(inspect())
