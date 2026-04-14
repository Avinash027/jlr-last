import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

async def main():
    client = AsyncIOMotorClient('mongodb://localhost:27017')
    db = client['Manufacturing_ERP_Training']
    
    # Check elements missing station_number but having gspas_id
    skipped_with_gspas = await db.elements.find({
        "station_number": {"$in": [None, ""]},
        "gspas_id": {"$ne": None}
    }).to_list(100)
    
    print(f"Elements missing station_number but having gspas: {len(skipped_with_gspas)}")
    for s in skipped_with_gspas:
        print(f"  ID: {s['_id']} | WES: {s.get('wes_number')} | gspas: {s.get('gspas_id')}")
        
    client.close()

if __name__ == '__main__':
    asyncio.run(main())

