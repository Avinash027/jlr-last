
import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
import os
from dotenv import load_dotenv
import pymongo

load_dotenv()

MONGO_URL = os.getenv("MONGODB_URL", "mongodb://localhost:27017")
SOURCE_DB_NAME = "Manufacturing_ERP_Training"
TARGET_DB_NAME = "WES"

async def migrate():
    client = AsyncIOMotorClient(MONGO_URL)
    source_db = client[SOURCE_DB_NAME]
    target_db = client[TARGET_DB_NAME]

    collections = await source_db.list_collection_names()
    print(f"Found {len(collections)} collections in {SOURCE_DB_NAME}")

    for coll_name in collections:
        if coll_name.startswith('system.'):
            continue
            
        print(f"Migrating collection: {coll_name}...")
        source_coll = source_db[coll_name]
        target_coll = target_db[coll_name]

        cursor = source_coll.find({})
        count = 0
        skipped = 0
        async for doc in cursor:
            try:
                # Use replace_one with upsert=True based on _id
                await target_coll.replace_one({'_id': doc['_id']}, doc, upsert=True)
                count += 1
            except pymongo.errors.DuplicateKeyError as e:
                # If _id matches but OTHER unique index fails, just skip it (or handle if needed)
                # print(f"  ⚠ Skipped duplicate in {coll_name}: {e}")
                skipped += 1
            except Exception as e:
                print(f"  ❌ Error in {coll_name}: {e}")
        
        print(f"  ✓ Migrated {count} docs, Skipped {skipped} duplicates in {coll_name}")

    print("\n✅ Migration complete!")

if __name__ == "__main__":
    asyncio.run(migrate())
