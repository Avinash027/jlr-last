import asyncio
from database import get_database, get_stations_collection, get_operators_collection

async def test():
    stations_col = get_stations_collection()
    ops_col = get_operators_collection()
    stations = await stations_col.find({}).sort("station_code", 1).to_list(length=5)
    print(f"Found {len(stations)} stations (showing first 5)")
    for st in stations:
        sid = str(st["_id"])
        sc = st.get("station_code", "?")
        sn = st.get("name", st.get("station_name", ""))
        ops = await ops_col.find({"station_id": sid}).sort("qps_id", 1).to_list(length=10)
        qps_list = []
        for o in ops:
            qps_list.append({"qps_id": o.get("qps_id", ""), "operator_name": o.get("operator_name", o.get("name", ""))})
        print(f"  {sc} - {sn} | {len(ops)} operators | qps: {qps_list}")

asyncio.get_event_loop().run_until_complete(test())
