"""
Web search for ROSE — uses DuckDuckGo + Wikipedia + Google News RSS for real,
fresh facts. No hardcoded answers: every result comes from a live HTTP fetch.
"""
import asyncio
import json
import os
import re
import ssl
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from loguru import logger


_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def _safe_ctx() -> ssl.SSLContext:
    """TLS context for scraping Google News / Wikipedia / DuckDuckGo.

    Certificates are verified normally. Only when `ROSE_INSECURE_SSL=1` is set
    (e.g. a corporate proxy with a private CA) is verification relaxed.
    """
    if os.environ.get("ROSE_INSECURE_SSL", "").strip().lower() in ("1", "true", "yes"):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    return ssl.create_default_context()


def _fetch_url(url: str, params: dict | None = None, timeout: int = 8) -> str:
    """Synchronous GET; safe in asyncio.to_thread."""
    if params:
        q = urllib.parse.urlencode(params)
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}{q}"
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept-Language": "en-US,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout, context=_safe_ctx()) as r:
        return r.read().decode("utf-8", "ignore")


def _search_duckduckgo(query: str, max_results: int = 4) -> list[str]:
    """Fetch snippets from DuckDuckGo HTML endpoint."""
    try:
        body = urllib.parse.urlencode({"q": query}).encode()
        req = urllib.request.Request(
            "https://html.duckduckgo.com/html/",
            data=body,
            headers={"User-Agent": _UA, "Accept-Language": "en-US,en;q=0.8"},
        )
        with urllib.request.urlopen(req, timeout=8, context=_safe_ctx()) as r:
            html = r.read().decode("utf-8", "ignore")
        snippets = re.findall(r'<a class="result__snippet[^>]*>([\s\S]*?)</a>', html)
        out = []
        for s in snippets[:max_results]:
            clean = re.sub(r"<.*?>", "", s)
            clean = clean.replace("&quot;", '"').replace("&#039;", "'").replace("&#x27;", "'").strip()
            if clean:
                out.append(clean)
        return out
    except Exception as e:
        logger.debug(f"DDG search failed: {e}")
        return []


def _search_duckduckgo_lite(query: str, max_results: int = 4) -> list[str]:
    """Fallback: lite.duckduckgo.com — returns redirect-style HTML."""
    try:
        body = urllib.parse.urlencode({"q": query, "kl": "us-en"}).encode()
        req = urllib.request.Request(
            "https://lite.duckduckgo.com/lite/",
            data=body,
            headers={"User-Agent": _UA, "Accept-Language": "en-US,en;q=0.8"},
        )
        with urllib.request.urlopen(req, timeout=8, context=_safe_ctx()) as r:
            html = r.read().decode("utf-8", "ignore")
        # Lite page uses td.result-snippet for snippets
        snippets = re.findall(r'<td class="result-snippet"[^>]*>([\s\S]*?)</td>', html)
        if not snippets:
            snippets = re.findall(r'class="result-snippet[^"]*"[^>]*>([\s\S]*?)</a>', html)
        out = []
        for s in snippets[:max_results]:
            clean = re.sub(r"<.*?>", "", s)
            clean = clean.replace("&quot;", '"').replace("&#039;", "'").replace("&#x27;", "'").strip()
            if clean:
                out.append(clean)
        return out
    except Exception as e:
        logger.debug(f"DDG lite search failed: {e}")
        return []


def _search_wikipedia(query: str, max_results: int = 2) -> list[str]:
    """Wikipedia search API."""
    try:
        html = _fetch_url(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "utf8": "",
                "format": "json",
                "srlimit": str(max_results),
            },
        )
        data = json.loads(html)
        out = []
        for item in data.get("query", {}).get("search", []):
            title = item.get("title", "")
            raw = item.get("snippet", "")
            clean = re.sub(r"<.*?>", "", raw).replace("&quot;", '"').replace("&#039;", "'").replace("&#x27;", "'").strip()
            if clean:
                out.append(f"[Wikipedia: {title}] {clean}")
        return out
    except Exception as e:
        logger.debug(f"Wikipedia search failed: {e}")
        return []


