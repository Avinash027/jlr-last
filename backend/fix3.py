import re

with open('gemini.py', 'r', encoding='utf-8') as f:
    text = f.read()

# Fix erp_get_assigned_gspas
text = text.replace(
    '        g = await db.gspas.find_one({"_id": ObjectId(gid)}) if ObjectId.is_valid(gid) else None\n        if g:\n            results.append({',
    '''        g = await db.gspas.find_one({"_id": ObjectId(gid)}) if ObjectId.is_valid(gid) else None
        if not g and ObjectId.is_valid(gid):
            g = await db.process_sheets.find_one({"_id": ObjectId(gid)})
        if not g and ObjectId.is_valid(gid):
            g = await db.process_sheet.find_one({"_id": ObjectId(gid)})
            
        if g:
            results.append({'''
)

with open('gemini.py', 'w', encoding='utf-8') as f:
    f.write(text)

print('Fixed gemini.py replacing erp_get_assigned_gspas logic')
