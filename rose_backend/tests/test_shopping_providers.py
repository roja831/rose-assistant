"""Shopping provider system: identity, grouping, ranking, filters, extraction.

These tests pin the LOGIC, not any store's live HTML, so they keep working when
a site changes its markup. Where real markup is needed, the fixtures are the
exact snippets observed on the live pages (Flipkart's JSON-LD, Amazon's price
markup, Flipkart's star histogram that used to produce a fake 1.0 rating).
"""
import pytest

from shopping.models import IN_STOCK, OUT_OF_STOCK, ProductOffer, SearchFilters
from shopping.normalizer import (
    dedupe_offers,
    group_key_for,
    hydrate_offer,
    normalize_url,
    parse_identity,
)
from shopping.ranking import (
    build_comparison_groups,
    score_offers,
    sort_offers,
)
from shopping.providers import available_stores, providers_for
from shopping.providers import extraction
from shopping.service import _is_relevant, _query_tokens


@pytest.fixture(autouse=True)
def _isolate_search_cache():
    """`ShoppingService` memoises every search for 5 minutes.

    Without this, a test that searches "washing powder" could silently read a
    previous test's cached rows instead of the fakes it just installed.
    """
    from shopping import service as service_mod

    service_mod._SEARCH_CACHE.clear()
    yield
    service_mod._SEARCH_CACHE.clear()


def offer(title, store, price=None, rating=None, reviews=None, url=None,
          store_key=None, image="https://cdn.example/i.jpg",
          availability=IN_STOCK):
    return ProductOffer(
        product_id=url or title,
        title=title,
        image_url=image,
        price=price,
        currency="INR",
        rating=rating,
        review_count=reviews,
        store=store,
        product_url=url or f"https://{store.lower()}.example/p/1",
        availability=availability,
        store_key=store_key or store.lower(),
    )


# ── Identity / product matching ─────────────────────────────────────────────

def test_the_same_shoe_from_two_stores_matches():
    """The exact case that makes cross-store comparison possible.

    Amazon and Flipkart name the same shoe differently; if these did not agree
    on a key the Shopping page could never show them side by side.
    """
    amazon = parse_identity("Nike Men's Revolution 7 Road Running Shoes")
    flipkart = parse_identity("Nike Revolution 7 Running Shoes for Men")
    assert amazon["brand"] == "Nike"
    assert flipkart["brand"] == "Nike"
    assert amazon["category"] == flipkart["category"] == "Running Shoes"
    assert amazon["key"] == flipkart["key"] != ""


def test_apostrophe_does_not_invent_a_size():
    """"Men's" must not be read as size S - every men's item had size S."""
    identity = parse_identity("Nike Men's Revolution 7 Road Running Shoes")
    assert identity["size"] == ""
    assert identity["gender"] == "Men"


def test_explicit_sizes_are_still_read():
    assert parse_identity("Nike Revolution 7 UK 9 Shoes")["size"] == "9"
    assert parse_identity("Levis Jeans Size 32")["size"] == "32"
    assert parse_identity("Adidas T-Shirt XL")["size"] == "XL"


def test_pack_size_is_read_but_not_part_of_the_comparison_key():
    a = parse_identity("Surf Excel Matic Detergent Powder 2 kg")
    b = parse_identity("Surf Excel Matic Detergent 2kg Pack")
    assert a["pack_size"] == "2 kg"
    assert b["pack_size"] == "2 kg"
    assert a["key"] == b["key"]


def test_genuinely_different_products_do_not_merge():
    powder = parse_identity("Surf Excel Matic Front Load Detergent Powder 2 kg")
    liquid = parse_identity("Surf Excel Matic Liquid Detergent 2 kg")
    assert powder["key"] != liquid["key"]


def test_unidentifiable_titles_get_no_group_key():
    """A missed grouping is fine; a wrong one is not."""
    assert group_key_for({"brand": "", "category": "", "model": "premium"}) == ""
    assert group_key_for({"brand": "Nike", "category": "Shoes", "model": ""}) != ""


def test_store_page_title_noise_is_stripped():
    identity = parse_identity(
        "Buy Tide Plus Detergent Powder (Jasmine & Rose) Online | Flipkart"
    )
    assert identity["brand"] == "Tide"
    assert identity["category"] == "Detergent"


# ── Normalization ───────────────────────────────────────────────────────────

