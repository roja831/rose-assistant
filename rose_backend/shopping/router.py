"""Shopping HTTP API.

    GET /api/shopping/search?q=nike%20shoes
    GET /api/shopping/search?q=washing%20powder&sort=price_low&min_rating=4
    GET /api/shopping/search?q=dress&stores=amazon,flipkart&max_price=2000
    GET /api/shopping/stores

    GET /api/v1/search?q=black%20shoes&sort_by=price_low_to_high&page=1

Credentials and all provider logic stay here on the backend - the app only ever
talks to these endpoints, so no store API key is ever shipped in the APK.

Two shapes are served on purpose:

* `/api/shopping/*` is the rich shape the Flutter Shopping page reads (chips,
  comparison groups, `recommendation_score`).
* `/api/v1/search` is the stable, minimal contract for any external client:
  `q` / `sort_by` / `page`, and a flat list of
  `id, title, price, currency, image_url, merchant_name, rating,
  review_count, product_url`.

`q` and `query` are both accepted, and the response keeps the flat
`name`/`price`/`image_url`/`store`/`url` keys the first version of the Shopping
screen already reads, so old app builds keep working.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from api.auth import get_current_user
from models.database import User
from shopping.models import SearchFilters, to_api_row
from shopping.providers import available_stores
from shopping.ranking import SORT_LABELS
from shopping.service import get_shopping_service

router = APIRouter()

#: Public `sort_by` values for `/api/v1/search` -> internal sort keys. The
#: internal names are accepted too, so one client can safely use either.
SORT_BY_ALIASES = {
    "relevance": "recommended",
    "price_low_to_high": "price_low",
    "price_high_to_low": "price_high",
    "rating_high_to_low": "rating",
    "most_reviewed": "reviews",
}

#: Hard ceiling on how many rows a single request will ask the providers for.
#: Deep pages are best-effort: each store publishes a bounded first page, so
#: `page=9` on a niche query legitimately comes back short.
_MAX_FETCH = 100


def resolve_sort_by(value: str | None) -> str:
    """Map a public `sort_by` value onto an internal sort key.

    Unknown values fall back to `recommended` rather than erroring, because a
    stale app build sending an old name must still get a working page back.
    """
    key = (value or "").strip().lower()
    if key in SORT_BY_ALIASES:
        return SORT_BY_ALIASES[key]
    return key if key in SearchFilters.VALID_SORTS else "recommended"


def _split_stores(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [s.strip().lower() for s in raw.split(",") if s.strip()]


@router.get("/search")
async def search_products(
    q: str | None = Query(None, description="What to search for"),
    query: str | None = Query(None, description="Alias of `q`"),
    stores: str | None = Query(None, description="Comma-separated store keys"),
    sort: str = Query("recommended", description=" | ".join(SORT_LABELS)),
    min_price: float | None = Query(None, ge=0),
    max_price: float | None = Query(None, ge=0),
    min_rating: float | None = Query(None, ge=0, le=5),
    in_stock: bool = Query(False, description="Only offers known to be in stock"),
    limit: int = Query(40, ge=1, le=100),
    request_id: str | None = Query(None),
    user: User = Depends(get_current_user),
):
    """Search every enabled store and return comparable, ranked products."""
    text = (q or query or "").strip()
    if not text:
        return {
            "query": "",
            "count": 0,
            "results": [],
            "comparisons": [],
            "error": "A search term is required.",
        }

    filters = SearchFilters(
        query=text,
        stores=_split_stores(stores),
        sort=sort if sort in SearchFilters.VALID_SORTS else "recommended",
        min_price=min_price,
        max_price=max_price,
        min_rating=min_rating,
        in_stock_only=in_stock,
        limit=limit,
        request_id=request_id,
    )
    return await get_shopping_service().search(filters)


@router.get("/stores")
async def list_stores(user: User = Depends(get_current_user)):
    """The store filter chips, so the app never hardcodes the store list."""
    return {
        "stores": available_stores(),
        "sorts": [{"key": k, "label": v} for k, v in SORT_LABELS.items()],
    }


# ── Public v1 API ───────────────────────────────────────────────────────────
# `GET /api/v1/search` - the stable contract for external clients (a native
# Android client, a script, a curl check). It is a thin skin over the same
# service the Flutter page uses, so there is one searching implementation.

v1_router = APIRouter()


@v1_router.get("/search")
async def search_v1(
    q: str = Query(..., description="What to search for, e.g. black shoes for women"),
    sort_by: str = Query(
        "relevance",
        description="relevance | price_low_to_high | price_high_to_low | "
                    "rating_high_to_low | most_reviewed",
    ),
    page: int = Query(1, ge=1, le=_MAX_FETCH, description="1-based page number"),
    per_page: int = Query(20, ge=1, le=50),
    stores: str | None = Query(None, description="Comma-separated store keys"),
    min_price: float | None = Query(None, ge=0),
    max_price: float | None = Query(None, ge=0),
    min_rating: float | None = Query(None, ge=0, le=5),
    in_stock: bool = Query(False),
    request_id: str | None = Query(None),
    user: User = Depends(get_current_user),
):
    """Search the stores and return one page of products.

    Pagination is applied here rather than pushed down to the stores: every
    provider returns a bounded first page, so this asks for enough rows to
    cover the requested page and then slices it. A page past the end is an
    empty list with `has_more: false`, never an error.
    """
    text = (q or "").strip()
    sort_key = resolve_sort_by(sort_by)

    if not text:
        return {
            "query": "",
            "page": page,
            "per_page": per_page,
            "sort_by": sort_by,
            "total": 0,
            "has_more": False,
            "results": [],
            "error": "A search term is required.",
        }

    payload = await get_shopping_service().search(SearchFilters(
        query=text,
        stores=_split_stores(stores),
        sort=sort_key,
        min_price=min_price,
        max_price=max_price,
        min_rating=min_rating,
        in_stock_only=in_stock,
        # Ask for enough to cover this page; the service caps and ranks it.
        limit=min(page * per_page, _MAX_FETCH),
        request_id=request_id,
    ))

    rows = payload["results"]
    start = (page - 1) * per_page
    window = rows[start:start + per_page]

    # Compare against the real candidate count, NOT the length of this window:
    # the service caps `results` at the rows we asked for, so a window length
    # comparison reported `has_more: false` while 24 more products existed.
    fetched_through = start + len(window)

    return {
        "query": payload["query"],
        "page": page,
        "per_page": per_page,
        "sort_by": sort_by,
        "sort_label": payload["sort_label"],
        "total": payload["total_found"],
        "has_more": fetched_through < payload["total_found"],
        "currency": payload["currency"],
        "stores_searched": payload["stores_searched"],
        "stores_with_results": payload["stores_with_results"],
        "used_web_fallback": payload["used_web_fallback"],
        "results": [to_api_row(r) for r in window],
    }
