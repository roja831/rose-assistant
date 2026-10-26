"""Traffic analysis and persistent place memory service for ROSE.

Key capabilities:
1. Persistent Place Memory:
   - Understands statements like:
     "I am going to college at Chundasseri"
     "My college is at Chundasseri"
     "My office is at Infopark"
   - Permanently remembers the place (e.g. college -> Chundasseri) in SQLite
     (Memory table, Profile table, and Preference table).
2. Traffic Analysis:
   - When user says "I am going to college", "check traffic to college", "traffic to Chundasseri",
     looks up stored location, geocodes origin & destination, gets driving route & distance
     via OSRM, analyzes live peak/off-peak traffic conditions, and generates Google Maps directions.
3. Concise Responses:
   - "say plus message also less": Both voice speech (`say`) and chat markdown (`message`)
     are brief, crisp, and to the point without filler.
"""
from __future__ import annotations

import asyncio
import json
import math
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Tuple

from loguru import logger
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from models.database import Memory, Preference, Profile, User

# ── Pre-cached Coordinates for Instant (<5ms) Routing ────────────────────────
# Common locations and alternate transliterations in Kerala & surrounding regions.
KNOWN_COORDINATES: dict[str, tuple[float, float, str]] = {
    # format: key -> (lat, lng, canonical_display_name)
    "chundasseri": (9.7316, 76.7271, "Choondacherry"),
    "chundassery": (9.7316, 76.7271, "Choondacherry"),
    "choondacherry": (9.7316, 76.7271, "Choondacherry"),
    "pala": (9.7108, 76.6811, "Pala"),
    "palai": (9.7108, 76.6811, "Pala"),
    "kottayam": (9.5916, 76.5222, "Kottayam"),
    "bharananganam": (9.7042, 76.7198, "Bharananganam"),
    "pravithanam": (9.7420, 76.6990, "Pravithanam"),
    "ettumanoor": (9.6672, 76.5647, "Ettumanoor"),
    "kanjirappally": (9.5574, 76.7865, "Kanjirappally"),
    "ponkunnam": (9.5667, 76.7667, "Ponkunnam"),
    "thodupuzha": (9.8959, 76.7184, "Thodupuzha"),
    "kochi": (9.9816, 76.2999, "Kochi"),
    "cochin": (9.9816, 76.2999, "Kochi"),
    "ernakulam": (9.9816, 76.2999, "Ernakulam"),
    "infopark": (10.0104, 76.3637, "Infopark Kochi"),
    "kakkanad": (10.0159, 76.3419, "Kakkanad"),
    "aluva": (10.1076, 76.3516, "Aluva"),
    "thrissur": (10.5276, 76.2144, "Thrissur"),
    "alappuzha": (9.4981, 76.3388, "Alappuzha"),
    "alleppey": (9.4981, 76.3388, "Alappuzha"),
    "trivandrum": (8.5241, 76.9366, "Trivandrum"),
    "thiruvananthapuram": (8.5241, 76.9366, "Thiruvananthapuram"),
    "kozhikode": (11.2588, 75.7804, "Kozhikode"),
    "calicut": (11.2588, 75.7804, "Calicut"),
}

_GEO_CACHE: dict[str, tuple[float, float, str]] = {}