def _search_google_news(query: str, max_results: int = 3) -> list[str]:
    """Google News RSS — useful for time-sensitive office-holder questions."""
    try:
        html = _fetch_url(
            "https://news.google.com/rss/search",
            params={"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"},
        )
        root = ET.fromstring(html)
        items = []
        for it in root.findall(".//item")[:max_results]:
            title = (it.findtext("title") or "").strip()
            if title:
                items.append(title)
        return items
    except Exception as e:
        logger.debug(f"Google News search failed: {e}")
        return []


# Queries about current holders/events benefit from pinning the current year in
# the search. Evergreen factual questions ("highest mountain in the world") are
# actively HARMED by the year suffix — providers stop matching. This is what
# made "some" factual searches come back empty.
_TIME_SENSITIVE_HINTS = (
    "prime minister", "chief minister", "president", "governor", "minister",
    "who is", "who was", "who won", "who became", "election", "current",
    "today", "yesterday", "tomorrow", "latest", "this week", "this month",
    "score", "scores", "weather", "forecast", "stock", "market", "price",
    "rate", "winner", "match", "champion", "cabinet", "budget", "cricket",
    "news", "happening", "trending", "breaking",
)


def _is_time_sensitive_query(query: str) -> bool:
    q = query.lower()
    return any(h in q for h in _TIME_SENSITIVE_HINTS)


# Plain noun-phrase factual questions don't contain interrogative words
# ("highest mountain in the world", "capital of france", "first president of
# india"). These patterns catch them so keyword detection stops missing facts.
_FACT_REGEX = re.compile(
    r"\b(highest|lowest|largest|smallest|biggest|tallest|shortest|longest|"
    r"fastest|slowest|oldest|newest|deepest|richest|poorest|most populous|"
    r"most expensive|most powerful|most visited)\b"
    r"|"  # superlative ("highest mountain")
    r"\b(capital|population|founder|inventor|invented|discovered|located|"
    r"founded|established|height|length|width|depth|area|distance|currency|"
    r"official language|national day|birthday of|date of birth|history of|"
    r"record|champion|winner of|result of|score of)\b"
    r"|"  # fact attribute ("capital of", "founder of"...)
    r"\b(in the world|of (?:india|kerala|america|usa|uk|china|japan|france|"
    r"germany|russia|australia|canada|england|spain|italy|brazil|pakistan|"
    r"bangladesh|nepal|dubai|korea|israel|egypt|turkey|mexico))\b",
    re.IGNORECASE,
)


def _is_factual_phrase(text: str) -> bool:
    return bool(_FACT_REGEX.search(text))


def _clean_search_query(content: str) -> str:
    """Reduce a question to its searchable subject phrase."""
    query = re.sub(r"^\[Context\s*-\s*[^\]]+\]\s*", "", content, flags=re.IGNORECASE).strip()
    lowered = query.lower()

    noise_prefixes = [
        "can you tell me", "could you tell me", "do you know", "do you remember",
        "please tell me", "tell me", "i want to know", "i'd like to know",
        "i would like to know", "who is", "who was", "who are", "who were",
        "who became", "who's the", "what is", "what was", "what are", "what's",
        "which is", "which are", "when is", "when was", "where is", "how is",
        "find out", "look up", "search for", "google",
    ]
    for noise in noise_prefixes:
        if lowered.startswith(noise):
            query = query[len(noise):].strip()
            lowered = query.lower()
            break

    while query and (query[0] in " .,:;!?\"'`~@#$%^&*()" or lowered.startswith(("the ", "a ", "an ", "of "))):
        if query[0] in " .,:;!?\"'`~@#$%^&*()":
            query = query[1:].strip()
        else:
            stripped = False
            for w in ("the ", "a ", "an ", "of "):
                if lowered.startswith(w):
                    query = query[len(w):].strip()
                    stripped = True
                    break
            if not stripped:
                break
        lowered = query.lower()

    if not query:
        query = content.strip()

    # Expand common abbreviations
    expansions = [
        (r"\bcm\b", "chief minister"),
        (r"\bpm\b", "prime minister"),
        (r"\bcmo\b", "chief minister"),
        (r"\bmla\b", "member of legislative assembly"),
        (r"\bmp\b", "member of parliament"),
        (r"\bvp\b", "vice president"),
    ]
    for pattern, repl in expansions:
        query = re.sub(pattern, repl, query, flags=re.IGNORECASE)

    # Only pin the current year for TIME-SENSITIVE topics (office holders,
    # news, scores, elections...). Evergreen fact questions are actively harmed
    # by appending the year — Wikipedia/DuckDuckGo stop matching — which was a
    # cause of "web search sometimes returns nothing" for factual queries.
    if _is_time_sensitive_query(query):
        year = str(datetime.now().year)
        if year not in query:
            query = f"{query} {year}"
    return query


