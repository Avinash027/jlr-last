import re

with open("gemini.py", "r", encoding="utf-8") as f:
    text = f.read()

# 1. Add new route /erp/stations/{station_id}/gspas
new_route = """
@app.get("/erp/stations/{station_id}/gspas")
async def erp_get_station_gspas(station_id: str, current_user: dict = Depends(get_current_user)):
    from database import get_database
    db = get_database()
    # Find active maps for this station, regardless of operator
    maps = await db.gspas_station_map.find({
        "station_id": station_id,
        "status": {"$ne": "archived"}
    }).to_list(100)
    
    results = []
    # Use a set to avoid duplicate gspas_ids if assigned to multiple operators
    seen = set()
    for m in maps:
        gid = m.get("gspas_id")
        if not gid or gid in seen:
            continue
        seen.add(gid)
        
        g = await db.gspas.find_one({"_id": ObjectId(gid)}) if ObjectId.is_valid(gid) else None
        if not g and ObjectId.is_valid(gid):
            g = await db.process_sheets.find_one({"_id": ObjectId(gid)})
        if not g and ObjectId.is_valid(gid):
            g = await db.process_sheet.find_one({"_id": ObjectId(gid)})
            
        if g:
            results.append({
                "gspas_id": str(g["_id"]),
                "gspas_number": g.get("gspas_number", "-"),
                "process_title": g.get("process_title", "-"),
                "version": m.get("version", 1),
                "map_id": str(m["_id"])
            })
    return results

"""

if "erp_get_station_gspas" not in text:
    target_idx = text.find('@app.get("/erp/stations/{station_id}/operators/{operator_id}/gspas")')
    text = text[:target_idx] + new_route + text[target_idx:]

# 2. Add gspas_fmea, causes, cp, reaction to get_video_full
full_route_target = '    steps = await get_video_steps_collection().find({"video_id": video["_id"]}).sort("step_number", 1).to_list(1000)\n'
full_route_addition = """    
    # Enrichment: Find gspas linkage and fetch full APQP data
    fmea_records, causes_records, cp_records, reaction_records = [], [], [], []
    gid = elem.get("gspas_id") if elem else ""
    if not gid and steps:
        gid = steps[0].get("gspas_id", "")
    
    if gid:
        from database import get_database
        db = get_database()
        fmea_records = await db.gspas_fmea.find({"gspas_id": gid}).to_list(1000)
        causes_records = await db.gspas_fmea_causes.find({"gspas_id": gid}).to_list(1000)
        cp_records = await db.gspas_control_plan.find({"gspas_id": gid}).to_list(1000)
        reaction_records = await db.gspas_reaction_plan.find({"gspas_id": gid}).to_list(1000)

"""

if "fmea_records, causes_records" not in text:
    text = text.replace(full_route_target, full_route_target + full_route_addition)
    
    # Also inject the fields into the return object
    return_target = '"steps": [serialize_doc(s) for s in steps],'
    return_addition = '"steps": [serialize_doc(s) for s in steps],\n        "fmea": [serialize_doc(f) for f in fmea_records], "causes": [serialize_doc(c) for c in causes_records], "cp": [serialize_doc(c) for c in cp_records], "reactions": [serialize_doc(r) for r in reaction_records],'
    text = text.replace(return_target, return_addition)

# 3. Auto-allot QPS in process_video
process_video_target = 'for e in _elems:\n'
process_video_addition = """# Auto-allocate QPS if unassigned or explicitly requested
                if gspas_id and station_id and qps_id and ObjectId.is_valid(gspas_id):
                    # Find map
                    m = await _db.gspas_station_map.find_one({"gspas_id": gspas_id, "station_id": station_id})
                    if m and m.get("operator_id") != operator["_id"]:
                        await _db.gspas_station_map.update_one({"_id": m["_id"]}, {"$set": {"operator_id": str(operator["_id"])}})
                
                """
if "Auto-allocate QPS if unassigned" not in text:
    text = text.replace(process_video_target, process_video_addition + process_video_target)

with open("gemini.py", "w", encoding="utf-8") as f:
    f.write(text)

print("Backend modifications applied.")
