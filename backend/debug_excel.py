import pandas as pd
import openpyxl

try:
    path = r"e:\JLR - Copy\ook.xlsx"
    xl = pd.ExcelFile(path)
    print("Sheets found:", xl.sheet_names)
    
    for sheet in xl.sheet_names:
        df = xl.parse(sheet, nrows=5)
        print(f"\n--- {sheet} ---")
        print("Columns:", list(df.columns))
        print("First row:", df.iloc[0].to_dict() if not df.empty else "Empty")
        
except Exception as e:
    print(f"Error reading Excel: {e}")

