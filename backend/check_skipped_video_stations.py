import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

async def main():
    client = AsyncIOMotorClient('mongodb://localhost:27017')
    db = client['Manufacturing_ERP_Training']
    
    # Check videos with these WES numbers
    wes_numbers = [
        "WES-20260225-8594DB42", "WES-20260225-45D084AD", "WES-20260225-AC7E83E3",
        "WES-20260225-251EA26A", "WES-20260225-A92E2A94", "WES-20260226-7D93A649",
        "WES-20260226-5734C5A2", "WES-20260226-70FAFDC7", "WES-20260226-12E91F70",
        "WES-20260226-109691BF", "WES-20260226-0A314A31", "WES-20260226-B97E9452",
        "WES-20260226-BA46C022", "WES-20260226-6F8518DA", "WES-20260226-02A5C5C1"
    ]
    
    videos = await db.videos.find({"wes_number": {"$in": wes_numbers}}).to_list(100)
    print(f"Videos found: {len(videos)}")
    for v in videos:
        print(f"  WES: {v.get('wes_number')} | Station ID: {v.get('station_id')} | QPS: {v.get('qps_id')}")
        
    client.close()

if __name__ == '__main__':
    asyncio.run(main())