def _should_web_search(text: str) -> bool:
    """Heuristic: does this need live web search?"""
    lowered = text.lower().strip()
    if len(lowered) < 4:
        return False

    # Skip pure small-talk / task creation
    task_creation_triggers = (
        "remind me", "set a reminder", "create a task", "add a task",
        "call me", "schedule a call", "add to my", "log this",
    )
    if any(t in lowered for t in task_creation_triggers):
        return False

    # Skip voice / audio connectivity check-ins (common in live phone calls)
    audio_checkins = (
        "are you hearing", "are you listening", "can you hear me", "can you hear",
        "do you hear me", "hear what i am saying", "hear what i'm saying",
        "here what i am saying", "here what i'm saying", "are you there",
        "you there", "can you speak", "are you online", "testing testing",
        "mic check", "testing 1 2 3", "can you understand me",
    )
    if any(c in lowered for c in audio_checkins):
        return False

    # "What's the date/time?" is answered from the live clock in the prompt —
    # a web search would only waste seconds.
    from core.context.live_context import is_datetime_question
    if is_datetime_question(text):
        return False

    # Dated facts ("BRICS summit 2026", "who won the 2026 election") MUST be
    # searched: the model's training data cannot know them.
    if re.search(r"\b(?:19|20)\d{2}\b", lowered) and re.search(
        r"\b(who|which|what|when|where|why|how|won|winner|winning|host|hosts|"
        r"hosting|hosted|held|result|results|champion|schedule|final|venue)\b",
        lowered,
    ):
        return True

    # Event/host/schedule questions are time-sensitive even without a year.
    event_hints = (
        "hosting", "host the", "hosts the", "host country", "venue", "held in",
        "will be held", "summit", "olympics", "world cup", "tournament",
        "which country", "which city", "which team", "which state",
        "release date", "launch date", "price of", "how much is", "where will",
        "who is hosting", "headlines", "briefing", "what happened",
    )
    if any(h in lowered for h in event_hints):
        return True

    substring_hints = (
        "news", "latest", "current", "happening", "trending", "breaking",
        "election", "weather", "forecast", "stock", "market", "share price",
        "live", "update", "recent", "who won", "who is leading",
        "this week", "this month", "as of now", "right now", "nowadays",
        "chief minister", "prime minister", "vice president", "vice-president",
        "governor", "chancellor", "secretary of state", "foreign minister",
        "supreme court", "who is", "who was", "who is the", "who are the",
        "who became", "what is", "what are", "what is the", "what year",
        "what day", "when is", "when was", "when did", "when does", "when will",
        "where is", "why is", "why did", "why does", "why was",
        "which ", "which is", "which was", "which country", "which city", "which state",
        "how is", "how many", "how much", "how tall", "how long", "how far",
        "how old", "how big", "how fast", "how heavy", "how does", "how do",
        "explain", "tell me about", "what happened", "what is happening",
        "definition of", "difference between", "distance between",
        "currency of", "language of", "today", "yesterday", "tomorrow",
        "gold", "price", "rate", "score", "scores", "cricket", "match", "won", "winner",
        "population of", "capital of", "founded", "who founded",
        "president of", "minister of", "ceo of", "founder of",
    )
    # Small-talk phrases that contain search hints but are NOT factual queries.
    # These phrases contain substrings that would otherwise trigger web search,
    # so they must be excluded first.
    smalltalk = (
        "how are you", "how are you doing", "how's it going", "how is it going",
        "how is your day", "how was your day", "how is everything",
        "how are things", "what's up", "what is up", "how do you do",
        "how is your", "how's your", "how was your", "what's your",
        "who is your", "who's your", "who are your", "what is your",
        "what's going", "what is going", "how's it", "how is it",
        "what's new", "what is new", "how's life", "how is life",
        "what's the matter", "what is the matter", "how's that", "how is that",
        "that's interesting", "that is interesting", "that's cool", "that is cool",
        "tell me about yourself", "who are you", "what are you",
    )
    if any(st in lowered for st in smalltalk):
        return False
    if any(h in lowered for h in substring_hints):
        return True
    # Catch plain noun-phrase factual questions that have no interrogative word
    # (e.g. "highest mountain in the world", "capital of france").
    if _is_factual_phrase(lowered):
        return True

    word_hints = r"\b(cm|pm|c\.m\.|p\.m\.|ceo|cmo|president|minister|mayor|mla|mp|monarch|ruling|budget)\b"
    if re.search(word_hints, lowered):
        return True

    return False


