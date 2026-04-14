import asyncio
import pandas as pd
from motor.motor_asyncio import AsyncIOMotorClient

URL = "mongodb://localhost:27017"
DB_NAME = "Manufacturing_ERP_Training"
FILE_PATH = "e:/JLR - Copy/ook.xlsx"

async def seed_apqp():
    print(f"\n---------------------------------------")
    print(f"  APQP Master Seeder - reading {FILE_PATH}")
    print(f"---------------------------------------\n")

    try:
        xl = pd.ExcelFile(FILE_PATH)
    except Exception as e:
        print(f"? Failed to load Excel file: {e}")
        return

    client = AsyncIOMotorClient(URL)
    db = client[DB_NAME]

    sheet_mapping = {
        "WES Master": "wes_master",
        "gspas Elements": "gspas_elements",
        "PFMEA": "pfmea",
        "Control Plan": "control_plan",
        "Summary": "summary"
    }

    for sheet, col_name in sheet_mapping.items():
        if sheet not in xl.sheet_names:
            print(f"??  Sheet {sheet} not found in Excel, skipping.")
            continue
            
        print(f"Processing sheet: {sheet} ?? Collection: {col_name}...")
        df = xl.parse(sheet)
        
        # Replace NaN with safe defaults based on column data type inference
        df = df.fillna("")
        
        # Convert dataframe to list of dicts
        records = df.to_dict("records")
        print(f"  -> Found {len(records)} rows to insert.")
        
        if records:
            # Drop old version of *ONLY this new collection*
            await db[col_name].drop()
            # Insert bulk
            await db[col_name].insert_many(records)
            print(f"  ? Inserted into {col_name}")
            
    # Add indexes for performance holding FKs
    print("\nAdding Indexes on FK columns...")
    await db.gspas_elements.create_index("WES_No")
    await db.pfmea.create_index("gspas_No")
    await db.control_plan.create_index("PFMEA_ID")
    await db.wes_master.create_index("Station")
    print("  ? Indexes added.")

    print(f"\n? APQP Database Seeding Complete!")
    client.close()

if __name__ == "__main__":
    asyncio.run(seed_apqp())

