import asyncio
import sys
sys.path.append(r'b:\Rose Final 2026\rose_backend')
from models.database import AsyncSessionLocal, Task
from sqlalchemy import select

async def main():
    async with AsyncSessionLocal() as db:
        res = await db.execute(select(Task))
        tasks = res.scalars().all()
        print(f"Total tasks in DB: {len(tasks)}")
        for t in tasks:
            print(f"- {t.title}")

if __name__ == "__main__":
    asyncio.run(main())