def test_tracking_parameters_are_stripped_from_urls():
    a = normalize_url("https://www.amazon.in/dp/B079Q4PCXN?utm_source=x&tag=y")
    b = normalize_url("https://www.amazon.in/dp/B079Q4PCXN")
    assert a == b


def test_protocol_relative_and_http_images_become_https():
    assert extraction_hydrate("//rukmini1.flixcart.com/a.jpg") == \
        "https://rukmini1.flixcart.com/a.jpg"
    assert extraction_hydrate("http://cdn.example/a.jpg") == \
        "https://cdn.example/a.jpg"


def extraction_hydrate(image_url):
    o = offer("Anything At All", "Amazon", image=image_url)
    return hydrate_offer(o).image_url


def test_dedupe_keeps_the_row_with_more_data():
    thin = offer("Tide Detergent 1 kg", "Flipkart", url="https://fk.example/p/1",
                 price=None, rating=None)
    rich = offer("Tide Detergent 1 kg", "Flipkart", url="https://fk.example/p/1",
                 price=199, rating=4.4, reviews=100)
    rows = dedupe_offers([thin, rich])
    assert len(rows) == 1
    assert rows[0].price == 199


def test_impossible_values_are_discarded():
    """A "rating" of 42 or a negative price is a parsing accident."""
    o = hydrate_offer(offer("Some Product Name", "Amazon", price=-5, rating=42))
    assert o.price is None
    assert o.rating is None


def test_rows_without_a_title_or_link_are_dropped():
    bad = offer("", "Amazon")
    bad.product_url = ""
    assert dedupe_offers([bad, offer("Real Product", "Amazon")]) != []
    assert len(dedupe_offers([bad])) == 0


# ── Extraction layers ───────────────────────────────────────────────────────
# Fixtures are trimmed copies of what the live pages actually serve.

FLIPKART_JSONLD = """
<html><head>
<script type="application/ld+json">[{"@type":"Product",
 "name":"Tide Plus Detergent Powder (Jasmine & Rose)",
 "brand":{"@type":"Brand","name":"Tide"},
 "image":["https://rukmini1.flixcart.com/image/1500/x.jpeg?q=70"],
 "aggregateRating":{"ratingValue":4.4,"reviewCount":630,"ratingCount":15667,
                    "@type":"AggregateRating"},
 "offers":{"price":588,"priceCurrency":"INR",
           "availability":"https://schema.org/InStock","@type":"Offer"}}]</script>
</head></html>
"""

FLIPKART_HISTOGRAM = """
<html><body>
<script>{"ratingsHistogram":[{"ratingValue":1},{"ratingValue":2},
{"ratingValue":3},{"ratingValue":4},{"ratingValue":5}]}</script>
1/5 &nbsp; 2/5 &nbsp; 3/5
<span>Thu Oct 09 2025 21:16:00 GMT+0530</span>
</body></html>
"""

MYNTRA_META = """
<html><head>
<meta property="og:title" content="Buy SuperBottoms Dry Feel Pants Online | Myntra">
<meta property="og:image" content="https://assets.myntassets.com/x.jpg">
<meta property="product:price:amount" content="499">
</head></html>
"""

AMAZON_MARKUP = """
<html><body>
<span id="productTitle">   Tide Plus Detergent Washing Powder - 8kg  </span>
<span class="a-price-whole">799</span>
<span>4.3 out of 5 stars</span><span>12,446 ratings</span>
<script>"landingImageUrl":"https://m.media-amazon.com/images/I/81u.jpg"</script>
</body></html>
"""


def test_jsonld_gives_price_rating_and_reviews():
    data = extraction.from_json_ld(FLIPKART_JSONLD)
    assert data["price"] == 588
    assert data["rating"] == 4.4
    assert data["review_count"] == 15667
    assert data["currency"] == "INR"
    assert data["availability"] == "in_stock"
    assert data["image_url"].endswith("x.jpeg?q=70")
    assert data["title"].startswith("Tide Plus")


def test_star_histogram_is_not_mistaken_for_a_rating():
    """Regression: loose patterns read Flipkart's histogram as rating 1.0."""
    data = extraction.from_regex(FLIPKART_HISTOGRAM)
    assert "rating" not in data
    assert "review_count" not in data


def test_regex_layer_does_not_guess_review_counts():
    """Regression: a timestamp fragment was reported as 26 reviews."""
    assert "review_count" not in extraction.from_regex(
        "<span>1,234 reviews</span>"
    )


