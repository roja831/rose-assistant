import requests
import json

def trigger():
    data = {
        "app": "gmail",
        "title": "nptel course update",
        "text": "Your new assignment for nptel is here",
        "sender": "nptel-admin"
    }
    # User token or we can just bypass auth by using a direct DB call
    # But hitting the API needs a token. So let's write a python script that just imports the engine directly!
    
import asyncio
from core.proactive.rule_engine import get_rule_engine

async def test_engine():
    engine = get_rule_engine()
    rules = engine.get_rules_for_notification('8ca08b80-dbde-43d9-b696-c4602e8202b2', 'gmail')
    print("Rules found:", [r.id for r in rules])
    for r in rules:
        print("Checking rule:", r.id, "keyword:", r.trigger_keyword)
        match = engine.check_keyword_match(r, "nptel course", "update")
        print("Match?", match)

if __name__ == "__main__":
    asyncio.run(test_engine())
