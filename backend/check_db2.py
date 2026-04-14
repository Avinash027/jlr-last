import asyncio, pprint
from database import get_database

async def main():
    db = get_database()
    st = await db.stations.find_one({'station_code': 'L1-ST-001'})
    print('Station:', st)
    if st:
        sid = str(st['_id'])
        ops = await db.operators.find({'working_station_ids': sid}).to_list(100)
        print('Ops working_station_ids match:', ops)
        ops2 = await db.operators.find({"station_id": sid}).to_list(100)
        print('Ops station_id match:', ops2)

asyncio.run(main())