def test_explicit_out_of_five_rating_is_still_accepted():
    assert extraction.from_regex("4.3 out of 5 stars")["rating"] == 4.3


def test_meta_tags_are_read():
    data = extraction.from_meta(MYNTRA_META)
    assert data["price"] == 499
    assert data["image_url"] == "https://assets.myntassets.com/x.jpg"


def test_absurd_prices_are_rejected():
    """A warranty year or a delivery fee is not a product price."""
    assert extraction.sane_price("15") is None
    assert extraction.sane_price("9999999") is None
    assert extraction.sane_price("1,299") == 1299.0


def test_amazon_reader_extracts_everything():
    from shopping.providers.amazon import AmazonProvider

    layers = AmazonProvider().store_readers(AMAZON_MARKUP)
    data = extraction.merge(*layers)
    assert data["price"] == 799
    assert data["rating"] == 4.3
    assert data["review_count"] == 12446
    assert data["title"] == "Tide Plus Detergent Washing Powder - 8kg"


# ── Ranking ─────────────────────────────────────────────────────────────────

def test_price_sorting_puts_unpriced_rows_last():
    rows = [offer("A", "Amazon", price=None), offer("B", "Amazon", price=100),
            offer("C", "Amazon", price=50)]
    score_offers(rows)
    assert [o.title for o in sort_offers(rows, "price_low")] == ["C", "B", "A"]
    assert [o.title for o in sort_offers(rows, "price_high")] == ["B", "C", "A"]


def test_rating_and_review_sorts():
    rows = [offer("A", "Amazon", rating=4.0, reviews=10),
            offer("B", "Amazon", rating=4.8, reviews=5),
            offer("C", "Amazon", rating=None, reviews=900)]
    score_offers(rows)
    assert [o.title for o in sort_offers(rows, "rating")] == ["B", "A", "C"]
    assert [o.title for o in sort_offers(rows, "reviews")] == ["C", "A", "B"]


def test_recommended_balances_rating_reviews_and_price():
    """Cheaper wins when rating and review count are equal."""
    rows = [offer("Cheap Good", "Amazon", price=200, rating=4.5, reviews=5000),
            offer("Pricey Good", "Amazon", price=2000, rating=4.5, reviews=5000)]
    score_offers(rows)
    ordered = sort_offers(rows, "recommended")
    assert ordered[0].title == "Cheap Good"
    assert rows[0].recommendation_score > 0


def test_a_row_with_no_data_does_not_crash_the_scoring():
    rows = [offer("Nothing Known", "Amazon")]
    score_offers(rows)
    assert rows[0].recommendation_score == 0.0


# ── Comparison groups ───────────────────────────────────────────────────────

def test_same_product_from_two_stores_forms_a_comparison():
    rows = [hydrate_offer(o) for o in [
        offer("Nike Revolution 7 Shoes", "Amazon", price=2499, rating=4.4,
              reviews=2341, store_key="amazon"),
        offer("Nike Revolution 7 Shoes for Men", "Flipkart", price=2299,
              rating=4.2, reviews=1102, store_key="flipkart"),
    ]]
    score_offers(rows)
    groups = build_comparison_groups(rows)
    assert len(groups) == 1
    group = groups[0]
    assert group["store_count"] == 2
    assert group["price_spread"] == 200
    assert group["cheapest"]["store"] == "Flipkart"
    assert group["best_rated"]["store"] == "Amazon"


def test_a_single_store_does_not_make_a_comparison():
    rows = [hydrate_offer(o) for o in [
        offer("Nike Revolution 7 Shoes", "Amazon", price=2499),
    ]]
    score_offers(rows)
    assert build_comparison_groups(rows) == []


def test_unidentified_products_are_never_grouped():
    """A title carrying no identity at all must not produce a comparison.

    "Combo Pack Offer Deal" is all stopwords and form-factor words, so the
    identity parser returns nothing to key on and the rows stand alone.
    """
    rows = [hydrate_offer(o) for o in [
        offer("Combo Pack Offer Deal", "Amazon", price=500),
        offer("Combo Pack Offer Deal", "Flipkart", price=450),
    ]]
    score_offers(rows)
    assert all(o.group_key == "" for o in rows)
    assert build_comparison_groups(rows) == []