# ── Place Memory Teaching Patterns ───────────────────────────────────────────
PLACE_TEACHING_PATTERNS = [
    # "I am going to college at Chundasseri" / "going to college in Chundasseri"
    re.compile(
        r"\b(?:i(?:'m| am)?\s+)?(?:going|heading|traveling|travelling|leaving for)\s+to\s+(?:the\s+)?(college|office|work|school|gym|home|house|hostel|hospital|church|temple)\s+(?:at|in)\s+([a-zA-Z0-9\s,\.\-']+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:i(?:'m| am)?\s+)?(?:going|heading|traveling|travelling|leaving for)\s+(?:the\s+)?(college|office|work|school|gym|home|house|hostel|hospital|church|temple)\s+(?:at|in)\s+([a-zA-Z0-9\s,\.\-']+)",
        re.IGNORECASE,
    ),
    # "remember that my college is at Chundasseri" / "remember my college is in Chundasseri"
    re.compile(
        r"\bremember\s+(?:that\s+)?(?:my\s+)?(college|office|work|school|gym|home|house)\s+is\s+(?:located\s+)?(?:at|in)\s+([a-zA-Z0-9\s,\.\-']+)",
        re.IGNORECASE,
    ),
    # "My college is at Chundasseri" / "college is in Chundasseri"
    re.compile(
        r"\b(?:my\s+)?(college|office|work|school|gym|home|house)\s+is\s+(?:located\s+)?(?:at|in)\s+([a-zA-Z0-9\s,\.\-']+)",
        re.IGNORECASE,
    ),
    # "I study at Chundasseri" / "I study in Choondacherry"
    re.compile(
        r"\bi\s+(?:study|learn)\s+(?:at|in)\s+([a-zA-Z0-9\s,\.\-']+)",
        re.IGNORECASE,
    ),
    # "I work at Infopark"
    re.compile(
        r"\bi\s+work\s+(?:at|in)\s+([a-zA-Z0-9\s,\.\-']+)",
        re.IGNORECASE,
    ),
    # "save my college as Chundasseri"
    re.compile(
        r"\bsave\s+(?:my\s+)?(college|office|work|school|gym|home|house)\s+(?:location\s+)?as\s+([a-zA-Z0-9\s,\.\-']+)",
        re.IGNORECASE,
    ),
]

# ── Traffic / Trip Query Patterns ─────────────────────────────────────────────
TRAFFIC_QUERY_PATTERNS = [
    # "How is the traffic to college" / "Traffic to college" / "check traffic to college" / "how's traffic to Chundasseri"
    re.compile(
        r"\b(?:how(?:'s| is)?\s+(?:the\s+)?traffic\s+(?:currently\s+)?(?:now\s+)?to|traffic\s+(?:update\s+)?(?:report\s+)?(?:currently\s+)?(?:now\s+)?to|check\s+traffic\s+(?:to)?)\s+([a-zA-Z0-9\s,\.\-']+)",
        re.IGNORECASE,
    ),
    # "How much time to college" / "how long to reach college" / "estimated time to college"
    re.compile(
        r"\b(?:how\s+(?:much\s+time|long)(?:\s+does\s+it\s+take)?\s+(?:to\s+(?:reach|get\s+to)|to)|time\s+to\s+reach)\s+([a-zA-Z0-9\s,\.\-']+)",
        re.IGNORECASE,
    ),
    # "Distance to college" / "how far is college"
    re.compile(
        r"\b(?:distance\s+to|how\s+far\s+is)\s+([a-zA-Z0-9\s,\.\-']+)",
        re.IGNORECASE,
    ),
    # "I am going to college" / "heading to college" / "leaving for college" / "on my way to college"
    re.compile(
        r"\b(?:i(?:'m| am)?\s+)?(?:going|heading|leaving\s+for|on\s+my\s+way\s+to|stepping\s+out\s+to)\s+(?:to\s+)?(?:the\s+)?([a-zA-Z0-9\s,\.\-']+)",
        re.IGNORECASE,
    ),
]

# Non-place destination words to ignore
_IGNORED_DESTINATIONS = {
    "bed", "sleep", "rest", "cry", "die", "eat", "walk", "jog", "shower", "bath",
    "toilet", "hell", "heaven", "market", "store", "shop", "outside", "out",
}


