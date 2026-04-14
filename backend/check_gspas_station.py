import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

URL = "mongodb://localhost:27017"
DB_NAME = "Manufacturing_ERP_Training"

async def main():
    client = AsyncIOMotorClient(URL)
    db = client[DB_NAME]
    
    # Check what Station structure looks like inside gspas_elements
    sample = await db.gspas_elements.find_one({"Station": "ST-001"})
    print("\nSample element for ST-001:")
    print(sample)
    
    # Check for another random station from excel
    other_stations = await db.gspas_elements.distinct("Station")
    print(f"\nDistinct Stations listed in elements ({len(other_stations)}):")
    print(other_stations[:10])
    
    client.close()

if __name__ == "__main__":
    asyncio.run(main())