def test_identically_named_products_on_two_stores_do_group():
    """The counterpart to the test above: a real, shared name IS comparable."""
    rows = [hydrate_offer(o) for o in [
        offer("Gift Card Voucher", "Amazon", price=500),
        offer("Gift Card Voucher", "Flipkart", price=450),
    ]]
    score_offers(rows)
    groups = build_comparison_groups(rows)
    assert len(groups) == 1
    assert groups[0]["cheapest"]["store"] == "Flipkart"


# ── Filters and relevance ───────────────────────────────────────────────────

def test_filters_never_drop_rows_whose_store_published_nothing():
    """Unknown is not the same as too expensive or badly rated."""
    from shopping.service import ShoppingService

    rows = [offer("Known", "Amazon", price=100, rating=4.5),
            offer("Unknown", "Meesho", price=None, rating=None)]
    kept = ShoppingService._apply_filters(
        rows, SearchFilters(query="x", min_price=50, max_price=200, min_rating=4)
    )
    assert {o.title for o in kept} == {"Known", "Unknown"}


def test_price_and_rating_filters_still_exclude_real_matches():
    from shopping.service import ShoppingService

    rows = [offer("TooPricey", "Amazon", price=900, rating=4.5),
            offer("TooCheap", "Amazon", price=10, rating=4.5),
            offer("BadRating", "Amazon", price=100, rating=3.0)]
    kept = ShoppingService._apply_filters(
        rows, SearchFilters(query="x", min_price=50, max_price=200, min_rating=4)
    )
    assert kept == []


def test_in_stock_filter_keeps_unknown_availability():
    from shopping.service import ShoppingService

    rows = [offer("Gone", "Amazon", availability=OUT_OF_STOCK),
            offer("Maybe", "Meesho"),
            offer("Here", "Amazon")]
    kept = ShoppingService._apply_filters(
        rows, SearchFilters(query="x", in_stock_only=True)
    )
    assert {o.title for o in kept} == {"Maybe", "Here"}


def test_off_topic_store_results_are_filtered_out():
    """Meesho answered "washing powder" with a dining-table placemat."""
    tokens = _query_tokens("washing powder")
    assert _is_relevant("Washing Machine Liquid Detergent", {}, tokens) is True
    assert _is_relevant("Grey Woven PVC Dining Table Placemat", {}, tokens) is False


def test_relevance_accepts_shared_word_stems():
    tokens = _query_tokens("dresses")
    assert _is_relevant("Anarkali Dress for Women", {}, tokens) is True


def test_a_query_of_only_stopwords_keeps_everything():
    tokens = _query_tokens("best deals online")
    assert tokens == []
    assert _is_relevant("Literally Anything", {}, tokens) is True


# ── Provider registry ───────────────────────────────────────────────────────

def test_registry_exposes_the_stores_the_page_filters_on():
    keys = {s["key"] for s in available_stores()}
    assert {"amazon", "flipkart", "myntra"} <= keys


def test_providers_for_filters_by_store_key():
    assert [p.key for p in providers_for(["amazon"])] == ["amazon"]
    assert len(providers_for([])) == len(available_stores())


def test_unknown_store_keys_do_not_break_the_registry():
    assert providers_for(["nope"]) == []


def test_every_provider_declares_the_expected_contract():
    """The contract the service and the Flutter page both depend on."""
    from shopping.providers import get_providers

    for provider in get_providers():
        assert provider.key and provider.label and provider.domain
        assert hasattr(provider, "url_pattern")


# ── End-to-end service ──────────────────────────────────────────────────────

def _fake(rows, key):
    """A provider stand-in that returns fixed offers, so the pipeline can be
    exercised without touching a store."""
    class FakeProvider:
        def __init__(self):
            self.key = key
            self.label = key.title()

        async def safe_search(self, query, limit=6):
            # The documented provider shape: (offers, diag).
            return list(rows), {"provider": key, "valid": len(rows)}

    return FakeProvider()


def _mk(title, store, price, rating, reviews, url, store_key):
    from shopping.models import ProductOffer

    return ProductOffer(
        product_id=url, title=title, image_url="https://cdn/i.jpg",
        price=price, currency="INR", rating=rating, review_count=reviews,
        store=store, product_url=url, store_key=store_key,
    )


