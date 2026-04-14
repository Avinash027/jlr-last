import re

with open('gemini.py', 'r', encoding='utf-8') as f:
    text = f.read()

# Fix erp_pending_approvals finding
text = text.replace(
    '        gspas = await db.gspas.find_one({"_id": ObjectId(m["gspas_id"])}) if ObjectId.is_valid(m.get("gspas_id","")) else None',
    '''        gspas = await db.gspas.find_one({"_id": ObjectId(m["gspas_id"])}) if ObjectId.is_valid(m.get("gspas_id","")) else None
        if not gspas and ObjectId.is_valid(m.get("gspas_id","")):
            gspas = await db.process_sheets.find_one({"_id": ObjectId(m["gspas_id"])})
        if not gspas and ObjectId.is_valid(m.get("gspas_id","")):
            gspas = await db.process_sheet.find_one({"_id": ObjectId(m["gspas_id"])})'''
)

with open('gemini.py', 'w', encoding='utf-8') as f:
    f.write(text)

print('Fixed gemini.py replacing exact strings. You can ignore any python errors if it completed.')
