import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

URL = "mongodb://localhost:27017"
DB_NAME = "Manufacturing_ERP_Training"

async def main():
    client = AsyncIOMotorClient(URL)
    db = client[DB_NAME]
    
    records = await db.control_plan.find({}).limit(5).to_list(None)
    print("\nSample Control Plans:")
    for r in records:
        print(f"  CP_ID: {r.get('CP_ID')} | Characteristic: {r.get('Characteristic')} | Reaction: {r.get('Reaction')}")
        
    client.close()

if __name__ == "__main__":
    asyncio.run(main())

