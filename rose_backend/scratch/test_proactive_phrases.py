import sys, os
sys.path.insert(0, os.path.abspath("."))
import asyncio
from core.extractor.proactive_extractor import parse_proactive_command

test_phrases = [
    'call Amma',
    'call Donna',
    'call Amma in WhatsApp',
    'WhatsApp call Amma',
    'WhatsApp call Donna',
    'send voice message in WhatsApp to Amma saying I will call right now',
    'send voice message in WhatsApp as I will call Amma right now to Amma in WhatsApp',
    'call me now',
    'call me in two minutes',
    'call me in 5 minutes',
]

async def test():
    for p in test_phrases:
        res = await parse_proactive_command(p)
        print(f"Query: '{p}'")
        print(f"  is_proactive: {res.get('is_proactive')} | intent_type: {res.get('intent_type')} | action: {res.get('action')}")

if __name__ == '__main__':
    asyncio.run(test())
