import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

URL = "mongodb://localhost:27017"
DB_NAME = "Manufacturing_ERP_Training"

async def main():
    client = AsyncIOMotorClient(URL)
    db = client[DB_NAME]
    
    # 1. Take a sample PFMEA record
    pfmea_sample = await db.pfmea.find_one({"PFMEA_ID": {"$exists": True}})
    if not pfmea_sample:
        print("❌ No PFMEA records found!")
        return
        
    pid = pfmea_sample.get("PFMEA_ID")
    print(f"\nSample PFMEA_ID: '{pid}'")
    
    # 2. Look up Control Plan by that PFMEA_ID
    # Since Excel seeding might make it float/str, let's look up exactly
    cp_list = await db.control_plan.find({"PFMEA_ID": pid}).to_list(None)
    print(f"Found {len(cp_list)} Control Plans for PFMEA_ID '{pid}'")
    
    if len(cp_list) == 0:
        # Check if any CP exists at all
        any_cp = await db.control_plan.find_one({})
        if any_cp:
            print("\nSample Control Plan row PFMEA_ID:")
            print(f"  CP_ID: {any_cp.get('CP_ID')} | PFMEA_ID in CP: '{any_cp.get('PFMEA_ID')}'")
        else:
            print("\n❌ No Control Plan documents found in 'control_plan' collection!")

    client.close()

if __name__ == "__main__":
    asyncio.run(main())

