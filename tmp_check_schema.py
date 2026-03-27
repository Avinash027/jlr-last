import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId

async def main():
    client = AsyncIOMotorClient('mongodb://localhost:27017')
    db = client['Manufacturing_ERP_Training']
    
    # 1. Get sample video
    video = await db.videos.find_one({})
    if video and video.get("element_id"):
        elem = await db.elements.find_one({"_id": ObjectId(video["element_id"])})
        print(f"ELEMENT: {elem}")
        
    client.close()

if __name__ == '__main__':
    asyncio.run(main())
