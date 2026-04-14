import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

URL = "mongodb://localhost:27017"
DB_NAME = "Manufacturing_ERP_Training"

async def main():
    client = AsyncIOMotorClient(URL)
    db = client[DB_NAME]
    
    # Check WES numbers in wes_master
    wes_list = await db.wes_master.find({}).limit(10).to_list(None)
    print("\nSample WES in wes_master:")
    for w in wes_list:
        print(f"  WES_No: {w.get('WES_No')} | Station: {w.get('Station')} | QPS: {w.get('QPS_No')}")
        
    # Check standard Video WES numbers
    videos = await db.videos.find({}).limit(10).to_list(None)
    print("\nSample WES in standard videos:")
    for v in videos:
        print(f"  wes_number: {v.get('wes_number')} | description: {v.get('description')}")
        
    client.close()

if __name__ == "__main__":
    asyncio.run(main())

