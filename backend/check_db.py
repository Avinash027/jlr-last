import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
import pprint

async def main():
    client = AsyncIOMotorClient('mongodb://localhost:27017')
    db = client['Manufacturing_ERP_Training']
    
    print("--- 5 SAMPLE ELEMENTS ---")
    elements = await db.elements.find({}).to_list(5)
    pprint.pprint(elements)
    
    print("\n--- ELEMENTS MISSING station_number ---")
    missing = await db.elements.find({"station_number": {"$exists": False}}).to_list(10)
    if not missing:
        missing = await db.elements.find({"station_number": None}).to_list(10)
    pprint.pprint(missing)
    
    client.close()

if __name__ == "__main__":
    asyncio.run(main())