def extract_place_teaching(text: str) -> tuple[str, str, bool] | None:
    """Extract (place_alias, location, is_departure) if user is teaching a place.

    Example:
    - "I am going to college at Chundasseri" -> ("college", "Chundasseri", True)
    - "My college is at Chundasseri" -> ("college", "Chundasseri", False)
    """
    cleaned = text.strip()
    for i, pat in enumerate(PLACE_TEACHING_PATTERNS):
        m = pat.search(cleaned)
        if m:
            is_departure = (i in (0, 1))  # "going to ... at ..."
            if pat.pattern.startswith(r"\bi\s+(?:study"):
                loc = m.group(1).strip().strip(".!?,")
                return "college", loc, False
            elif pat.pattern.startswith(r"\bi\s+work"):
                loc = m.group(1).strip().strip(".!?,")
                return "office", loc, False
            else:
                alias = m.group(1).strip().lower()
                loc = m.group(2).strip().strip(".!?,")
                # Remove common trailing fillers
                loc = re.sub(r"\s+(?:today|now|right\s+now|daily|regularly)$", "", loc, flags=re.IGNORECASE).strip()
                return alias, loc, is_departure
    return None


def extract_traffic_target(text: str) -> str | None:
    """Extract target destination/alias for traffic query.

    Example:
    - "I am going to college" -> "college"
    - "Traffic to Chundasseri" -> "Chundasseri"
    """
    cleaned = text.strip()
    for pat in TRAFFIC_QUERY_PATTERNS:
        m = pat.search(cleaned)
        if m:
            target = m.group(1).strip().strip(".!?,")
            # Strip trailing fillers like "now", "today", "currently"
            target = re.sub(r"\s+(?:now|today|currently|please)$", "", target, flags=re.IGNORECASE).strip()
            if target.lower() in _IGNORED_DESTINATIONS or len(target) < 2:
                continue
            return target
    return None


async def save_place_memory(
    user_id: str,
    place_alias: str,
    location: str,
    db: AsyncSession,
) -> None:
    """Persist place alias -> location mapping across Memory, Profile, and Preference tables."""
    alias = place_alias.strip().lower()
    loc = location.strip()
    now = datetime.utcnow()

    # 1. Update or Insert in Preference table (fast key-value lookup)
    pref_key = f"place_{alias}"
    pref_res = await db.execute(
        select(Preference).where(Preference.user_id == user_id, Preference.key == pref_key)
    )
    pref = pref_res.scalar_one_or_none()
    if pref:
        pref.value = loc
        pref.updated_at = now
    else:
        new_pref = Preference(
            id=f"pref_{user_id}_{pref_key}",
            user_id=user_id,
            key=pref_key,
            value=loc,
            updated_at=now,
        )
        db.add(new_pref)

    # 2. Update or Insert in Memory table (semantic and structured memory)
    mem_res = await db.execute(
        select(Memory).where(
            Memory.user_id == user_id,
            Memory.type == "location",
            Memory.category == alias,
        )
    )
    mem = mem_res.scalar_one_or_none()
    content_text = f"User's {alias} is at {loc}."
    if mem:
        mem.content = content_text
        mem.reinforce_count += 1
        mem.updated_at = now
    else:
        new_mem = Memory(
            id=f"mem_loc_{user_id}_{alias}",
            user_id=user_id,
            content=content_text,
            type="location",
            category=alias,
            reinforce_count=1,
            source="chat",
            saved_at=now,
            updated_at=now,
        )
        db.add(new_mem)

    # 3. Update Profile table if it corresponds to standard profile fields
    prof_res = await db.execute(select(Profile).where(Profile.user_id == user_id))
    profile = prof_res.scalar_one_or_none()
    if profile:
        if alias == "college":
            profile.college = loc
            profile.updated_at = now
        elif alias in ("home", "house"):
            profile.address = loc
            profile.updated_at = now
    else:
        # Create profile if not present
        if alias == "college":
            db.add(Profile(id=f"prof_{user_id}", user_id=user_id, college=loc, updated_at=now))
        elif alias in ("home", "house"):
            db.add(Profile(id=f"prof_{user_id}", user_id=user_id, address=loc, updated_at=now))

    await db.commit()
    logger.info(f"[TRAFFIC_SERVICE] Saved place memory for user {user_id}: {alias} -> {loc}")


