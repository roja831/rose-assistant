"""News API module — Google News RSS and Voice Briefing powered."""
import xml.etree.ElementTree as ET
import urllib.request
import re
import html
import asyncio
import uuid
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query
from models.database import User, NewsBookmark, get_db
from api.auth import get_current_user
from sqlalchemy import select, delete as sqldelete
from sqlalchemy.ext.asyncio import AsyncSession
from core.llm.provider_router import HybridLLMClient

router = APIRouter()

RSS_SOURCES = {
    "daily": "https://news.google.com/rss/search?q=latest+when:24h&hl=en-IN&gl=IN&ceid=IN:en",
    "live": "https://news.google.com/rss/search?q=latest+when:2h&hl=en-IN&gl=IN&ceid=IN:en",
    "kerala": "https://news.google.com/rss/search?q=Kerala+when:24h&hl=en-IN&gl=IN&ceid=IN:en",
    "recommended": "https://news.google.com/rss/search?q={}+when:24h&hl=en-IN&gl=IN&ceid=IN:en",
    "technology": "https://news.google.com/rss/search?q=Technology+when:24h&hl=en-IN&gl=IN&ceid=IN:en",
    "business": "https://news.google.com/rss/search?q=Business+when:24h&hl=en-IN&gl=IN&ceid=IN:en",
    "world": "https://news.google.com/rss/search?q=World+when:24h&hl=en-IN&gl=IN&ceid=IN:en",
    "sports": "https://news.google.com/rss/search?q=Sports+when:24h&hl=en-IN&gl=IN&ceid=IN:en",
    "science": "https://news.google.com/rss/search?q=Science+when:24h&hl=en-IN&gl=IN&ceid=IN:en",
    "health": "https://news.google.com/rss/search?q=Health+when:24h&hl=en-IN&gl=IN&ceid=IN:en",
    "entertainment": "https://news.google.com/rss/search?q=Entertainment+when:24h&hl=en-IN&gl=IN&ceid=IN:en",
}

QUOTE_OF_THE_DAY = "The secret of getting ahead is getting started. Focus on progress, not perfection."

def _fetch_rss_sync(url: str, category: str):
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ROSE-AI-News/1.0"}
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            xml_data = resp.read()
        root = ET.fromstring(xml_data)
        items = root.findall(".//item")
        
        articles = []
        for i, item in enumerate(items[:15]):
            title_raw = (item.findtext("title") or "").strip()
            title = html.unescape(title_raw).replace("&nbsp;", " ").replace("&#160;", " ")
            link = (item.findtext("link") or "").strip()
            desc_raw = (item.findtext("description") or "").strip()
            desc = html.unescape(desc_raw).replace("&nbsp;", " ").replace("&#160;", " ")
            pub_date = item.findtext("pubDate") or item.findtext("date")
            
            if not title or not link:
                continue
                
            clean_desc = re.sub(r"<[^>]*>", "", desc).strip()
            if len(clean_desc) > 280:
                clean_desc = clean_desc[:277] + "..."
                
            source = ""
            if " - " in title:
                parts = title.rsplit(" - ", 1)
                title = parts[0]
                source = parts[1]

            if not source:
                source = "News"
                if "reuters" in link.lower(): source = "Reuters"
                elif "bbc" in link.lower(): source = "BBC News"
                elif "thehindu" in link.lower(): source = "The Hindu"
                elif "indianexpress" in link.lower(): source = "Indian Express"
                elif "mathrubhumi" in link.lower(): source = "Mathrubhumi"
                elif "manorama" in link.lower(): source = "Malayala Manorama"
            
            image_url = None
            enclosure = item.find("enclosure")
            if enclosure is not None and enclosure.get("url"):
                image_url = enclosure.get("url")
            
            if not image_url:
                img_match = re.search(r'src="([^"]+)"', desc)
                if img_match:
                    image_url = img_match.group(1)
            
            published_at = datetime.utcnow().isoformat()
            if pub_date:
                try:
                    from email.utils import parsedate_to_datetime
                    published_at = parsedate_to_datetime(pub_date).isoformat()
                except Exception:
                    pass
                    
            articles.append({
                "id": f"{category}_{i}",
                "title": title,
                "category": category.title(),
                "summary": clean_desc or title,
                "url": link,
                "image_url": image_url,
                "published_at": published_at,
                "source": source
            })
        return articles
    except Exception as e:
        import logging
        logging.warning(f"Error fetching RSS: {e}")
        return []

