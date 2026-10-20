import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
import urllib.request
import urllib.error
import json
from datetime import datetime, timedelta
from jose import jwt
from models.database import AsyncSessionLocal, User

from sqlalchemy import select

SECRET_KEY = "rose-super-secret-key-change-in-production-please"
ALGORITHM = "HS256"

def create_token(user_id: str) -> str:
    exp = datetime.utcnow() + timedelta(minutes=60)
    return jwt.encode({"sub": user_id, "exp": exp}, SECRET_KEY, algorithm=ALGORITHM)

async def main():
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(User))
        user = result.scalars().first()
        if not user:
            print("No user found in database!")
            return
        
        token = create_token(user.id)
        
    url = "http://localhost:8000/api/modules/expenses/summary"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json"
        }
    )
    
    print("Testing GET /api/modules/expenses/summary...")
    try:
        with urllib.request.urlopen(req) as response:
            print(f"Status: {response.status}")
            print(f"Body: {response.read().decode('utf-8')}")
    except urllib.error.HTTPError as e:
        print(f"HTTP Error {e.code}: {e.read().decode('utf-8')}")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    asyncio.run(main())
