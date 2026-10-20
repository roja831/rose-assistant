"""Legacy shopping route - kept so already-installed app builds keep working.

The real implementation now lives in the `shopping/` package:

    shopping/router.py      GET /api/shopping/search, /api/shopping/stores
    shopping/service.py     fan-out, dedupe, filter, rank
    shopping/normalizer.py  product identity + cross-store matching
    shopping/ranking.py     sorting and comparison groups
    shopping/providers/     amazon.py, flipkart.py, myntra.py, ...

This module exists only to serve the ORIGINAL
``GET /api/modules/shopping?query=`` shape, which returned a flat JSON *list*.
It delegates to the same service, so there is exactly one searching
implementation to maintain, and it keeps the flat `id` / `name` / `price` /
`image_url` / `store` / `url` keys the first Shopping screen read.
"""
from fastapi import APIRouter, Depends

from api.auth import get_current_user
from models.database import User
from shopping.models import SearchFilters
from shopping.service import get_shopping_service

router = APIRouter()


@router.get("")
async def search_products_legacy(
    query: str = "",
    user: User = Depends(get_current_user),
):
    """Legacy flat-list response. Prefer `GET /api/shopping/search`."""
    text = (query or "").strip()
    if not text:
        return []

    payload = await get_shopping_service().search(
        SearchFilters(query=text, sort="recommended")
    )

    # The old contract showed "View Collection" when a store published no price;
    # that wording is preserved so existing builds render exactly as before, with
    # the new rating/review_count/price_value fields layered on top.
    rows = []
    for row in payload["results"]:
        legacy = dict(row)
        legacy["price"] = row["price_formatted"] or "View Collection"
        rows.append(legacy)
    return rows
