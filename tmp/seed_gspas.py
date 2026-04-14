
import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from bson import ObjectId
from datetime import datetime
import os

MONGO_URL = "mongodb://localhost:27017"
DB_NAME = "Manufacturing_ERP_Training"

async def seed():
    client = AsyncIOMotorClient(MONGO_URL)
    db = client[DB_NAME]

    # 1. Cleanup existing placeholder GSPAS (GSPAS-2026-*)
    print("🧹 Cleaning up old placeholder GSPAS records...")
    res = await db.gspas.delete_many({"gspas_number": {"$regex": "^GSPAS-2026-"}})
    print(f"   Deleted {res.deleted_count} records.")

    # 2. Define 5 Professional GSPAS processes
    processes = [
        {
            "gspas_number": "FBB00070",
            "process_title": "Underbody Chassis Mount Rails Installation",
            "family": "Chassis",
            "status": "active",
            "version": 1,
            "is_local": False,
            "dependencies": [],
            "elements": [
                {"elem_no": "0010", "elem_text": "Position Chassis Rail LH on Mounting Jig", "eff_status": "green"},
                {"elem_no": "0020", "elem_text": "Position Chassis Rail RH on Mounting Jig", "eff_status": "green"},
                {"elem_no": "0030", "elem_text": "Verify Alignment using Laser Guide L-042", "eff_status": "green"},
                {"elem_no": "0040", "elem_text": "Apply Structural Adhesive K-901 to joint surfaces", "eff_status": "green"}
            ]
        },
        {
            "gspas_number": "FBB00075",
            "process_title": "Rear Lighting & Fog Lamp Harness Routing",
            "family": "Electrical",
            "status": "active",
            "version": 1,
            "is_local": False,
            "dependencies": ["FBB00070"], # Will resolve to ID later
            "elements": [
                {"elem_no": "0010", "elem_text": "Retrieve Harness MH-44A from storage bin", "eff_status": "green"},
                {"elem_no": "0020", "elem_text": "Route harness through Chassis Portal P3", "eff_status": "green"},
                {"elem_no": "0030", "elem_text": "Secure harness with clips at points C1-C8", "eff_status": "green"}
            ]
        },
        {
            "gspas_number": "FBB00082",
            "process_title": "Rear Centre Bumper Reinforcement Fitting",
            "family": "Body",
            "status": "active",
            "version": 1,
            "is_local": False,
            "dependencies": ["FBB00070"],
            "elements": [
                {"elem_no": "0010", "elem_text": "Align Steel reinforcement bar to chassis studs", "eff_status": "green"},
                {"elem_no": "0020", "elem_text": "Hand-start 4x M12 Hex Bolts", "eff_status": "green"},
                {"elem_no": "0030", "elem_text": "Torque bolts to 45Nm +/- 5Nm", "eff_status": "green"}
            ]
        },
        {
            "gspas_number": "FBB00085",
            "process_title": "Outer Bumper Fascia & Sensor Integration",
            "family": "Body",
            "status": "active",
            "version": 1,
            "is_local": False,
            "dependencies": ["FBB00075", "FBB00082"],
            "elements": [
                {"elem_no": "0010", "elem_text": "Connect 4x PDC sensors to harness connectors", "eff_status": "green"},
                {"elem_no": "0020", "elem_text": "Seat Bumper Fascia onto guide rails", "eff_status": "green"},
                {"elem_no": "0030", "elem_text": "Secure wheel arch screws (2x LH, 2x RH)", "eff_status": "green"}
            ]
        },
        {
            "gspas_number": "FBB00090",
            "process_title": "Final Badge Application & Brand Insignia",
            "family": "Trim",
            "status": "active",
            "version": 1,
            "is_local": False,
            "dependencies": ["FBB00085"],
            "elements": [
                {"elem_no": "0010", "elem_text": "Clean badge surface with Isopropyl Alcohol", "eff_status": "green"},
                {"elem_no": "0020", "elem_text": "Position 'DEFENDER' badge using template T-99", "eff_status": "green"},
                {"elem_no": "0030", "elem_text": "Apply pressure for 10 seconds to bond", "eff_status": "green"}
            ]
        }
    ]

    id_map = {} # gspas_number -> ObjectId

    print("🚀 Inserting 5 New GSPAS Records...")
    for p in processes:
        elements_to_insert = p.pop("elements")
        deps_to_resolve = p.pop("dependencies")
        
        p["created_at"] = datetime.utcnow()
        # Initial insert without deps
        p["dependencies"] = []
        res = await db.gspas.insert_one(p)
        gid = res.inserted_id
        id_map[p["gspas_number"]] = gid
        p["_id"] = gid
        p["dependencies_req"] = deps_to_resolve # Temporary hold

        # Insert Elements
        for i, e in enumerate(elements_to_insert):
            e["gspas_id"] = str(gid)
            e["sort_no"] = i + 1
            e["created_at"] = datetime.utcnow()
            await db.gspas_elements_v2.insert_one(e)
            
            # Simple Tools Seed
            await db.gspas_tools.insert_one({
                "gspas_id": str(gid),
                "elem_no": e["elem_no"],
                "tool_name": "DC Electric Nutrunner" if "Torque" in e["elem_text"] else "Hand Tool",
                "tool_number": "T-1022",
                "qty": 1,
                "nominal_nm": 45 if "Torque" in e["elem_text"] else 0,
                "variation": 5,
                "created_at": datetime.utcnow()
            })
            
            # Simple Parts Seed
            await db.gspas_parts.insert_one({
                "gspas_id": str(gid),
                "elem_no": e["elem_no"],
                "part_name": "Generic Fitting Component",
                "part_number": f"P-{p['gspas_number']}-0{i}",
                "qty": 1,
                "side": "C",
                "created_at": datetime.utcnow()
            })

    # 3. Resolve Dependencies
    print("🔗 Linking Dependencies...")
    for p_num, gid in id_map.items():
        # Find the original object to get dependencies_req
        # Since I modified'p' in place in the loop, I'll just check the list
        for orig in processes:
            if orig["gspas_number"] == p_num:
                resolved_deps = [str(id_map[dep]) for dep in orig["dependencies_req"] if dep in id_map]
                if resolved_deps:
                    await db.gspas.update_one({"_id": gid}, {"$set": {"dependencies": resolved_deps}})
                    print(f"   {p_num} now depends on {resolved_deps}")

    print("✅ Seeding Complete!")

if __name__ == "__main__":
    asyncio.run(seed())
