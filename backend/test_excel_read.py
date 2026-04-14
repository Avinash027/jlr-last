import pandas as pd

try:
    xl = pd.ExcelFile("ook.xlsx")
    print("Sheets found:", xl.sheet_names)
    
    for sheet in xl.sheet_names:
        df = xl.parse(sheet)
        print(f"\n--- {sheet} ---")
        print("Columns:", list(df.columns))
        print("Rows:", len(df))
        
except Exception as e:
    print(f"Error reading Excel: {e}")

