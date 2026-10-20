"""Debug why search_web returns empty while providers work."""
import asyncio
import sys
sys.path.insert(0, "B:/Rose Final 2026/rose_backend")

import core.llm.web_search as ws


async def main():
    text = "highest mountain in the world"
    print("detect:", ws._should_web_search(text))
    q = ws._clean_search_query(text)
    print("cleaned:", repr(q))

    providers = {
        "ddg": asyncio.ensure_future(asyncio.to_thread(ws._search_duckduckgo, q, 4)),
        "lite": asyncio.ensure_future(asyncio.to_thread(ws._search_duckduckgo_lite, q, 4)),
        "wiki": asyncio.ensure_future(asyncio.to_thread(ws._search_wikipedia, q, 2)),
        "news": asyncio.ensure_future(asyncio.to_thread(ws._search_google_news, q, 3)),
    }
    done, pending = await asyncio.wait(providers.values(), timeout=9.0)
    print("done count:", len(done), "pending:", len(pending))
    for fut in done:
        name = next(n for n, f in providers.items() if f is fut)
        try:
            val = fut.result()
            print(" ", name, "items:", len(val) if isinstance(val, list) else type(val))
        except Exception as e:
            print(" ", name, "EXC:", repr(e))

    block = await ws.search_web(text)
    print("search_web chars:", len(block))


asyncio.run(main())