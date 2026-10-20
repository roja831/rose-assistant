import httpx
import asyncio
import os
from dotenv import load_dotenv

load_dotenv(".env")

async def main():
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        print("No keys found")
        return
    
    async with httpx.AsyncClient() as client:
        resp = await client.get("https://api.groq.com/openai/v1/models", headers={"Authorization": f"Bearer {key}"})
        if resp.status_code == 200:
            for model in resp.json().get("data", []):
                print(model.get("id"))
        else:
            print("Failed:", resp.status_code, resp.text)

if __name__ == "__main__":
    asyncio.run(main())