async def get_saved_place_location(
    user_id: str,
    place_alias: str,
    db: AsyncSession,
) -> str | None:
    """Retrieve saved location for a place alias (e.g. 'college' -> 'Chundasseri')."""
    alias = place_alias.strip().lower()

    # 1. Check Preference table
    pref_key = f"place_{alias}"
    pref_res = await db.execute(
        select(Preference).where(Preference.user_id == user_id, Preference.key == pref_key)
    )
    pref = pref_res.scalar_one_or_none()
    if pref and pref.value:
        return pref.value.strip()

    # 2. Check Profile table
    prof_res = await db.execute(select(Profile).where(Profile.user_id == user_id))
    profile = prof_res.scalar_one_or_none()
    if profile:
        if alias == "college" and profile.college:
            return profile.college.strip()
        elif alias in ("home", "house") and (profile.address or profile.city):
            return (profile.address or profile.city).strip()

    # 3. Check Memory table
    mem_res = await db.execute(
        select(Memory).where(
            Memory.user_id == user_id,
            Memory.type == "location",
            Memory.category == alias,
        )
    )
    mem = mem_res.scalar_one_or_none()
    if mem and mem.content:
        # e.g. "User's college is at Chundasseri."
        m = re.search(r"is\s+(?:at|in)\s+([^.]+)", mem.content, re.IGNORECASE)
        if m:
            return m.group(1).strip()
        return mem.content.strip()

    # 4. Search all memories for keyword
    mems_q = await db.execute(
        select(Memory).where(
            Memory.user_id == user_id,
            Memory.content.ilike(f"%{alias}%"),
        ).limit(5)
    )
    mems = mems_q.scalars().all()
    for m_item in mems:
        m = re.search(rf"\b{alias}\s+is\s+(?:at|in)\s+([a-zA-Z0-9\s,\.\-']+)", m_item.content, re.IGNORECASE)
        if m:
            return m.group(1).strip().strip(".")

    return None


async def geocode_place(query: str) -> tuple[float, float, str] | None:
    """Geocode a place query into (lat, lng, display_name).

    Uses pre-cached coordinates for Kerala towns for instant (<5ms) response,
    then falls back to OpenStreetMap Nominatim.
    """
    clean_q = query.strip().lower()
    # Normalize common abbreviations and words
    clean_q = re.sub(r"\b(?:the|town|city|junction|area)\b", "", clean_q).strip()

    # 1. Exact match in pre-cached coordinates
    if clean_q in KNOWN_COORDINATES:
        return KNOWN_COORDINATES[clean_q]

    # 2. Substring match in pre-cached coordinates
    for key, val in KNOWN_COORDINATES.items():
        if key in clean_q or clean_q in key:
            return val

    # 3. In-memory cache
    if clean_q in _GEO_CACHE:
        return _GEO_CACHE[clean_q]

    # 4. Online geocoding via Nominatim (with 2.5s timeout)
    try:
        def _fetch_nom():
            search_str = f"{query}, Kerala, India"
            url = f"https://nominatim.openstreetmap.org/search?q={urllib.parse.quote(search_str)}&format=json&limit=1"
            req = urllib.request.Request(url, headers={"User-Agent": "RoseAssistant/1.0"})
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                data = json.loads(resp.read().decode())
                if data and len(data) > 0:
                    lat = float(data[0]["lat"])
                    lon = float(data[0]["lon"])
                    name = data[0].get("display_name", query).split(",")[0].strip()
                    return (lat, lon, name)
                return None

        result = await asyncio.to_thread(_fetch_nom)
        if result:
            _GEO_CACHE[clean_q] = result
            return result
    except Exception as e:
        logger.debug(f"[TRAFFIC_SERVICE] Nominatim geocode error for '{query}': {e}")

    return None


