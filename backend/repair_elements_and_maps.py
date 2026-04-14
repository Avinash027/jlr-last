import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

URL = "mongodb://localhost:27017"
DB_NAME = "Manufacturing_ERP_Training"

async def main():
    client = AsyncIOMotorClient(URL)
    db = client[DB_NAME]
    
    # 1. Get all elements
    elements = await db.elements.find({}).to_list(None)
    print(f"Found {len(elements)} elements to repair.")
    
    elem_fixed = 0
    map_fixed = 0
    skipped = 0
    
    for elem in elements:
        st_num = elem.get("station_number")
        if not st_num:
            skipped += 1
            print(f"  Skipped element {elem.get('wes_number')} (no station_number)")
            continue
            
        st = await db.stations.find_one({"station_number": st_num})
        if not st:
            skipped += 1
            print(f"  Station {st_num} not found to map element {elem.get('wes_number')}")
            continue
            
        new_station_id = str(st["_id"])
        elem_id = str(elem["_id"])
        
        # Repair Element document
        if elem.get("station_id") != new_station_id:
            await db.elements.update_one(
                {"_id": elem["_id"]},
                {"$set": {"station_id": new_station_id}}
            )
            elem_fixed += 1
            print(f"  ✓ Updated Element {elem.get('wes_number')}: station_id -> {new_station_id}")
            
        # Repair Station-Element Map
        # Find map for this element number / ID
        # Maps usually have element_id or wes_number
        mapping = await db.station_element_map.find_one({"element_id": elem_id})
        if not mapping:
            # Try by wes_number
            mapping = await db.station_element_map.find_one({"wes_number": elem.get("wes_number")})
            
        if mapping:
            map_id = mapping["_id"]
            if mapping.get("station_id") != new_station_id or mapping.get("element_id") != elem_id:
                await db.station_element_map.update_one(
                    {"_id": map_id},
                    {"$set": {
                        "station_id": new_station_id,
                        "element_id": elem_id  # ensure string too
                    }}
                )
                map_fixed += 1
                print(f"  ✓ Updated Map for {elem.get('wes_number')}: station_id -> {new_station_id}")
        else:
            # Create mapping if missing?
            # Or just warn
            print(f"  ⚠️  No Map found for element {elem.get('wes_number')}")

    print(f"\nDone! Fixed {elem_fixed} elements, {map_fixed} maps. Skipped {skipped}.")
    client.close()

if __name__ == "__main__":
    asyncio.run(main())

