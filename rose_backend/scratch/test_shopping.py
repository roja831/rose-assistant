import asyncio
import os
import sys
from dotenv import load_dotenv

# Ensure backend root is in PYTHONPATH
sys.path.append(os.getcwd())
load_dotenv()

from shopping.models import SearchFilters
from shopping.service import get_shopping_service

async def main():
    service = get_shopping_service()
    filters = SearchFilters(query='shoes', limit=10)
    res = await service.search(filters)
    print("COUNT:", res["count"])
    for r in res["results"]:
        print(f" - {r['title']} | {r['price']} | {r['image_url']}")

if __name__ == '__main__':
    asyncio.run(main())
