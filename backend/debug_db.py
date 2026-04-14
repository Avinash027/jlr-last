import asyncio
import json
from database import get_database
from bson import ObjectId
from datetime import datetime

class JSONEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, ObjectId):
            return str(obj)
        if isinstance(obj, datetime):
            return obj.isoformat()
        return super().default(obj)

async def check():
    db = get_database()
    w = await db.videos.find_one({})
    
    res = {
        "video_wes": w,
    }
    with open("db_wes_dump.json", "w") as f:
        json.dump(res, f, cls=JSONEncoder, indent=2)
    print("DONE_WES_DUMP")

if __name__ == "__main__":
    asyncio.run(check())

