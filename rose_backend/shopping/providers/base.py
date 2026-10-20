"""The provider contract + shared HTTP helpers.

Every store is a `ShoppingProvider`. The service only ever calls
`provider.search(query, limit)` and only ever reads `ProductOffer` objects back,
so adding a store means adding one small subclass and registering it - the
service, the normalizer, the ranking and the whole Flutter app stay untouched.

A provider that cannot reach its store (HTTP 403, no credentials, a layout
change) returns an EMPTY LIST. It never raises into the service, because one
broken store must never take the Shopping page down with it.
"""
from __future__ import annotations

import asyncio
import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod

from loguru import logger
import certifi

from shopping.models import ProductOffer

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def _ssl_context() -> ssl.SSLContext:
    """Normal verification using certifi bundle."""
    if os.environ.get("ROSE_INSECURE_SSL", "").strip().lower() in ("1", "true", "yes"):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    return ssl.create_default_context(cafile=certifi.where())


def fetch_text(url: str, timeout: float = 2.5, referer: str = "") -> str:
    """GET a page as text. Raises on HTTP errors - callers in the site provider
    catch them so a blocked store degrades to "no results"."""
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-IN,en;q=0.9",
    }
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as r:
        return r.read().decode("utf-8", "ignore")


def _is_cert_failure(exc: BaseException) -> bool:
    """True for `URLError`/`SSLError` wrapping a certificate verification error."""
    seen: BaseException | None = exc
    for _ in range(4):
        if seen is None:
            break
        if isinstance(seen, ssl.SSLCertVerificationError):
            return True
        if "CERTIFICATE_VERIFY_FAILED" in str(seen).upper():
            return True
        seen = getattr(seen, "reason", None)
    return False


def fetch_json(url: str, timeout: float = 10.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def searxng_base() -> str:
    return os.environ.get("ROSE_SEARXNG_URL", "").strip()


import time
import random

def searxng_search(query: str, category: str = "", limit: int = 25, pageno: int = 1) -> list[dict]:
    """Query the SearXNG JSON API. Returns [] when SearXNG is not configured.

    Does not raise: callers treat "no discovery backend" as "no results from this
    provider", which is exactly the graceful degradation the service expects.
    """
    base = searxng_base()
    if not base:
        logger.debug("[SHOPPING] ROSE_SEARXNG_URL not set; discovery disabled")
        return []
    params = {"q": query, "format": "json", "pageno": str(pageno)}
    if category:
        params["categories"] = category
    url = f"{base.rstrip('/')}/search?{urllib.parse.urlencode(params)}"
    try:
        time.sleep(random.uniform(0.0, 0.8))
        data = fetch_json(url, timeout=6.0)
    except Exception as e:
        logger.warning(f"[SHOPPING] SearXNG discovery failed for {query!r}: {e}")
        return []
    return data.get("results", [])[:limit]


class ShoppingProvider(ABC):
    """One product source."""

    #: stable machine name, e.g. "amazon"
    key: str = ""
    #: what the user sees on the card, e.g. "Amazon"
    label: str = ""
    #: the store's domain, used for `site:` scoped discovery
    domain: str = ""

    @property
    def enabled(self) -> bool:
        """Whether this provider can run at all right now."""
        return True

    @abstractmethod
    async def search(self, query: str, limit: int = 6) -> tuple[list[ProductOffer], dict]:
        """Return offers for `query`. Must not raise; return ([], {}) on any failure."""

    async def safe_search(self, query: str, limit: int = 6) -> tuple[list[ProductOffer], dict]:
        """`search()` with the failure contract enforced and a hard timeout."""
        if not self.enabled:
            logger.debug(f"[SHOPPING] provider {self.key} disabled; skipping")
            return [], {"provider": self.key, "status": "disabled", "valid": 0}
        try:
            offers, diag = await asyncio.wait_for(
                self.search(query, limit), timeout=self.timeout_s
            )
        except asyncio.TimeoutError:
            logger.warning(f"[SHOPPING] provider {self.key} timed out")
            return [], {"provider": self.key, "status": "timeout", "valid": 0}
        except Exception as e:
            logger.warning(f"[SHOPPING] provider {self.key} failed: {e}")
            return [], {"provider": self.key, "status": "error", "reason": str(e), "valid": 0}
        
        for offer in offers:
            if not offer.store_key:
                offer.store_key = self.key
            if not offer.store:
                offer.store = self.label
            if not offer.source:
                offer.source = self.key
        
        diag["provider"] = self.key
        if "valid" not in diag:
            diag["valid"] = len(offers)
        return offers, diag

    @property
    def timeout_s(self) -> float:
        """Per-provider budget; a slow store must not hold up the page."""
        return 14.0
