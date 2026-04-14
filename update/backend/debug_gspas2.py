import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId

client = AsyncIOMotorClient("mongodb://localhost:27017")
db = client["WES"]

async def run():
    old_id = "69ca10f78fb62486d1a05837"
    try:
        g = await db.gspas.find_one({"_id": ObjectId(old_id)})
        if g:
            gid = str(g["_id"])
            fe = await db.gspas_elements_v2.count_documents({"gspas_id": gid})
            ff = await db.gspas_fmea.count_documents({"gspas_id": gid})
            fc = await db.gspas_control_plan.count_documents({"gspas_id": gid})
            print(f"OLD GSPAS EXISTS: {g.get('gspas_number')} - {g.get('process_title')}")
            print(f"  elements={fe} fmea={ff} cp={fc}")
            async for f in db.gspas_fmea.find({"gspas_id": gid}):
                print(f"  FM: {f.get('failure_mode')} | cause={f.get('cause')} | elem={f.get('elem_no')}")
        else:
            print(f"OLD ID NOT IN WES DB")
    except Exception as e:
        print(f"Error: {e}")
    
    # Also list all gspas
    print("\n--- ALL GSPAS in WES ---")
    async for g in db.gspas.find({}, {"gspas_number": 1, "process_title": 1}):
        print(f"  ID={str(g['_id'])} | No={g.get('gspas_number')} | {g.get('process_title')}")

asyncio.run(run())
