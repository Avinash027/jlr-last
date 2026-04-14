import os

target_file = r"e:\JLR - Copy\backend\main.py"
with open(target_file, "r", encoding="utf-8", errors="ignore") as f:
    lines = f.readlines()

new_lines = []
found = False
for i, line in enumerate(lines):
    if 'stations_col = get_stations_collection()' in line and not found:
        # Check if it's the one in process_video
        # Looking for the context
        if i > 0 and 'Only creators can process videos' in lines[i-10:i]:
            new_lines.append('      # Ensure station and qps are valid/created\n')
            new_lines.append('      # HACK: Sanitize qps_id in case frontend sends full label (e.g. QPS-01-01 - Operator 1)\n')
            new_lines.append('      if " - " in qps_id:\n')
            new_lines.append('          qps_id = qps_id.split(" - ")[0].strip()\n')
            new_lines.append('      elif " — " in qps_id:\n')
            new_lines.append('          qps_id = qps_id.split(" — ")[0].strip()\n')
            new_lines.append('\n')
            new_lines.append(line)
            found = True
            continue
    
    if '"name": f"Operator {qps_id}"' in line:
        line = line.replace('"name": f"Operator {qps_id}"', '"name": qps_id if qps_id.startswith("Operator") else f"Operator {qps_id}"')
    
    new_lines.append(line)

with open(target_file, "w", encoding="utf-8") as f:
    f.writelines(new_lines)

print("Modification complete.")