async def get_rss_article_by_id(article_id: str, user_id: str, db: AsyncSession):
    category = "daily"
    idx = 0
    if article_id and "_" in article_id:
        parts = article_id.split("_")
        category = parts[0]
        try:
            idx = int(parts[1])
        except ValueError:
            pass
            
    url = RSS_SOURCES.get(category.lower(), RSS_SOURCES["daily"])
    loop = asyncio.get_running_loop()
    articles = await loop.run_in_executor(None, _fetch_rss_sync, url, category)
    
    bookmark_result = await db.execute(
        select(NewsBookmark).where(NewsBookmark.user_id == user_id, NewsBookmark.article_id == article_id)
    )
    is_bookmarked = bookmark_result.scalar_one_or_none() is not None
    
    if articles and 0 <= idx < len(articles):
        art = articles[idx]
        return {
            "id": article_id,
            "title": art["title"],
            "category": art["category"],
            "summary": art["summary"],
            "url": art["url"],
            "image_url": art["image_url"],
            "published_at": art["published_at"],
            "source": art["source"],
            "is_bookmarked": is_bookmarked
        }
    
    return {
        "id": article_id,
        "title": "Selected News Story",
        "category": category.title(),
        "summary": "This article summary is temporarily unavailable.",
        "url": "https://news.google.com",
        "image_url": None,
        "published_at": datetime.utcnow().isoformat(),
        "source": "News",
        "is_bookmarked": is_bookmarked
    }

class BriefingService:
    @classmethod
    async def generate_morning_briefing(cls, db: AsyncSession, user: User) -> str:
        """Generates a text summary for the Morning Briefing."""
        from datetime import datetime, time
        from models.database import TimelineEvent, Task
        
        today_date = datetime.now().strftime("%Y-%m-%d")
        today_start = datetime.combine(datetime.now().date(), time.min)
        today_end = datetime.combine(datetime.now().date(), time.max)
        
        # 1. Timeline Events
        timeline_result = await db.execute(
            select(TimelineEvent).where(
                TimelineEvent.user_id == user.id,
                TimelineEvent.start_time >= today_start,
                TimelineEvent.start_time <= today_end
            ).order_by(TimelineEvent.start_time)
        )
        timeline_events = timeline_result.scalars().all()
        
        # 2. Tasks
        tasks_result = await db.execute(
            select(Task).where(
                Task.user_id == user.id,
                Task.status.in_(["active", "pending", "in_progress", "overdue"])
            )
        )
        active_tasks = tasks_result.scalars().all()
        
        today_tasks = []
        for t in active_tasks:
            due_date = getattr(t, "due_date", None) or (t.deadline.strftime("%Y-%m-%d") if t.deadline else None)
            status = t.status
            if status == "active" and t.deadline and t.deadline < datetime.utcnow():
                status = "overdue"
            if due_date == today_date or status == "overdue":
                today_tasks.append(t)

        first_name = (user.full_name or user.username or "there").split()[0]
        greeting = f"Good morning, {first_name}! Here's your briefing for today."
        
        sections = []
        
        # Timeline Section
        if timeline_events:
            timeline_str = "📅 **Today's Schedule:**\n"
            for ev in timeline_events:
                icon = getattr(ev, "icon", None) or "•"
                travel_time_minutes = getattr(ev, "travel_time_minutes", None)
                travel = f" (leaves {travel_time_minutes}m before)" if travel_time_minutes else ""
                location_label = getattr(ev, "location_label", None)
                loc = f" at {location_label}" if location_label else ""
                event_time = getattr(ev, "event_time", None) or (ev.start_time.strftime("%I:%M %p") if ev.start_time else "All Day")
                timeline_str += f"- {event_time} {icon} {ev.title}{loc}{travel}\n"
            sections.append(timeline_str)
        else:
            sections.append("📅 Your schedule is completely clear today.")

        # Tasks Section
        if today_tasks:
            overdue = []
            due_today = []
            for t in today_tasks:
                status = t.status
                if status == "active" and t.deadline and t.deadline < datetime.utcnow():
                    status = "overdue"
                if status == "overdue":
                    overdue.append(t)
                else:
                    due_today.append(t)
            
            task_str = "📝 **Action Items:**\n"
            if overdue:
                task_str += f"You have {len(overdue)} overdue tasks that need attention.\n"
            if due_today:
                for t in due_today:
                    due_time = getattr(t, "due_time", None) or (t.deadline.strftime("%I:%M %p") if t.deadline else "")
                    time_str = f" by {due_time}" if due_time else ""
                    task_str += f"- [ ] {t.title}{time_str}\n"
            sections.append(task_str)
        
        final_briefing = greeting + "\n\n" + "\n\n".join(sections)
        return final_briefing