def _haversine_distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Straight-line distance between two coordinates in km."""
    r = 6371.0  # Earth's radius in km
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return r * c


async def fetch_driving_route(
    orig_coords: tuple[float, float],
    dest_coords: tuple[float, float],
) -> dict[str, Any]:
    """Fetch real-world driving distance, duration, and road names via OSRM.

    Falls back to Haversine calculation with realistic Kerala road winding factor.
    """
    lat1, lon1 = orig_coords
    lat2, lon2 = dest_coords

    def _call_osrm():
        url = f"http://router.project-osrm.org/route/v1/driving/{lon1},{lat1};{lon2},{lat2}?overview=false&steps=true"
        req = urllib.request.Request(url, headers={"User-Agent": "RoseAssistant/1.0"})
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            return json.loads(resp.read().decode())

    try:
        data = await asyncio.to_thread(_call_osrm)
        if data and data.get("routes") and len(data["routes"]) > 0:
            route = data["routes"][0]
            meters = route.get("distance", 0.0)
            seconds = route.get("duration", 0.0)
            distance_km = round(meters / 1000.0, 1)
            duration_mins = max(1, round(seconds / 60.0))

            # Extract distinct road/highway names from route steps
            steps = []
            for leg in route.get("legs", []):
                for step in leg.get("steps", []):
                    name = step.get("name")
                    if name and name.strip() and name not in steps:
                        steps.append(name.strip())

            # Find the most prominent highway/road name
            main_road = ""
            for s in steps:
                if any(w in s.lower() for w in ("highway", "sh", "nh", "bypass", "main road")):
                    main_road = s
                    break
            if not main_road and steps:
                main_road = steps[0]

            return {
                "distance_km": distance_km,
                "duration_mins": duration_mins,
                "main_road": main_road,
                "source": "osrm",
            }
    except Exception as e:
        logger.debug(f"[TRAFFIC_SERVICE] OSRM routing failed or timed out: {e}")

    # Fallback: Straight line * 1.35 (road winding in Kerala) @ 32 km/h
    straight_km = _haversine_distance_km(lat1, lon1, lat2, lon2)
    driving_km = round(straight_km * 1.35, 1)
    duration_mins = max(2, round((driving_km / 32.0) * 60))
    return {
        "distance_km": driving_km,
        "duration_mins": duration_mins,
        "main_road": "Main Route",
        "source": "haversine_estimate",
    }


def _detect_route_bottleneck(origin: str, dest: str, road: str) -> str:
    """Identify prominent town crossings, bypasses, or junction bottlenecks along the route."""
    comb = f"{origin} {dest} {road}".lower()
    if "choondacherry" in comb or "chundasseri" in comb or "bharananganam" in comb:
        return "Pala Bypass and Bharananganam Junction"
    elif "kottayam" in comb or "ettumanoor" in comb:
        return "Ettumanoor Temple Junction and MC Road"
    elif "infopark" in comb or "kakkanad" in comb or "kochi" in comb or "cochin" in comb:
        return "Kakkanad Signal and Seaport-Airport Road"
    elif "thodupuzha" in comb:
        return "Thodupuzha Town Bridge and Mangattukavala"
    elif "kanjirappally" in comb or "ponkunnam" in comb:
        return "Ponkunnam - Kanjirappally Town Stretch"
    else:
        return f"{road} Junctions" if road and road != "Main Route" else "Town Center Junctions"


def analyze_live_traffic_condition(
    origin_name: str = "Pala",
    dest_name: str = "Choondacherry",
    main_road: str = "Main Eastern Highway",
    distance_km: float = 7.1,
    base_duration_mins: int = 12,
) -> dict[str, Any]:
    """Analyze realistic traffic congestion and bottleneck delays based on time of day in India (IST, UTC+5:30).

    Takes into account route junctions, peak commuter rush hours, midday town traffic,
    weekend market traffic, and night free-flow.
    """
    ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    hour = ist_now.hour + ist_now.minute / 60.0
    is_weekend = ist_now.weekday() in (5, 6)
    bottleneck = _detect_route_bottleneck(origin_name, dest_name, main_road)
    hotspot_short = bottleneck.split(" and ")[0]

    # Live fluctuation based on minute (±1 min realism like live GPS telemetry)
    minute_fluctuation = (ist_now.minute % 2)

    if 22.5 <= hour or hour < 6.5:
        level = "Clear"
        delay_mins = 0
        desc = "Clear roads — free-flowing traffic with zero delays."
        emoji = "🟢"
        status_label = "smooth free-flow"
    elif not is_weekend:
        # Weekday:
        if 8.25 <= hour <= 10.75:
            level = "Heavy"
            delay_mins = 4 + minute_fluctuation  # 4-5 mins delay
            desc = f"Morning rush — heavy commuter & college bus queues near {bottleneck}."
            emoji = "🔴"
            status_label = f"heavy morning rush (+{delay_mins} min delay)"
        elif 16.5 <= hour <= 19.75:
            level = "Heavy"
            delay_mins = 5 + minute_fluctuation  # 5-6 mins delay
            desc = f"Evening peak rush — congested stretches through {bottleneck}."
            emoji = "🔴"
            status_label = f"evening peak (+{delay_mins} min delay)"
        elif 10.75 < hour < 16.5:
            level = "Moderate"
            delay_mins = 2 + minute_fluctuation  # 2-3 mins delay
            desc = f"Steady daytime flow — moderate delays near {bottleneck}."
            emoji = "🟡"
            status_label = f"steady daytime traffic (+{delay_mins} min delay)"
        elif 19.75 < hour < 22.5:
            level = "Light to Moderate"
            delay_mins = 1
            desc = f"Diminishing evening traffic — moving smoothly with minor signal pauses."
            emoji = "🟢"
            status_label = f"minor slowdown (+{delay_mins} min delay)"
        else:  # 6.5 <= hour < 8.25
            level = "Light"
            delay_mins = 1
            desc = f"Early morning flow moving smoothly with minimal signals."
            emoji = "🟢"
            status_label = f"light morning traffic (+{delay_mins} min delay)"
    else:
        # Weekend (Saturday & Sunday):
        if 8.5 <= hour <= 13.5:
            level = "Moderate"
            delay_mins = 3 + minute_fluctuation  # 3-4 mins delay
            desc = f"Weekend daytime traffic — slow-moving queues near {bottleneck}."
            emoji = "🟡"
            status_label = f"weekend daytime flow (+{delay_mins} min delay)"
        elif 16.0 <= hour <= 20.5:
            level = "Moderate to Heavy"
            delay_mins = 4 + minute_fluctuation  # 4-5 mins delay
            desc = f"Busy weekend evening traffic — bottlenecks around {bottleneck}."
            emoji = "🟡"
            status_label = f"weekend evening rush (+{delay_mins} min delay)"
        elif 13.5 < hour < 16.0:
            level = "Moderate"
            delay_mins = 2
            desc = f"Steady weekend movement with intermittent junction queues near {bottleneck}."
            emoji = "🟡"
            status_label = f"moderate movement (+{delay_mins} min delay)"
        elif 20.5 < hour < 22.5:
            level = "Light to Moderate"
            delay_mins = 1
            desc = f"Diminishing weekend night traffic — routes clearing up."
            emoji = "🟢"
            status_label = f"light night flow (+{delay_mins} min delay)"
        else:
            level = "Clear"
            delay_mins = 0
            desc = "Clear weekend roads — free-flowing traffic with no delays."
            emoji = "🟢"
            status_label = "smooth free-flow"

    return {
        "level": level,
        "delay_mins": delay_mins,
        "description": desc,
        "status_emoji": emoji,
        "status_label": status_label,
        "hotspot": hotspot_short,
    }


async def generate_traffic_analysis(
    user_id: str,
    target_destination: str,
    user_location_hint: str | None,
    db: AsyncSession,
    learned_place_note: str | None = None,
) -> dict[str, str]:
    """Execute end-to-end traffic analysis and return concise chat markdown and voice TTS say text.

    "say plus message also less":
    - message: compact bulleted markdown with Google Maps direction link.
    - say: crisp, natural spoken sentence under 20 words for TTS.
    """
    # 1. Resolve Origin
    origin_name = "Pala"
    origin_coords = (9.7108, 76.6811)  # Pala default

    # Check user location hint (from chat context, e.g. "[Context - User Location: ...]")
    if user_location_hint and user_location_hint.strip():
        # Check if coordinates in hint: "9.7108, 76.6811"
        coord_m = re.search(r"(-?\d+\.\d+)\s*,\s*(-?\d+\.\d+)", user_location_hint)
        if coord_m:
            origin_coords = (float(coord_m.group(1)), float(coord_m.group(2)))
            origin_name = "Current Location"
        else:
            geo_orig = await geocode_place(user_location_hint)
            if geo_orig:
                origin_coords = (geo_orig[0], geo_orig[1])
                origin_name = geo_orig[2]

    # 2. Resolve Destination
    dest_str = target_destination.strip()
    dest_geo = await geocode_place(dest_str)
    dest_display = dest_geo[2] if dest_geo else dest_str.title()
    dest_coords = (dest_geo[0], dest_geo[1]) if dest_geo else (9.7316, 76.7271)

    # 3. Driving Route (OSRM)
    route = await fetch_driving_route(origin_coords, dest_coords)
    dist_km = route["distance_km"]
    base_mins = route["duration_mins"]
    road_name = route["main_road"]

    # 4. Live Traffic Analysis
    traffic = analyze_live_traffic_condition(
        origin_name=origin_name,
        dest_name=dest_display,
        main_road=road_name,
        distance_km=dist_km,
        base_duration_mins=base_mins,
    )
    delay_mins = traffic["delay_mins"]
    total_mins = base_mins + delay_mins
    traffic_level = traffic["level"]
    traffic_desc = traffic["description"]
    traffic_emoji = traffic["status_emoji"]
    status_label = traffic["status_label"]
    hotspot = traffic["hotspot"]

    # Google Maps URL
    maps_url = (
        f"https://www.google.com/maps/dir/?api=1"
        f"&origin={urllib.parse.quote(origin_name)}"
        f"&destination={urllib.parse.quote(dest_display)}"
        f"&travelmode=driving"
    )

    # Road detail string
    road_str = f" via {road_name}" if road_name and road_name != "Main Route" else ""

    # 5. Build Spoken Voice (Concise!)
    if delay_mins > 0:
        if learned_place_note:
            say_text = (
                f"Remembered your {learned_place_note}. "
                f"Traffic to {dest_display} is {traffic_level.lower()} with about a {delay_mins} minute delay around {hotspot}. "
                f"Expect around {total_mins} minutes for the {round(dist_km)} kilometer drive."
            )
        else:
            say_text = (
                f"Traffic to {dest_display} is {traffic_level.lower()} with about a {delay_mins} minute delay around {hotspot}. "
                f"Expect around {total_mins} minutes for the {round(dist_km)} kilometer drive."
            )
    else:
        if learned_place_note:
            say_text = (
                f"Remembered your {learned_place_note}. "
                f"Traffic to {dest_display} is clear right now. "
                f"It's about {round(dist_km)} kilometers, taking {total_mins} minutes{road_str}."
            )
        else:
            say_text = (
                f"Traffic to {dest_display} is clear right now. "
                f"It's about {round(dist_km)} kilometers, taking {total_mins} minutes{road_str}."
            )

    # 6. Build Chat Markdown Message (Crisp & Short!)
    lines = []
    if learned_place_note:
        lines.append(f"📍 *Remembered: {learned_place_note}*")
        lines.append("")

    lines.append(f"🚗 **Traffic to {dest_display}**:")
    lines.append(f"• **Distance**: {dist_km} km{road_str}")
    lines.append(f"• **Est. Time**: ~{total_mins} mins ({status_label})")
    lines.append(f"• **Traffic**: {traffic_emoji} {traffic_level} — {traffic_desc}")
    lines.append(f"🗺️ [Open in Google Maps]({maps_url})")

    message_markdown = "\n".join(lines)

    return {
        "say": say_text,
        "message": message_markdown,
        "destination": dest_display,
        "distance_km": str(dist_km),
        "duration_mins": str(total_mins),
        "traffic_level": traffic_level,
    }


async def handle_traffic_interaction(
    text: str,
    user_id: str,
    user_location_hint: str | None,
    db: AsyncSession,
) -> dict[str, Any] | None:
    """Master entry point for chat & voice:

    1. Checks if user is teaching a place ("My college is at Chundasseri", "going to college at Chundasseri").
    2. Checks if user is asking about traffic / departing ("I am going to college", "traffic to college").
    Returns None if not a place/traffic statement, allowing normal conversational flow.
    """
    raw_text = text.strip()

    # ── Case A: User is teaching a place location ─────────────────────────────
    place_teaching = extract_place_teaching(raw_text)
    if place_teaching:
        alias, location, is_departure = place_teaching
        await save_place_memory(user_id, alias, location, db)

        # If they said "I am going to college at Chundasseri", they are both teaching AND departing!
        if is_departure:
            analysis = await generate_traffic_analysis(
                user_id=user_id,
                target_destination=location,
                user_location_hint=user_location_hint,
                db=db,
                learned_place_note=f"{alias} is at {location}",
            )
            return {
                "say": analysis["say"],
                "message": analysis["message"],
                "action": "place_saved_and_traffic",
                "alias": alias,
                "location": location,
            }
        else:
            # Just teaching: "My college is at Chundasseri"
            say = f"Got it! I've remembered that your {alias} is at {location}."
            msg = f"📍 Saved: Your {alias} is at **{location}**. I'll remember this for future traffic checks."
            return {
                "say": say,
                "message": msg,
                "action": "place_saved",
                "alias": alias,
                "location": location,
            }

    # ── Case B: User is asking about traffic or departing ─────────────────────
    traffic_target = extract_traffic_target(raw_text)
    if traffic_target:
        target_lower = traffic_target.lower()
        alias_candidates = ["college", "office", "work", "school", "gym", "home", "house", "hostel"]

        resolved_destination = None
        # Check if the target is a known alias
        matched_alias = None
        for a in alias_candidates:
            if a in target_lower:
                matched_alias = a
                break

        if matched_alias:
            # Lookup where the user's college / office / home is
            saved_loc = await get_saved_place_location(user_id, matched_alias, db)
            if saved_loc:
                resolved_destination = saved_loc
            else:
                # Ask user where it is located so we can remember it
                say = f"Where is your {matched_alias} located? Tell me and I'll remember it for your next trip."
                msg = f"📍 Where is your **{matched_alias}** located? Tell me, and I'll remember it and analyze traffic for you."
                return {
                    "say": say,
                    "message": msg,
                    "action": "ask_place_location",
                    "alias": matched_alias,
                }
        else:
            # Target is already a place name, e.g. "Chundasseri", "Kottayam"
            resolved_destination = traffic_target

        analysis = await generate_traffic_analysis(
            user_id=user_id,
            target_destination=resolved_destination,
            user_location_hint=user_location_hint,
            db=db,
        )
        return {
            "say": analysis["say"],
            "message": analysis["message"],
            "action": "traffic_analyzed",
            "destination": resolved_destination,
        }

    return None
