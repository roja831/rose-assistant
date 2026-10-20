import asyncio
import os
import sys
from dotenv import load_dotenv

sys.path.append(os.getcwd())
load_dotenv()

from shopping.models import SearchFilters
from shopping.service import get_shopping_service

async def main():
    service = get_shopping_service()
    filters = SearchFilters(query='black shoes', limit=60)
    res = await service.search(filters)
    import json
    print(json.dumps(res, indent=2))

if __name__ == '__main__':
    asyncio.run(main())