@pytest.mark.asyncio
async def test_service_normalizes_ranks_and_groups(monkeypatch):
    """The whole pipeline, with the store list replaced by fixed offers."""
    from shopping import service as service_mod
    from shopping.service import ShoppingService

    providers = [
        _fake([_mk("Nike Revolution 7 Running Shoes", "Amazon", 2499, 4.4,
                   2341, "https://amazon.in/dp/B1", "amazon")], "amazon"),
        _fake([_mk("Nike Revolution 7 Running Shoes for Men", "Flipkart",
                   2299, 4.2, 1102, "https://flipkart.com/p/itm1", "flipkart")],
              "flipkart"),
    ]
    monkeypatch.setattr(service_mod, "providers_for", lambda stores: providers)

    payload = await ShoppingService().search(
        SearchFilters(query="nike revolution running shoes", sort="price_low")
    )
    assert payload["count"] == 2
    assert [r["store"] for r in payload["results"]] == ["Flipkart", "Amazon"]
    assert payload["results"][0]["price"] == 2299
    assert payload["results"][0]["price_formatted"] == "₹2,299"
    assert payload["results"][0]["name"] == payload["results"][0]["title"]
    # The comparison panel the page shows at the top.
    comparison = payload["comparisons"][0]
    assert comparison["cheapest"]["store"] == "Flipkart"
    assert comparison["best_rated"]["store"] == "Amazon"


@pytest.mark.asyncio
async def test_a_broken_provider_never_breaks_the_search(monkeypatch):
    from shopping import service as service_mod
    from shopping.service import ShoppingService

    class Exploding:
        key = "broken"
        label = "Broken"

        async def safe_search(self, query, limit=6):
            return [], {"provider": "broken", "valid": 0}

    good = _fake([_mk("Surf Excel Detergent Powder 2 kg", "Amazon", 389, 4.5,
                      12450, "https://amazon.in/dp/B2", "amazon")], "amazon")
    monkeypatch.setattr(
        service_mod, "providers_for", lambda stores: [Exploding(), good]
    )
    payload = await ShoppingService().search(SearchFilters(query="surf excel"))
    assert payload["count"] == 1
    assert payload["results"][0]["store"] == "Amazon"


@pytest.mark.asyncio
async def test_off_topic_rows_are_gated_but_never_blank_the_page(monkeypatch):
    from shopping import service as service_mod
    from shopping.service import ShoppingService

    providers = [
        _fake([_mk("Washing Machine Liquid Detergent 1 L", "Meesho", None,
                   None, None, "https://meesho.com/x/p/1", "meesho"),
               _mk("Grey Woven PVC Dining Table Placemat", "Meesho", None,
                   None, None, "https://meesho.com/y/p/2", "meesho")], "meesho"),
    ]
    monkeypatch.setattr(service_mod, "providers_for", lambda stores: providers)
    payload = await ShoppingService().search(SearchFilters(query="washing powder"))
    titles = [r["title"] for r in payload["results"]]
    assert titles == ["Washing Machine Liquid Detergent 1 L"]


@pytest.mark.asyncio
async def test_store_filter_reaches_the_service(monkeypatch):
    from shopping import service as service_mod
    from shopping.service import ShoppingService

    seen = {}

    def fake_providers_for(stores):
        seen["stores"] = stores
        return []

    monkeypatch.setattr(service_mod, "providers_for", fake_providers_for)
    monkeypatch.setattr(service_mod, "get_discovery_providers", lambda: [])
    await ShoppingService().search(
        SearchFilters(query="dress", stores=["amazon", "flipkart"])
    )
    assert seen["stores"] == ["amazon", "flipkart"]


@pytest.mark.asyncio
async def test_web_discovery_is_a_last_resort_only(monkeypatch):
    """It must not run when the stores already answered - that is a wasted trip."""
    from shopping import service as service_mod
    from shopping.service import ShoppingService

    seen: list = []

    def discovery():
        seen.append(True)
        return [_fake([_mk("Niche Thing", "Web", None, None, None,
                           "https://example.com/p/1", "web")], "web")]

    monkeypatch.setattr(service_mod, "get_discovery_providers", discovery)

    monkeypatch.setattr(service_mod, "providers_for", lambda stores: [
        _fake([_mk("Nike Revolution 7 Running Shoes", "Amazon", 2499, 4.4,
                   2341, "https://amazon.in/dp/B1", "amazon")], "amazon")
    ])
    busy = await ShoppingService().search(
        SearchFilters(query="nike revolution running shoes")
    )
    assert seen == [], "discovery ran even though the stores answered"
    assert busy["used_web_fallback"] is False
    assert busy["results"][0]["store"] == "Amazon"

    monkeypatch.setattr(service_mod, "providers_for", lambda stores: [])
    quiet = await ShoppingService().search(SearchFilters(query="zqx niche widget"))
    assert seen == [True]
    assert quiet["used_web_fallback"] is True
    assert quiet["results"][0]["store"] == "Web"