_searxng_dead_until = 0.0

def _search_searxng(query: str, max_results: int = 5, categories: str = "") -> dict:
    """
    Primary Search: SearXNG JSON API.
    Returns {"structured": [dict...], "text": "..."} or {} if failed.
    """
    global _searxng_dead_until
    import os
    import time
    import json
    import urllib.request
    import urllib.parse

    if time.monotonic() < _searxng_dead_until:
        return {}

    searxng_url = os.environ.get("ROSE_SEARXNG_URL", "").strip()
    if not searxng_url:
        return {}
        
    try:
        params = {
            "q": query,
            "format": "json",
        }
        if categories:
            params["categories"] = categories
            
        url = f"{searxng_url.rstrip('/')}/search?{urllib.parse.urlencode(params)}"
        logger.info(f"[SEARXNG] Searching: {query}")
        logger.info(f"[SEARXNG] GET {url}")
        
        req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept-Language": "en-US,en;q=0.8"})
        # 1.5s timeout: if SearXNG is down, fail fast so DuckDuckGo / Wikipedia take over immediately
        with urllib.request.urlopen(req, timeout=1.5, context=_safe_ctx()) as r:
            data = json.loads(r.read().decode("utf-8", "ignore"))
            
        results_count = len(data.get("results", []))
        logger.info(f"[SEARXNG] Received {results_count} results")
            
        structured = []
        text_snippets = []
        for res in data.get("results", [])[:max_results]:
            item = {
                "title": res.get("title", ""),
                "url": res.get("url", ""),
                "snippet": res.get("content", ""),
                "image_url": res.get("img_src", ""),
                "price": res.get("price", "")
            }
            structured.append(item)
            # Remove empty values from snippets
            snip_text = item['snippet'] or ""
            price_text = f" [Price: {item['price']}]" if item['price'] else ""
            text_snippets.append(f"- {item['title']}{price_text}: {snip_text} (Source: {item['url']})")
            
        return {
            "structured": structured,
            "text": "\\n".join(text_snippets)
        }
    except Exception as e:
        logger.warning(f"SearXNG search failed: {e}")
        # Put SearXNG on 60-second cooldown so subsequent queries do not pay the connection penalty
        _searxng_dead_until = time.monotonic() + 60.0
        return {}

