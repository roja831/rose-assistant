"""Live check: what do the real stores return right now?

The unit tests pin the LOGIC with fixtures, so they keep passing when a store
changes its markup. This script is the other half: it exercises the real network
providers end to end, which is how a store changing its page layout is noticed.

    python check_shopping_live.py "washing powder"
    python check_shopping_live.py "nike shoes" "surf excel"
    python check_shopping_live.py --ident "Nike Men's Revolution 7 Running Shoes"

Needs ROSE_SEARXNG_URL to point at a working SearXNG instance (it is the
discovery backend for the store providers).
"""
import asyncio
import json
import sys

sys.path.insert(0, ".")

from loguru import logger                      # noqa: E402

logger.remove()                                # quiet: we print our own report
logger.add(sys.stderr, level="WARNING")

from shopping.models import SearchFilters          # noqa: E402
from shopping.normalizer import parse_identity     # noqa: E402
from shopping.service import get_shopping_service  # noqa: E402

RS = "Rs"   # ASCII on purpose: the Windows console is cp1252 and cannot print ₹


def money(value) -> str:
    return f"{RS}{value:,.0f}" if value else "no price"


def show(payload: dict) -> None:
    print(f"\nquery={payload['query']!r}  found={payload['total_found']}  "
          f"shown={payload['count']}  web_fallback={payload['used_web_fallback']}")
    print(f"stores searched : {payload['stores_searched']}")
    print(f"stores with hits: {payload['stores_with_results']}\n")
    for row in payload["results"]:
        rating = f"{row['rating']}*" if row["rating"] else "-"
        reviews = f"({row['review_count']:,})" if row["review_count"] else ""
        img = "IMG" if row["image_url"] else "---"
        print(f"  [{img}] {row['store']:<14} {money(row['price']):<12} "
              f"{rating:<6}{reviews:<11} {row['title'][:54]}")
    print()
    for group in payload["comparisons"]:
        print(f"  GROUP  {group['title'][:58]}")
        print(f"         spread={money(group['price_spread'])} "
              f"stores={group['store_count']}")
        for offer in group["offers"]:
            print(f"           {offer['store']:<14} {money(offer['price'])}")
        if group["cheapest"]:
            print(f"         cheapest   : {group['cheapest']['store']} "
                  f"{money(group['cheapest']['price'])}")
        if group["best_rated"]:
            print(f"         best rated : {group['best_rated']['store']} "
                  f"{group['best_rated']['rating']}*")
    print()


async def main() -> None:
    for query in sys.argv[1:] or ["washing powder"]:
        first = await get_shopping_service().search(
            SearchFilters(query=query, sort="recommended", limit=12)
        )
        print(f"===== {query!r} sort=recommended =====")
        show(first)
        second = await get_shopping_service().search(
            SearchFilters(query=query, sort="price_low", limit=12)
        )
        print(f"===== {query!r} sort=price_low =====")
        show(second)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--ident":
        for title in sys.argv[2:]:
            print(title, "->", json.dumps(parse_identity(title), indent=2))
    else:
        asyncio.run(main())



def money(value) -> str:
    return f"{RS}{value:,.0f}" if value else "no price"


def show(payload: dict) -> None:
    print(f"\nquery={payload['query']!r}  found={payload['total_found']}  "
          f"shown={payload['count']}  web_fallback={payload['used_web_fallback']}")
    print(f"stores searched : {payload['stores_searched']}")
    print(f"stores with hits: {payload['stores_with_results']}\n")
    for row in payload["results"]:
        rating = f"{row['rating']}*" if row["rating"] else "-"
        reviews = f"({row['review_count']:,})" if row["review_count"] else ""
        img = "IMG" if row["image_url"] else "---"
        print(f"  [{img}] {row['store']:<14} {money(row['price']):<12} "
              f"{rating:<6}{reviews:<11} {row['title'][:54]}")
    print()
    for group in payload["comparisons"]:
        print(f"  GROUP  {group['title'][:58]}")
        print(f"         spread={money(group['price_spread'])} "
              f"stores={group['store_count']}")
        for offer in group["offers"]:
            print(f"           {offer['store']:<14} {money(offer['price'])}")
        if group["cheapest"]:
            print(f"         cheapest   : {group['cheapest']['store']} "
                  f"{money(group['cheapest']['price'])}")
        if group["best_rated"]:
            print(f"         best rated : {group['best_rated']['store']} "
                  f"{group['best_rated']['rating']}*")
    print()


async def main() -> None:
    queries = sys.argv[1:] or ["washing powder"]
    for query in queries:
        first = await get_shopping_service().search(
            SearchFilters(query=query, sort="recommended", limit=12)
        )
        print(f"===== {query!r} sort=recommended =====")
        show(first)
        second = await get_shopping_service().search(
            SearchFilters(query=query, sort="price_low", limit=12)
        )
        print(f"===== {query!r} sort=price_low =====")
        show(second)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--ident":
        for title in sys.argv[2:]:
            print(title, "->", json.dumps(parse_identity(title), indent=2))
    else:
        asyncio.run(main())

