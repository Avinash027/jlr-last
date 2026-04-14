import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from datetime import datetime

URL = "mongodb://localhost:27017"
SOURCE_DB = "Manufacturing_ERP_Training"
BACKUP_DB = "Manufacturing_ERP_Training_Backup"

async def restore_from_backup():
    print(f"\n⚠️  WARNING: This will overwite your current database '{SOURCE_DB}'!")
    print("Press Ctrl+C immediately to cancel if not intended.")
    await asyncio.sleep(2) # Brief safety pause
    
    client = AsyncIOMotorClient(URL)
    src_db = client[SOURCE_DB]
    bak_db = client[BACKUP_DB]
    
    print(f"\n═══════════════════════════════════════")
    print(f"  Restoring: {BACKUP_DB} ➡️ {SOURCE_DB}")
    print(f"═══════════════════════════════════════\n")
    
    cols = await bak_db.list_collection_names()
    print(f"Found {len(cols)} collections in backup to restore.")
    
    for col_name in cols:
        if col_name.startswith("system."):
            continue
            
        print(f"  • Restoring {col_name}...")
        docs = await bak_db[col_name].find({}).to_list(None)
        
        if docs:
            # Drop current/broken collection
            await src_db[col_name].drop()
            # Restore from backup docs
            await src_db[col_name].insert_many(docs)
            print(f"    ✓ Restored {len(docs)} documents.")
        else:
            print("    ℹ️ Backup collection is empty, skipping empty override.")

    print(f"\n✅ Restore Complete at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    client.close()

if __name__ == "__main__":
    asyncio.run(restore_from_backup())

