import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from datetime import datetime

URL = "mongodb://localhost:27017"
SOURCE_DB = "Manufacturing_ERP_Training"
BACKUP_DB = "Manufacturing_ERP_Training_Backup"

async def create_backup():
    client = AsyncIOMotorClient(URL)
    src_db = client[SOURCE_DB]
    bak_db = client[BACKUP_DB]
    
    print(f"\n═══════════════════════════════════════")
    print(f"  Creating Backup: {SOURCE_DB} ➡️ {BACKUP_DB}")
    print(f"═══════════════════════════════════════\n")
    
    # 1. Get all collection names
    cols = await src_db.list_collection_names()
    print(f"Found {len(cols)} collections to back up.")
    
    for col_name in cols:
        if col_name.startswith("system."):
            continue
            
        print(f"  • Backing up {col_name}...")
        docs = await src_db[col_name].find({}).to_list(None)
        
        if docs:
            # Clear old backup for this collection first
            await bak_db[col_name].drop()
            # Insert all documents into backup collection
            await bak_db[col_name].insert_many(docs)
            print(f"    ✓ Backed up {len(docs)} documents.")
        else:
            print("    ℹ️ Collection is empty.")
            
    print(f"\n✅ Backup Complete at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    client.close()

if __name__ == "__main__":
    asyncio.run(create_backup())