async def search_web(text: str, max_results: int = 5, intent_data: dict | None = None) -> str | tuple[str, list]:
    """
    Run a real web search and return a consolidated text block for the LLM.
    If intent_data is provided (from NLU), returns (text_block, structured_results_list).
    
    Provider order:
      1. SearXNG JSON API (Primary)
      2. Ollama Cloud Web Search (preferred when OLLAMA_API_KEY is set)
      3. Local fallback: DuckDuckGo + DuckDuckGo Lite + Wikipedia + Google News
    """
    is_search = _should_web_search(text)
    if intent_data and intent_data.get("intent") in ("WEB_SEARCH", "SHOPPING_SEARCH", "IMAGE_SEARCH"):
        is_search = True
        
    if not is_search:
        return ("", []) if intent_data else ""

    query = _clean_search_query(text)
    if intent_data and intent_data.get("parameters", {}).get("query"):
        query = intent_data["parameters"]["query"]

    if not query:
        return ("", []) if intent_data else ""

    # ── 0. Try SearXNG first (New Primary) ──────────────────────────────────
    categories = ""
    if intent_data and intent_data.get("intent") == "IMAGE_SEARCH":
        categories = "images"
    elif intent_data and intent_data.get("intent") == "SHOPPING_SEARCH":
        # Usually web is fine, but we can pass IT if we enable it
        pass

    import asyncio
    
    searxng_url = os.environ.get("ROSE_SEARXNG_URL", "").strip()
    if not searxng_url:
        logger.debug("[SEARXNG] ROSE_SEARXNG_URL not set in .env. Skipping SearXNG and falling back to DDG.")
    else:
        searxng_res = await asyncio.to_thread(_search_searxng, query, max_results, categories)
        if searxng_res and searxng_res.get("text"):
            timestamp = datetime.now().strftime("%A %d %b %Y at %I:%M %p")
            header = (
                f"━━━ VERIFIED FACTUAL DATA for '{query}' ━━━\\n"
                "Use the information below to answer the user.\\n"
                f"CRITICAL TIMELINE RULE: The current year is {datetime.now().year}. You must translate old tenses to the present reality. If a snippet from a past year says an event 'will take place', output 'took place'.\\n"
                "If the information below does not contain the answer, say exactly: 'I couldn't verify that right now.'"
            )
            block = header + "\\n\\nLive Web Search Results:\\n" + searxng_res["text"]
            
            return (block, searxng_res["structured"]) if intent_data else block
        else:
            logger.warning("[SEARXNG] SearXNG returned empty results for this query. Falling back to local scrapers.")

    # ── 2. Local fallback (DuckDuckGo / Wikipedia / News) ────────────────────
    providers = {
        "ddg": asyncio.ensure_future(asyncio.to_thread(_search_duckduckgo, query, 4)),
        "lite": asyncio.ensure_future(asyncio.to_thread(_search_duckduckgo_lite, query, 4)),
        "wiki": asyncio.ensure_future(asyncio.to_thread(_search_wikipedia, query, 2)),
        "news": asyncio.ensure_future(asyncio.to_thread(_search_google_news, query, 3)),
    }
    done, _pending = await asyncio.wait(providers.values(), timeout=9.0)

    ddg: list[str] = []
    lite: list[str] = []
    wiki: list[str] = []
    news: list[str] = []
    for fut in done:
        try:
            value = fut.result()
        except Exception:
            value = []
        if not isinstance(value, list):
            value = []
        name = next(n for n, f in providers.items() if f is fut)
        if name == "ddg":
            ddg = value
        elif name == "lite":
            lite = value
        elif name == "wiki":
            wiki = value
        elif name == "news":
            news = value

    sections: list[str] = []

    web_hits: list[str] = []
    if isinstance(ddg, list):
        web_hits.extend(ddg)
    if isinstance(lite, list):
        web_hits.extend(lite)
    if web_hits:
        sections.append("Live Web Search Results:\n- " + "\n- ".join(web_hits[:6]))

    if isinstance(wiki, list) and wiki:
        sections.append("Wikipedia Reference:\n- " + "\n- ".join(wiki))

    if isinstance(news, list) and news:
        sections.append("Latest News Headlines:\n- " + "\n- ".join(news))

    if not sections:
        return ("", []) if intent_data else ""

    timestamp = datetime.now().strftime("%A %d %b %Y at %I:%M %p")
    header = (
        f"━━━ VERIFIED FACTUAL DATA for '{query}' ━━━\n"
        "Use the information below to answer the user.\n"
        f"CRITICAL TIMELINE RULE: The current year is {datetime.now().year}. You must translate old tenses to the present reality. If a snippet from a past year says an event 'will take place', output 'took place'.\n"
        "If the information below does not contain the answer, say exactly: 'I couldn't verify that right now.'"
    )
    block = header + "\n\n" + "\n\n".join(sections)
    return (block, []) if intent_data else block


# ─── Direct answers (pure office-holder / factual questions) ─────────────────
# Search results arrive as display lines such as:
#   "- [Wikipedia: Chief Minister of Kerala] The Chief Minister of Kerala is ..."
#   "- https://en.wikipedia.org/wiki/Kerala - Kerala is a state on the Malabar ..."
#   "- Kerala CM Pinarayi Vijayan announces ..."        (Google News headline)
#   "- Title (https://site)" + indented snippet         (Ollama web search)
# Joining the first two lines produced garbled, mid-sentence-truncated answers
# (a Wikipedia office article glued to an unrelated election article), so each
# line is cleaned, scored on how well it actually answers the question, and only
# complete sentences are emitted.

