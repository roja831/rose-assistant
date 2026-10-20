import asyncio
from core.extractor.proactive_extractor import parse_proactive_command

async def test():
    tests = [
        'send my live location to my brother on WhatsApp with emergency message',
        'watch my emails and call me when NBTL email arrives',
        'send my location to my brother on WhatsApp',
    ]
    for t in tests:
        result = await parse_proactive_command(t)
        print(f'Text: {t}')
        print(f'  Intent: {result.get("intent_type")}, Action: {result.get("action", {}).get("type")}, Contact: {result.get("action", {}).get("contact")}')
        print()

asyncio.run(test())
