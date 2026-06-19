import asyncio
from backend.database import get_database
from bson import ObjectId

async def main():
    db = get_database()
    print('operator_assignments count', await db.operator_assignments.count_documents({}))
    print('--- assignments for station_number L1-ST-001 ---')
    for a in await db.operator_assignments.find({'station_number': 'L1-ST-001'}).to_list(50):
        print(a)
    print('--- operators with qps 01-01 ---')
    for o in await db.operators.find({'qps_id': {'$regex': '01-01'}}).to_list(50):
        print(o)
    print('--- users with qps 01-01 ---')
    for u in await db.users.find({'qps_id': {'$regex': '01-01'}}).to_list(50):
        print(u)
    st = await db.stations.find_one({'station_code': 'L1-ST-001'})
    print('station', st)
    if st:
        for m in await db.gspas_station_map.find({'station_id': str(st['_id']), 'status': 'active'}).to_list(100):
            print('map', m)

if __name__ == '__main__':
    asyncio.run(main())
