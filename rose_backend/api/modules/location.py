"""Location module."""
from fastapi import APIRouter, Depends
from models.database import User
from api.auth import get_current_user

router = APIRouter()

@router.get("/nearby")
async def get_nearby(lat: float, lng: float, query: str = "restaurant",
                     user: User = Depends(get_current_user)):
    try:
        from geopy.distance import geodesic
        from duckduckgo_search import DDGS
        with DDGS() as ddgs:
            results = list(ddgs.text(f"{query} near me {lat},{lng}", max_results=5))
        return [{"id": str(i), "name": r.get("title",""), "summary": r.get("body",""), "url": r.get("href","")}
                for i, r in enumerate(results)]
    except Exception:
        return []