_RESULT_MARKER_RE = re.compile(
    r"\[(?:Wikipedia|Web|Web Search|News|Source|Result)[^\]]*\]", re.IGNORECASE
)
_RESULT_URL_PREFIX_RE = re.compile(r"^https?://\S+\s*[-\u2013\u2014:]\s*")
_RESULT_URL_SUFFIX_RE = re.compile(r"\s*\(https?://[^)]*\)\s*$")
# News snippets often end with a publisher breadcrumb ("... - egov.eletsonline.com",
# "... - Wikipedia"). The host part must contain a dot, so normal sentences are
# never touched.
_RESULT_SITE_SUFFIX_RE = re.compile(
    r"(?:\s+[-\u2013\u2014]\s+(?:Wikipedia|Britannica|Encyclopaedia Britannica)\s*\.?\s*"
    r"|\s+[-\u2013\u2014]\s+[\w-]+(?:\.[\w-]+)*\.[a-z]{2,3}(?:\.[a-z]{2})?\.?\s*)$",
    re.IGNORECASE,
)
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
_PROPER_NAME_RE = re.compile(r"\b([A-Z][a-z]{2,})\b")

# A snippet the provider cut off usually ends in a function word or a single
# initial ("... Chief Minister V. D.") — never a usable headline.
_DANGLING_TAIL_RE = re.compile(
    r"(?:\b(?:of|and|the|to|in|on|for|with|from|by|at|as|is|was|were|be|a|an)"
    r"|[A-Z]\.?)$"
)

# Capitalised words that never identify the ANSWER (offices, organisations,
# generic nouns, months). Without this list "The Chief Minister of Kerala is the
# head of government..." outscores the sentence that names the actual person.
_NAME_STOPWORDS = {
    "the", "this", "that", "these", "those", "there", "their", "they", "them",
    "chief", "minister", "prime", "president", "governor", "deputy", "state",
    "government", "indian", "india", "union", "national", "assembly",
    "legislative", "election", "commission", "party", "council", "court",
    "house", "department", "office", "act", "article", "constitution",
    "politics", "political", "leader", "member", "secretary", "cabinet",
    "wikipedia", "web", "news", "headlines", "live", "search", "results",
    "ministers", "cabinets", "list", "lists", "total", "according",
    # Navigation / promo junk that websites ship inside snippets.
    "check", "read", "view", "click", "here", "more", "get", "find", "full",
    "history", "details", "information", "official", "website", "home",
    "menu", "page", "pages", "site", "about", "contact", "share", "updated",
    # Institutions / blurb nouns that are not a person's name.
    "united", "states", "electoral", "college", "republic", "nation", "country",
    "america", "american", "democratic", "republican", "congress", "senate",
    "parliament", "supreme", "federal", "central", "ministry", "secretariat",
    "administration", "agency", "bureau", "committee", "board", "trust",
    "foundation", "university", "institute", "school", "section", "general",
    "head", "vice", "acting", "interim", "caretaker", "chairman", "chairperson",
    "january", "february", "march", "april", "june", "july", "august",
    "september", "october", "november", "december", "monday", "tuesday",
    "wednesday", "thursday", "friday", "saturday", "sunday",
}

_ANSWER_VERBS = (
    " is the ", " is a ", " is an ", " are the ", " was the ", " was a ",
    " became ", " has been ", " have been ", " serves as ", " sworn in ",
    " appointed ", " elected ", " currently ", " incumbent ",
    " take oath ", " takes oath ", " to take ", " set to ", " will be the ",
)

# Appointment headlines ("X to take oath as Chief Minister") ARE answers, even
# though they carry no linking verb. Kept to headline-only forms: a descriptive
# "indirectly elected to a four-year term" must NOT count as an answer.
_APPOINTMENT_PHRASES = (
    "take oath", "takes oath", "sworn in", "appointed as", "elected as",
    "named as", "set to become", "becomes the", "to be the", "will be the",
)

# Snippets about an upcoming election/schedule never answer "who is ...".
_NOISE_PHRASES = (
    "election commission", "announced the schedule", "will be held",
    "polls will", "polling", "results will be", "seat sharing",
)

# Sentences that talk about someone LEAVING office answer "who WAS", not "who is".
_NEGATIVE_CONTEXT = (
    "ended", "resigned", "resigns", "quit", "stepping down", "stepped down",
    "defeated", "lost the", "former ", "late ",
)

# Media results that merely share the queried word ("The American President",
# the 1995 film) are never answers to "who is the president".
_MEDIA_NOISE = (
    " film", " movie", " television series", " tv series", " album", " song",
    " novel", " directed by", " produced by", " starring", " screenplay",
    " box office", " web series", " documentary",
)


