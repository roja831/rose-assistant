import os
import sys
import asyncio
from dotenv import load_dotenv

load_dotenv(os.path.abspath(os.path.dirname(__file__) + '/../.env'), override=True)
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__) + '/..'))

from sqlalchemy import select
from models.database import AsyncSessionLocal, User
from api.modules.email_assistant import process_user_inbox_sync

async def run_test():
    async with AsyncSessionLocal() as db:
        user_stmt = select(User).limit(1)
        user = (await db.execute(user_stmt)).scalar_one_or_none()
        if not user:
            print("No user found in database.")
            return
        print(f"Testing sync for user: {user.email} (ID: {user.id})")
        logs = await process_user_inbox_sync(user.id, db, limit=5)
        print(f"Synced {len(logs)} emails!")
        for l in logs:
            print(f"- From: {l['sender']}")
            print(f"  Subject: {l['subject']}")
            print(f"  Category: {l['category']} | Status: {l['status']}")
            print(f"  AI Summary: {l['action_summary']}")
            print()

asyncio.run(run_test())
