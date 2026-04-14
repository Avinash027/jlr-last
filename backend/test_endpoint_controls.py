import asyncio
import httpx

async def main():
    # Test the live FastAPI endpoint for a sample pfmea_id
    pfmea_id = "FM-ST-001-100-1"
    url = f"http://localhost:8005/apqp/controls/{pfmea_id}"
    
    print(f"Testing GET {url} ...")
    async with httpx.AsyncClient() as client:
        try:
            resp = await client.get(url)
            print(f"Status: {resp.status_code}")
            if resp.status_code == 200:
                print(f"Items found: {len(resp.json())}")
                if resp.json():
                    print("Sample Control Item:", resp.json()[0])
            else:
                print(f"Error output: {resp.text}")
        except Exception as e:
            print("Failed connection:", e)

if __name__ == "__main__":
    asyncio.run(main())