def _office_terms(query: str) -> tuple[str, ...]:
    """Office phrases implied by the question (so the RIGHT sentence wins).

    "who is the CM of Kerala" must prefer a sentence mentioning the Chief
    Minister over an election-report sentence that merely names a politician.
    """
    q = query.lower()
    if "chief minister" in q or re.search(r"\bc\.?m\.?\b", q):
        return ("chief minister", "cm")
    if "prime minister" in q or re.search(r"\bp\.?m\.?\b", q):
        return ("prime minister", "pm")
    if "president" in q:
        return ("president",)
    if "governor" in q:
        return ("governor",)
    if "mayor" in q:
        return ("mayor",)
    return ()


# Publisher names used as a trailing attribution inside snippets. Only these
# (or a "(.gov)" style tag) are stripped, so a dash clause that carries real
# content is never removed.
_PUBLISHER_HINTS = (
    "news", "times", "express", "post", "today", "herald", "tribune", "gazette",
    "journal", "press", "daily", "media", "tv", "live", "network", "reuters",
    "ani", "pti", "ians", "wikipedia", "britannica", "white house", "bbc",
    "cnn", "ndtv", "the hindu", "deccan", "manorama", "asianet", "mathrubhumi",
)


def _strip_publisher_tail(text: str) -> str:
    """Drop a trailing " - <publisher>" attribution (' - The White House (.gov)')."""
    m = re.search(r"\s+[-\u2013\u2014]\s+([A-Z][^-\u2013\u2014]{2,60})$", text)
    if not m:
        return text
    segment = m.group(1).strip().rstrip(".")
    if re.search(r"\(\.\w+\)$", segment) or any(
        h in segment.lower() for h in _PUBLISHER_HINTS
    ):
        return text[: m.start()].rstrip()
    return text


