import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

async def main():
    client = AsyncIOMotorClient('mongodb://localhost:27017')
    db = client['Manufacturing_ERP_Training']
    
    # Check elements with missing station_number
    skipped = await db.elements.find({"station_number": {"$in": [None, ""]}}).to_list(100)
    print(f"Elements missing station_number: {len(skipped)}")
    for s in skipped:
        print(f"  ID: {s['_id']} | WES: {s.get('wes_number')} | gspas: {s.get('gspas_id')}")
        
    client.close()

if __name__ == '__main__':
    asyncio.run(main())