@router.get("")
async def get_news(category: str = "daily", lang: str = "en", user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    url = RSS_SOURCES.get(category.lower(), RSS_SOURCES["daily"])
    if lang == "ml":
        url = url.replace("hl=en-IN&gl=IN&ceid=IN:en", "hl=ml&gl=IN&ceid=IN:ml")
        
    loop = asyncio.get_running_loop()
    articles = await loop.run_in_executor(None, _fetch_rss_sync, url, category)
    
    bookmark_result = await db.execute(
        select(NewsBookmark).where(NewsBookmark.user_id == user.id)
    )
    bookmarked_ids = set(bm.article_id for bm in bookmark_result.scalars().all())
    
    for a in articles:
        a["is_bookmarked"] = a["id"] in bookmarked_ids
        
    return articles

@router.get("/briefing")
async def get_briefing(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    loop = asyncio.get_running_loop()
    daily_articles = await loop.run_in_executor(None, _fetch_rss_sync, RSS_SOURCES["daily"], "daily")
    kerala_articles = await loop.run_in_executor(None, _fetch_rss_sync, RSS_SOURCES["kerala"], "kerala")
    
    top_headlines = [a["title"] for a in daily_articles[:5]]
    kerala_headlines = [a["title"] for a in kerala_articles[:2]]
    
    briefing_text = await BriefingService.generate_morning_briefing(db, user)
    
    voice_script = briefing_text.replace("**", "").replace("#", "")
    if top_headlines:
        voice_script += f"\n\nHere are the top headlines for today: {'. '.join(top_headlines)}."
    if kerala_headlines:
        voice_script += f"\n\nRegional news from Kerala: {'. '.join(kerala_headlines)}."
    voice_script += f"\n\nQuote of the day: {QUOTE_OF_THE_DAY}"
    
    today_str = datetime.utcnow().strftime("%A, %B %d, %Y")
    return {
        "user_name": user.full_name or user.username,
        "date_str": today_str,
        "voice_script": voice_script,
        "text_briefing": briefing_text,
        "quote_of_the_day": QUOTE_OF_THE_DAY,
        "top_headlines": top_headlines,
        "kerala_headlines": kerala_headlines,
        "task_count": len(top_headlines),
        "reminder_count": len(kerala_headlines)
    }

# ─── New Spec Router Endpoints ───────────────────────────────────────────────

@router.get("/daily")
async def get_daily_brief_endpoint(db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Returns today's Daily Brief grouped by category."""
    loop = asyncio.get_running_loop()
    briefs = await loop.run_in_executor(None, _fetch_rss_sync, RSS_SOURCES["daily"], "daily")
    
    grouped = {}
    for art in briefs:
        cat = art.get("category") or "Top Headlines"
        if cat not in grouped:
            grouped[cat] = []
        grouped[cat].append(art)
        
    return {
        "date_str": datetime.utcnow().strftime("%A, %B %d, %Y"),
        "headline": "Today's Digital Newspaper — Daily Briefing",
        "categories": grouped
    }

@router.get("/live")
async def get_live_news_endpoint(
    category: str = Query(None),
    limit: int = Query(40, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Returns latest live articles refreshed dynamically."""
    cat_key = category or "live"
    url = RSS_SOURCES.get(cat_key.lower(), RSS_SOURCES["live"])
    loop = asyncio.get_running_loop()
    articles = await loop.run_in_executor(None, _fetch_rss_sync, url, cat_key)
    
    bookmark_result = await db.execute(
        select(NewsBookmark).where(NewsBookmark.user_id == current_user.id)
    )
    bookmarked_ids = set(bm.article_id for bm in bookmark_result.scalars().all())
    
    for a in articles:
        a["is_bookmarked"] = a["id"] in bookmarked_ids
        
    return articles[:limit]

@router.get("/kerala")
async def get_kerala_news_endpoint(
    subcategory: str = Query(None),
    limit: int = Query(30, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Returns dedicated Kerala regional and district news feed."""
    loop = asyncio.get_running_loop()
    articles = await loop.run_in_executor(None, _fetch_rss_sync, RSS_SOURCES["kerala"], "kerala")
    
    if subcategory and subcategory.lower() != "all":
        articles = [a for a in articles if subcategory.lower() in a["title"].lower() or subcategory.lower() in a["summary"].lower()]
        
    bookmark_result = await db.execute(
        select(NewsBookmark).where(NewsBookmark.user_id == current_user.id)
    )
    bookmarked_ids = set(bm.article_id for bm in bookmark_result.scalars().all())
    
    for a in articles:
        a["is_bookmarked"] = a["id"] in bookmarked_ids
        
    return articles[:limit]

@router.get("/category/{category}")
async def get_news_by_category_endpoint(
    category: str,
    limit: int = Query(30, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Returns news filtered by category."""
    url = RSS_SOURCES.get(category.lower(), RSS_SOURCES["daily"])
    loop = asyncio.get_running_loop()
    articles = await loop.run_in_executor(None, _fetch_rss_sync, url, category)
    
    bookmark_result = await db.execute(
        select(NewsBookmark).where(NewsBookmark.user_id == current_user.id)
    )
    bookmarked_ids = set(bm.article_id for bm in bookmark_result.scalars().all())
    
    for a in articles:
        a["is_bookmarked"] = a["id"] in bookmarked_ids
        
    return articles[:limit]

@router.get("/article/{article_id}")
async def get_article_by_id_endpoint(
    article_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Returns full article details with AI takeaways and bookmark state."""
    return await get_rss_article_by_id(article_id, current_user.id, db)

@router.post("/bookmark")
async def add_bookmark_endpoint(
    payload: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Saves article to user bookmarks."""
    article_id = payload.get("article_id")
    if not article_id:
        raise HTTPException(status_code=400, detail="article_id required")
        
    result = await db.execute(
        select(NewsBookmark).where(NewsBookmark.user_id == current_user.id, NewsBookmark.article_id == article_id)
    )
    existing = result.scalar_one_or_none()
    
    if not existing:
        bm = NewsBookmark(id=str(uuid.uuid4()), user_id=current_user.id, article_id=article_id)
        db.add(bm)
        await db.commit()
        
    return {"article_id": article_id, "is_bookmarked": True}

@router.delete("/bookmark/{article_id}")
async def remove_bookmark_endpoint(
    article_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Removes article from user bookmarks."""
    await db.execute(
        sqldelete(NewsBookmark).where(NewsBookmark.user_id == current_user.id, NewsBookmark.article_id == article_id)
    )
    await db.commit()
    return {"article_id": article_id, "is_bookmarked": False}

@router.get("/recommended")
async def get_recommended_news_endpoint(
    limit: int = Query(20, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Returns interest-based news recommendations."""
    loc = current_user.location or "Global"
    # Format the location into the recommended query
    url = RSS_SOURCES["recommended"].replace("{}", urllib.parse.quote(loc))
    loop = asyncio.get_running_loop()
    articles = await loop.run_in_executor(None, _fetch_rss_sync, url, "recommended")
    
    bookmark_result = await db.execute(
        select(NewsBookmark).where(NewsBookmark.user_id == current_user.id)
    )
    bookmarked_ids = set(bm.article_id for bm in bookmark_result.scalars().all())
    
    for a in articles:
        a["is_bookmarked"] = a["id"] in bookmarked_ids
        
    return articles[:limit]

@router.post("/ask-ai")
async def ask_rose_ai_about_news_endpoint(
    payload: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Contextual Ask ROSE Q&A for selected news story."""
    article_id = payload.get("article_id")
    user_question = payload.get("user_question", "")
    
    category = "daily"
    idx = 0
    if article_id and "_" in article_id:
        parts = article_id.split("_")
        category = parts[0]
        try:
            idx = int(parts[1])
        except ValueError:
            pass
            
    url = RSS_SOURCES.get(category.lower(), RSS_SOURCES["daily"])
    loop = asyncio.get_running_loop()
    articles = await loop.run_in_executor(None, _fetch_rss_sync, url, category)
    
    title = "Selected Story"
    summary = "Story details unavailable"
    link = "https://news.google.com"
    if articles and 0 <= idx < len(articles):
        title = articles[idx]["title"]
        summary = articles[idx]["summary"]
        link = articles[idx]["url"]
        
    prompt = f"The user is asking a question about this news article: '{title}'.\nSummary: {summary}\n\nQuestion: {user_question}"
    system = "You are ROSE, an AI personal assistant. Provide a concise, smart answer."
    
    _llm = HybridLLMClient()
    answer = await _llm.generate(prompt, system=system)
    
    return {
        "article_id": article_id,
        "answer": answer,
        "sources": [link]
    }

@router.get("/morning-briefing")
async def get_morning_briefing_endpoint(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Generates morning briefing script combining weather, headlines, schedule, and reminders."""
    return await get_briefing(current_user, db)