def _clean_result_line(line: str) -> str:
    """Strip bullets, source markers, URLs and indentation from a result line."""
    text = line.strip()
    for bullet in ("- ", "• ", "* "):
        if text.startswith(bullet):
            text = text[len(bullet):].strip()
            break
    text = _RESULT_URL_PREFIX_RE.sub("", text)
    text = _RESULT_URL_SUFFIX_RE.sub("", text)
    text = _RESULT_SITE_SUFFIX_RE.sub("", text)
    text = _strip_publisher_tail(text)
    text = _RESULT_MARKER_RE.sub(" ", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text


def _split_complete_sentences(text: str) -> list[str]:
    """Split into sentences, keeping ONLY complete ones.

    A news headline has no terminal punctuation but is still a complete
    statement, so a long unpunctuated line is kept. A snippet the provider cut
    off mid-sentence ("... This is") is dropped instead of being shown raw.
    """
    text = text.strip()
    # Provider-truncated snippets end in an ellipsis — anything after the last
    # complete sentence is unusable.
    text = re.sub(r"\s*(?:\.\.\.|\u2026)\s*$", "", text)
    out: list[str] = []
    for part in _SENTENCE_RE.split(text):
        part = part.strip()
        if not part or part.endswith(("...", "\u2026")):
            continue
        if part[-1] in ".!?":
            out.append(part)
        elif len(part.split()) >= 5 and not _DANGLING_TAIL_RE.search(part):
            # Unpunctuated but long enough to be a headline.
            out.append(part + ".")
    return out


def _proper_names(text: str, query_tokens: set[str]) -> list[str]:
    """Capitalised words in `text` that are not query words or generic nouns."""
    seen: list[str] = []
    for name in _PROPER_NAME_RE.findall(text):
        low = name.lower()
        if low in _NAME_STOPWORDS or low in query_tokens:
            continue
        if name not in seen:
            seen.append(name)
    return seen


def _score_candidate(text: str, query_tokens: set[str], office_terms: tuple[str, ...] = ()) -> int:
    low = text.lower()
    score = 1
    score += 3 * sum(1 for v in _ANSWER_VERBS if v in low)
    score += 6 * min(len(_proper_names(text, query_tokens)), 2)
    score -= 4 * sum(1 for n in _NOISE_PHRASES if n in low)
    score -= 3 * sum(1 for n in _NEGATIVE_CONTEXT if n in low)
    score -= 6 * sum(1 for n in _MEDIA_NOISE if n in low)
    if office_terms and any(t in low for t in office_terms):
        score += 8
    score += min(len(text) // 100, 3)
    return score


def _pick_answer_sentence(
    text: str,
    query_tokens: set[str],
    office_terms: tuple[str, ...] = (),
    max_chars: int = 320,
) -> str:
    """Return the complete sentence that best carries the answer."""
    sentences = _split_complete_sentences(text)
    if not sentences:
        return ""

    def _sentence_rank(s: str) -> tuple:
        low = s.lower()
        names = _proper_names(s, query_tokens)
        return (
            bool(office_terms) and any(t in low for t in office_terms),
            bool(names),
            sum(1 for v in _ANSWER_VERBS if v in low),
            len(names),
            -sum(1 for n in _NEGATIVE_CONTEXT if n in low),
            sum(1 for t in query_tokens if t in low),
        )

    best = max(sentences, key=_sentence_rank)
    answer = best
    if len(answer) < 80:
        # Very short sentence: add the next one for context when it exists.
        i = sentences.index(best)
        if i + 1 < len(sentences) and len(sentences[i + 1]) < 200:
            answer = f"{answer} {sentences[i + 1]}"

    if len(answer) > max_chars:
        cut = answer[:max_chars]
        for sep in (", ", "; ", ". "):
            if sep in cut:
                cut = cut[: cut.rfind(sep)]
                break
        else:
            cut = cut.rsplit(" ", 1)[0]
        answer = cut.rstrip(" ,;:") + "."
    if answer[-1] not in ".!?":
        answer += "."
    return answer


def _is_answer_like(text: str, query_tokens: set[str], office_terms: tuple[str, ...]) -> bool:
    """True when a snippet could actually answer a 'who is ...' question.

    Rejects navigation/promo text ("Check the current Kerala CM history here")
    and answer-less blurbs, while accepting appointment headlines
    ("X to take oath as Chief Minister") that carry no linking verb.
    """
    low = text.lower()
    if office_terms and not any(t in low for t in office_terms):
        return False
    if any(n in low for n in _MEDIA_NOISE):
        return False
    if _proper_names(text, query_tokens):
        return True
    return any(p in low for p in _APPOINTMENT_PHRASES)


async def get_direct_answer(text: str, block: str | None = None) -> str:
    """Return a clean, COMPLETE answer sentence for a factual question.

    All facts come from the same live web search as search_web(). `block` may be
    an already-fetched search block (the chat handler fetches it once and reuses
    it for both the LLM context and this answer, so the network isn't hit
    twice). Returns "" when no usable snippet exists, so callers fall back to
    the grounded LLM instead of showing a fragment.
    """
    if not block:
        block = await search_web(text)
    if not block:
        return ""

    query_tokens = {t for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) > 2}
    office_terms = _office_terms(text)

    candidates: list[str] = []
    for line in block.splitlines():
        line = line.strip()
        if not line or line.startswith("\u2501"):
            continue
        # Section headers ("Wikipedia Reference:", "Latest News Headlines:").
        if line.endswith(":") and not line.startswith("- "):
            continue
        cleaned = _clean_result_line(line)
        if len(cleaned) >= 25:
            candidates.append(cleaned)
    if not candidates:
        return ""

    # A 'who is …' question is only answered by a snippet that names someone
    # (and, when an office is asked about, mentions that office too).
    if re.search(r"\bwho\b", text.lower()):
        usable = [
            c for c in candidates if _is_answer_like(c, query_tokens, office_terms)
        ]
        if not usable:
            return ""
        candidates = usable

    best = max(candidates, key=lambda c: _score_candidate(c, query_tokens, office_terms))
    answer = _pick_answer_sentence(best, query_tokens, office_terms)
    if not answer:
        return ""
    # A "who" answer must actually name someone, otherwise the caller's
    # grounded-LLM fallback is better than a snippet that only describes an
    # office ("The Kerala Cabinet Ministers List 2026 consists of ...").
    if re.search(r"\bwho\b", text.lower()) and not _proper_names(answer, query_tokens):
        return ""
    logger.info(f"[WEB] Direct answer: {answer[:160]}")
    return answer


# Compatibility shims (used elsewhere)
web_search = search_web
web_search_news = search_web
search_web_text = search_web
search_decomposed = search_web
should_web_search = _should_web_search


def format_search_results(results, limit: int = 8):
    if isinstance(results, str):
        return results
    if isinstance(results, list):
        return "\n".join(f"- {r}" for r in results[:limit])
    return str(results)