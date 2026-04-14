import os
import asyncio
import json
from dotenv import load_dotenv
import google.generativeai as genai
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv()
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))

async def main():
    client = AsyncIOMotorClient("mongodb://localhost:27017")
    db = client["Manufacturing_ERP_Training"]
    
    chars = await db.control_plan.distinct("Characteristic")
    print(f"Total Unique Characteristics: {len(chars)}")
    if not chars: return

    prompt = f"""
    You are a Manufacturing Quality Supervisor in an automotive assembly plant (JLR).
    Generate a precise, action-oriented, and realistic REACTION PLAN for an operator to execute 
    if a control plan check fails for the following Characteristic items.

    REACTION PLANS MUST DESCRIBE WHAT TO DO (e.g., 'Stop line, notify inspector, hold batch', 
    'Segregate non-conforming part and replace fastener'). Keep it under 15 words.

    LIST:
    {json.dumps(chars, indent=2)}

    Output must be a strictly valid JSON object:
    {{
       "Characteristic Name": "Reaction plan text sentence..."
    }}
    Do NOT warp output in markdown, simply pure JSON.
    """

    model = genai.GenerativeModel("gemini-2.5-flash")
    resp = model.generate_content(prompt)
    
    try:
        clean_text = resp.text.replace("```json", "").replace("```", "").strip()
        reactions_map = json.loads(clean_text)
        print("Generated reactions for some:", list(reactions_map.keys())[:3])
        
        for c, reaction_plan in reactions_map.items():
            result = await db.control_plan.update_many(
                {"Characteristic": c},
                {"$set": {"Reaction": reaction_plan}}
            )
            print(f"UPDATED: '{c}' -> {result.modified_count} items")
            
    except Exception as e:
        print("Error parsing Gemini JSON output:", e)
        print("Raw was:", resp.text)

    client.close()

if __name__ == "__main__":
    asyncio.run(main())

