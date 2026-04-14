import asyncio
from database import get_database

async def main():
    db = get_database()
    st = await db.stations.find_one({'station_code': 'L1-ST-001'})
    if st:
        sid = str(st['_id'])
        asgns = await db.operator_assignments.find({'station_id': sid}).to_list(100)
        print('Operator Assignments for station:', len(asgns))
        
        # also print where they might be stored
        all_ops = await db.operators.find().to_list(1)
        print("One operator:", all_ops[0] if all_ops else None)

asyncio.run(main())

