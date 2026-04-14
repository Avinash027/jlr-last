import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

LOCAL_URL = "mongodb://localhost:27017"
ATLAS_URL = "mongodb+srv://avinash106shinde_db_user:lVdmgTHL8hQeiYXU@cluster0.9uhcbta.mongodb.net/?retryWrites=true&w=majority&appName=Cluster0"
DB_NAME = "Manufacturing_ERP_Training"

async def migrate_data():
    print("⏳ Connecting to Local MongoDB...")
    local_client = AsyncIOMotorClient(LOCAL_URL)
    local_db = local_client[DB_NAME]
    
    print("⏳ Connecting to Cloud (Atlas) MongoDB...")
    atlas_client = AsyncIOMotorClient(ATLAS_URL)
    atlas_db = atlas_client[DB_NAME]
    
    collections = await local_db.list_collection_names()
    print(f"📦 Found {len(collections)} collections to migrate.")
    
    for col_name in collections:
        if col_name.startswith("system."):
            continue
            
        docs = await local_db[col_name].find({}).to_list(None)
        if docs:
            print(f"  • Pushing {len(docs)} documents to cloud collection: {col_name}...")
            # Drop the cloud collection first to start clean, then insert all
            await atlas_db[col_name].drop()
            await atlas_db[col_name].insert_many(docs)
            print(f"    ✅ Done: {col_name}")
        else:
            print(f"  • Skipping empty local collection: {col_name}")

    print("\n🚀 Migration completely successfully! Cloud DB is fully populated.")
    local_client.close()
    atlas_client.close()

if __name__ == "__main__":
    asyncio.run(migrate_data())
