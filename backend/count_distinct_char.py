import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

URL = "mongodb://localhost:27017"
DB_NAME = "Manufacturing_ERP_Training"

async def main():
    client = AsyncIOMotorClient(URL)
    db = client[DB_NAME]
    
    distinct_char = await db.control_plan.distinct("Characteristic")
    print(f"\nTotal Unique Characteristics: {len(distinct_char)}")
    print("\nSample Characteristics:")
    for c in distinct_char[:10]:
        print(f"  - {c}")
        
    client.close()

if __name__ == "__main__":
    asyncio.run(main())

