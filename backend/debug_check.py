import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

async def check():
    client = AsyncIOMotorClient('mongodb://localhost:27017')
    db = client['Manufacturing_ERP_Training']

    # 1. Check operator1 user record
    u = await db.users.find_one({'username': 'operator1'})
    uid = str(u['_id'])
    print("=== operator1 USER RECORD ===")
    print("  _id:", uid)
    print("  is_operator:", u.get('is_operator', 'MISSING'))
    print("  role:", u.get('role'))

    # 2. Check assignments for operator1
    assignments = await db.operator_assignments.find({'operator_user_id': uid}).to_list(20)
    print("\n=== ASSIGNMENTS for operator1 ===")
    print("  Count:", len(assignments))
    for a in assignments:
        print("  station_id=%s | qps=%s | deadline=%s" % (
            a.get('station_id'), a.get('qps_id'), a.get('deadline')))

    # 3. Check stations
    print("\n=== STATIONS sample (first 3 _id values) ===")
    stations = await db.stations.find({}).limit(3).to_list(3)
    for s in stations:
        print("  _id=%s | num=%s" % (str(s['_id']), s.get('station_number')))

    # 4. Total assignments in collection
    total = await db.operator_assignments.count_documents({})
    print("\n=== Total operator_assignments docs:", total)

    # 5. What does the login endpoint return? Check auth/session logic
    # Check what fields are stored in sessions
    sess = await db.sessions.find_one({'username': 'operator1'})
    if sess:
        print("\n=== SESSION for operator1 ===")
        print("  keys:", list(sess.keys()))
        print("  is_operator in session:", sess.get('is_operator', 'NOT PRESENT'))
    else:
        print("\n=== NO SESSION found for operator1 ===")

    # 6. Check what fields /erp/stations returns (look at the endpoint)
    # Check if station_id in assignment MATCHES _id in stations
    if assignments:
        a_sid = assignments[0].get('station_id')
        matched = await db.stations.find_one({'_id': __import__('bson').ObjectId(a_sid)}) if a_sid else None
        print("\n=== Assignment station_id match test ===")
        print("  assignment station_id:", a_sid)
        print("  found station:", matched.get('station_number') if matched else "NOT FOUND")

    client.close()

asyncio.run(check())

