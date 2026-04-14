import re

with open('gemini.py', 'r', encoding='utf-8') as f:
    text = f.read()

# Fix erp_assign_gspas finding
text = text.replace(
    'gspas = await db.gspas.find_one({"_id": ObjectId(body.gspas_id)})\n    if not gspas: raise HTTPException(status_code=404, detail="gspas not found")',
    '''gspas = await db.gspas.find_one({"_id": ObjectId(body.gspas_id)})
    if not gspas:
        gspas = await db.process_sheets.find_one({"_id": ObjectId(body.gspas_id)})
    if not gspas:
        gspas = await db.process_sheet.find_one({"_id": ObjectId(body.gspas_id)})
    if not gspas: raise HTTPException(status_code=404, detail="gspas not found")'''
)

with open('gemini.py', 'w', encoding='utf-8') as f:
    f.write(text)

print('Fixed gemini.py replacing exact strings. You can ignore any python errors if it completed.')