@pytest.mark.asyncio
async def test_a_provider_returning_a_bare_offer_is_still_usable(monkeypatch):
    """One provider skipping the `(offers, diag)` shape must not kill a search."""
    from shopping import service as service_mod
    from shopping.service import ShoppingService

    class Sloppy:
        key = "sloppy"
        label = "Sloppy"

        async def safe_search(self, query, limit=6):
            return _mk("Nike Revolution 7 Running Shoes", "Sloppy", 1999, 4.0,
                       10, "https://sloppy.example/p/1", "sloppy")

    monkeypatch.setattr(service_mod, "providers_for", lambda stores: [Sloppy()])
    monkeypatch.setattr(service_mod, "get_discovery_providers", lambda: [])
    payload = await ShoppingService().search(
        SearchFilters(query="nike revolution running shoes")
    )
    assert payload["count"] == 1
    assert payload["results"][0]["store"] == "Sloppy"


# ── HTTP layer ──────────────────────────────────────────────────────────────

def _client(monkeypatch, payload=None, captured=None):
    """The real router, with auth overridden and the service stubbed."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.auth import get_current_user
    from shopping import router as router_mod

    class StubService:
        async def search(self, filters):
            if captured is not None:
                captured.append(filters)
            return payload or {
                "query": filters.query, "count": 0, "total_found": 0,
                "currency": "INR", "sort": filters.sort, "sort_label": "x",
                "used_web_fallback": False, "stores_searched": [],
                "stores_with_results": [], "filters": {}, "results": [],
                "comparisons": [],
            }

    monkeypatch.setattr(router_mod, "get_shopping_service", lambda: StubService())
    app = FastAPI()
    app.include_router(router_mod.router, prefix="/api/shopping")
    app.dependency_overrides[get_current_user] = lambda: object()
    return TestClient(app)


def test_router_accepts_both_q_and_query(monkeypatch):
    seen: list = []
    client = _client(monkeypatch, captured=seen)
    client.get("/api/shopping/search", params={"q": "washing powder"})
    client.get("/api/shopping/search", params={"query": "dress"})
    assert [f.query for f in seen] == ["washing powder", "dress"]


def test_router_parses_store_sort_and_filter_params(monkeypatch):
    seen: list = []
    client = _client(monkeypatch, captured=seen)
    client.get("/api/shopping/search", params={
        "q": "nike shoes", "stores": "amazon, flipkart", "sort": "price_low",
        "min_price": 500, "max_price": 3000, "min_rating": 4, "in_stock": "true",
        "limit": 10,
    })
    filters = seen[0]
    assert filters.stores == ["amazon", "flipkart"]
    assert filters.sort == "price_low"
    assert (filters.min_price, filters.max_price) == (500, 3000)
    assert filters.min_rating == 4
    assert filters.in_stock_only is True
    assert filters.limit == 10


def test_router_falls_back_to_recommended_for_an_unknown_sort(monkeypatch):
    seen: list = []
    client = _client(monkeypatch, captured=seen)
    client.get("/api/shopping/search", params={"q": "x", "sort": "nonsense"})
    assert seen[0].sort == "recommended"


def test_router_answers_a_missing_query_gracefully(monkeypatch):
    client = _client(monkeypatch)
    resp = client.get("/api/shopping/search")
    assert resp.status_code == 200
    body = resp.json()
    assert body["results"] == []
    assert "required" in body["error"].lower()


def test_stores_endpoint_lists_the_filter_chips(monkeypatch):
    client = _client(monkeypatch)
    body = client.get("/api/shopping/stores").json()
    keys = [s["key"] for s in body["stores"]]
    assert "amazon" in keys and "flipkart" in keys
    assert [s["key"] for s in body["sorts"]] == [
        "recommended", "price_low", "price_high", "rating", "reviews"
    ]


def test_the_web_discovery_source_is_not_advertised_as_a_store():
    """It is a fallback, not a store: it has no domain and no chip."""
    keys = {s["key"] for s in available_stores()}
    assert "web" not in keys


# ── Public v1 API ───────────────────────────────────────────────────────────

def _v1(monkeypatch, rows, captured=None, total=None):
    """Mount the v1 router with the service stubbed, and return a client.

    `total` overrides the reported candidate count, so the pagination envelope
    can be checked when a store has more products than we asked for.
    """
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.auth import get_current_user
    from shopping import router as router_mod

    class StubService:
        async def search(self, filters):
            if captured is not None:
                captured.append(filters)
            return {
                "query": filters.query,
                "count": len(rows),
                "total_found": len(rows) if total is None else total,
                "currency": "INR",
                "sort": filters.sort,
                "sort_label": "x",
                "used_web_fallback": False,
                "stores_searched": [],
                "stores_with_results": [],
                "filters": {},
                "results": [r.to_dict() for r in rows],
                "comparisons": [],
            }

    monkeypatch.setattr(router_mod, "get_shopping_service", lambda: StubService())
    app = FastAPI()
    app.include_router(router_mod.v1_router, prefix="/api/v1")
    app.dependency_overrides[get_current_user] = lambda: object()
    return TestClient(app)


def test_v1_row_uses_the_documented_schema():
    from shopping.models import ProductOffer, to_api_row

    row = to_api_row(ProductOffer(
        product_id="B07", title="Tide Plus Detergent Powder 2 kg",
        image_url="https://cdn/i.jpg", price=709.0, currency="INR",
        rating=4.4, review_count=2341, store="Amazon",
        product_url="https://amazon.in/dp/B07",
    ).to_dict())

    assert row == {
        "id": "B07",
        "title": "Tide Plus Detergent Powder 2 kg",
        "price": 709.0,
        "currency": "INR",
        "image_url": "https://cdn/i.jpg",
        "merchant_name": "Amazon",
        "rating": 4.4,
        "review_count": 2341,
        "product_url": "https://amazon.in/dp/B07",
    }


def test_v1_row_survives_a_store_that_published_nothing():
    """A price-less, rating-less row must still serialize to the full schema."""
    from shopping.models import ProductOffer, to_api_row

    row = to_api_row(ProductOffer(
        product_id="", title="Mystery Item", image_url="", price=None,
        currency="", rating=None, review_count=None, store="Meesho",
        product_url="",
    ).to_dict())
    assert set(row) == {
        "id", "title", "price", "currency", "image_url", "merchant_name",
        "rating", "review_count", "product_url",
    }
    assert row["price"] is None and row["rating"] is None
    assert row["currency"] == "INR"      # never an empty currency
    assert row["merchant_name"] == "Meesho"


def test_v1_sort_by_aliases_map_onto_internal_sorts():
    from shopping.router import resolve_sort_by

    assert resolve_sort_by("relevance") == "recommended"
    assert resolve_sort_by("price_low_to_high") == "price_low"
    assert resolve_sort_by("price_high_to_low") == "price_high"
    assert resolve_sort_by("rating_high_to_low") == "rating"
    # Internal names keep working, and anything unknown degrades to default.
    assert resolve_sort_by("price_low") == "price_low"
    assert resolve_sort_by("PRICE_LOW_TO_HIGH") == "price_low"
    assert resolve_sort_by("nonsense") == "recommended"
    assert resolve_sort_by(None) == "recommended"


def _nike_rows(n=5):
    return [
        _mk(f"Nike Revolution 7 Running Shoes {i}", "Amazon", 2000 + i, 4.0,
            100, f"https://amazon.in/dp/B{i}", "amazon")
        for i in range(n)
    ]


def test_v1_search_returns_a_page_of_products(monkeypatch):
    captured: list = []
    client = _v1(monkeypatch, _nike_rows(), captured)
    body = client.get("/api/v1/search", params={
        "q": "nike shoes", "sort_by": "price_low_to_high",
    }).json()

    assert body["page"] == 1 and body["per_page"] == 20
    assert body["total"] == 5 and body["has_more"] is False
    assert len(body["results"]) == 5
    assert set(body["results"][0]) == {
        "id", "title", "price", "currency", "image_url", "merchant_name",
        "rating", "review_count", "product_url",
    }
    assert body["results"][0]["merchant_name"] == "Amazon"
    assert captured[0].sort == "price_low"


def test_v1_pagination_slices_the_ranked_list(monkeypatch):
    captured: list = []
    client = _v1(monkeypatch, _nike_rows(), captured)

    def page(n):
        return client.get("/api/v1/search", params={
            "q": "nike shoes", "per_page": 2, "page": n}).json()

    first, second, last, past = page(1), page(2), page(3), page(4)

    assert [r["id"] for r in first["results"]] == [
        "https://amazon.in/dp/B0", "https://amazon.in/dp/B1"]
    assert [r["id"] for r in second["results"]] == [
        "https://amazon.in/dp/B2", "https://amazon.in/dp/B3"]
    assert [r["id"] for r in last["results"]] == ["https://amazon.in/dp/B4"]
    assert first["has_more"] is True and last["has_more"] is False
    # Past the end is an empty page, never an error.
    assert past["results"] == [] and past["has_more"] is False

    # Each page must ask the providers for enough rows to cover it.
    assert [f.limit for f in captured] == [2, 4, 6, 8]


def test_v1_has_more_counts_the_real_total_not_the_fetched_window(monkeypatch):
    """Live regression: 30 products found, 6 returned, `has_more` said False.

    The service caps `results` at the rows we ask for, so `has_more` has to be
    derived from `total`, otherwise the client stops paging after one page.
    """
    client = _v1(monkeypatch, _nike_rows(6), total=30)
    body = client.get("/api/v1/search", params={
        "q": "nike shoes", "per_page": 6}).json()
    assert body["total"] == 30
    assert len(body["results"]) == 6
    assert body["has_more"] is True

    # And it goes False exactly when the last row has been served.
    client = _v1(monkeypatch, _nike_rows(5), total=5)
    body = client.get("/api/v1/search", params={
        "q": "nike shoes", "per_page": 20}).json()
    assert body["has_more"] is False


def test_v1_blank_query_is_a_graceful_empty_page(monkeypatch):
    client = _v1(monkeypatch, [])
    body = client.get("/api/v1/search", params={"q": "   "}).json()
    assert body["results"] == [] and body["has_more"] is False
    assert "required" in body["error"].lower()


def test_v1_missing_q_is_rejected_by_the_query_validator(monkeypatch):
    """`q` is genuinely required, so FastAPI rejects it before our code runs."""
    client = _v1(monkeypatch, [])
    assert client.get("/api/v1/search").status_code == 422


def test_legacy_module_route_still_returns_a_flat_list(monkeypatch):
    """Old app builds call /api/modules/shopping and expect a bare list."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.auth import get_current_user
    from api.modules import shopping as legacy

    offer = _mk("Tide Plus Detergent Powder 2 kg", "Amazon", 709, 4.4, 2341,
                "https://amazon.in/dp/B9", "amazon")

    class StubService:
        async def search(self, filters):
            return {"results": [offer.to_dict()]}

    monkeypatch.setattr(legacy, "get_shopping_service", lambda: StubService())
    app = FastAPI()
    app.include_router(legacy.router, prefix="/api/modules/shopping")
    app.dependency_overrides[get_current_user] = lambda: object()
    client = TestClient(app)

    rows = client.get("/api/modules/shopping", params={"query": "tide"}).json()
    assert isinstance(rows, list) and len(rows) == 1
    assert rows[0]["name"] == "Tide Plus Detergent Powder 2 kg"
    assert rows[0]["url"] == "https://amazon.in/dp/B9"
    assert rows[0]["store"] == "Amazon"


def test_legacy_route_keeps_the_old_placeholder_wording(monkeypatch):
    """"View Collection" was the old text when a store published no price."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.auth import get_current_user
    from api.modules import shopping as legacy

    offer = _mk("Something Without A Price", "Meesho", None, None, None,
                "https://meesho.com/x/p/1", "meesho")

    class StubService:
        async def search(self, filters):
            return {"results": [offer.to_dict()]}

    monkeypatch.setattr(legacy, "get_shopping_service", lambda: StubService())
    app = FastAPI()
    app.include_router(legacy.router, prefix="/api/modules/shopping")
    app.dependency_overrides[get_current_user] = lambda: object()
    rows = TestClient(app).get(
        "/api/modules/shopping", params={"query": "x"}
    ).json()
    assert rows[0]["price"] == "View Collection"
    assert rows[0]["rating"] is None
