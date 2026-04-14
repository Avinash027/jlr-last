import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
import os
from dotenv import load_dotenv
import re

load_dotenv()

async def search_all():
    client = AsyncIOMotorClient(os.getenv("MONGODB_URL", "mongodb://localhost:27017"))
    db = client[os.getenv("DB_NAME", "Manufacturing_ERP_Training")]
    
    target = re.compile(r"st[ \-]*001", re.IGNORECASE)
    cols = await db.list_collection_names()
    
    for cname in cols:
        try:
            # Broader scan on any STRING field if possible? 
            # For now just key fields
            docs = await db[cname].find().to_list(1000)
            for d in docs:
                txt = str(d).lower()
                if "st 001" in txt or "st-001" in txt or "st001" in txt:
                    print(f"Match in {cname}: {d}")
        except: pass

if __name__ == "__main__":
    asyncio.run(search_all())

