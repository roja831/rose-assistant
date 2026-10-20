import asyncio
import os

# Set dummy env vars
os.environ["ROSE_SECRET_KEY"] = "dummy"

from core.extractor.proactive_extractor import parse_proactive_command, generate_proactive_response_text

async def test_proactive():
    user_text = "when an email containing nptel arrives please call me"
    print(f"Testing: {user_text}")
    res = await parse_proactive_command(user_text)
    print("EXTRACTED INTENT:")
    print(res)
    
    if res:
        msg = await generate_proactive_response_text(res)
        print("\nRESPONSE MESSAGE:")
        print(msg)

if __name__ == "__main__":
    asyncio.run(test_proactive())
