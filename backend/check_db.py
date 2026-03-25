import asyncio, pprint
from database import get_database

async def main():
    db = get_database()
    print("--- 1 Operator ---")
    op = await db.operators.find_one()
    pprint.pprint(op)
    
    print("--- 1 Operator Assignment ---")
    asgn = await db.operator_assignments.find_one()
    pprint.pprint(asgn)

    print("--- Count of operators with working_station_ids ---")
    cnt = await db.operators.count_documents({"working_station_ids": {"$exists": True, "$ne": []}})
    print(cnt)

asyncio.run(main())
