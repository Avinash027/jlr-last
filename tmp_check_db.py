
import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
import os

async def check():
    client = AsyncIOMotorClient("mongodb://localhost:27017")
    db = client.Manufacturing_ERP_Training
    lines = await db.lines.find().to_list(100)
    print("LINES FOUND:")
    for l in lines:
        print(f"  {l.get('line_code')} -> {l.get('name')}")

if __name__ == "__main__":
    asyncio.run(check())
