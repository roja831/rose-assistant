"""Product identity parsing + list hygiene.

THE POINT OF THIS FILE
----------------------
Amazon calls it "Nike Men's Revolution 7 Road Running Shoes"; Flipkart calls the
same shoe "Nike Revolution 7 Running Shoes for Men". Comparing titles with `==`
would treat them as different products, so nothing could ever be compared
across stores.

Instead every title is reduced to a small identity:

    {"brand": "Nike", "model": "Revolution 7", "category": "Running Shoes",
     "gender": "Men", "color": "Black", "size": "9", "pack_size": "2 kg"}

Offers whose brand + category + model agree get the same `group_key`, which is
what lets the Shopping page show Flipkart ₹2,299 next to Amazon ₹2,499 for what
is genuinely the same item.

The parser is intentionally conservative: a wrong grouping is far worse than a
missed one, so an offer that cannot be confidently identified simply gets no
group key and stands alone.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

from shopping.models import ProductOffer

# Brands ROSE actually sees in Indian shopping results. Matching against a list
# (rather than "first word wins") stops a title like "Premium Blue Detergent"
# from inventing a brand called "Premium".
KNOWN_BRANDS = {
    "nike", "adidas", "puma", "reebok", "asics", "new balance", "skechers",
    "campus", "bata", "sparx", "red tape", "woodland", "liberty",
    "samsung", "apple", "oneplus", "xiaomi", "redmi", "realme", "oppo", "vivo",
    "boat", "noise", "jbl", "sony", "lg", "whirlpool", "bosch", "haier",
    "godrej", "voltas", "crompton", "havells", "philips", "bajaj", "usha",
    "surf excel", "ariel", "tide", "rin", "wheel", "nirma", "ghadi",
    "comfort", "harpic", "lizol", "dettol", "savlon", "colgate", "pepsodent",
    "dove", "nivea", "ponds", "lakme", "maybelline", "garnier", "himalaya",
    "mamaearth", "plum", "minimalist", "dot & key", "facet",
    "levis", "levi's", "wrangler", "pepe jeans", "zara", "h&m", "uniqlo",
    "allen solly", "peter england", "van heusen", "raymond", "fabindia",
    "libas", "biba", "w", "soch", "aachho", "anouk", "sangria",
    "boat", "milton", "cello", "borosil", "prestige", "hawkins", "pigeon",
    "amul", "nestle", "tata", "patanjali", "dabur", "himalaya",
}

# `category` gives the comparison something meaningful to lean on, and keeps the
# model string free of category words.
CATEGORY_RULES: list[tuple[tuple[str, ...], str]] = [
    (("running shoes", "running shoe"), "Running Shoes"),
    (("sports shoes", "sneakers", "sneaker"), "Sneakers"),
    (("formal shoes", "oxford", "loafer"), "Formal Shoes"),
    (("sandals", "flip flops", "slippers", "slipper"), "Sandals"),
    (("shoes", "shoe"), "Shoes"),
    (("washing powder", "detergent powder", "detergent"), "Detergent"),
    (("fabric conditioner", "fabric softener"), "Fabric Conditioner"),
    (("dishwash", "dish wash", "dishwashing"), "Dishwash"),
    (("floor cleaner", "toilet cleaner", "surface cleaner"), "Cleaner"),
    (("face wash", "facewash", "cleanser"), "Face Wash"),
    (("shampoo",), "Shampoo"),
    (("body wash", "shower gel"), "Body Wash"),
    (("moisturiser", "moisturizer", "body lotion", "face cream"), "Moisturiser"),
    (("sunscreen", "sun screen"), "Sunscreen"),
    (("lipstick", "lip balm"), "Lipstick"),
    (("serum",), "Serum"),
    (("t-shirt", "tshirt", "t shirt", "tee"), "T-Shirt"),
    (("shirt",), "Shirt"),
    (("jeans", "denim"), "Jeans"),
    (("trousers", "chinos", "pants"), "Trousers"),
    (("kurta", "kurti", "salwar", "saree", "lehenga"), "Ethnic Wear"),
    (("dress", "gown", "frock"), "Dress"),
    (("top", "blouse"), "Top"),
    (("jacket", "hoodie", "sweatshirt"), "Jacket"),
    (("headphones", "earphones", "earbuds", "neckband"), "Audio"),
    (("smartwatch", "smart watch"), "Smartwatch"),
    (("power bank", "charger", "cable"), "Accessory"),
    (("refrigerator", "fridge"), "Refrigerator"),
    (("washing machine",), "Washing Machine"),
    (("air conditioner", "split ac"), "Air Conditioner"),
    (("mixer grinder", "mixer", "blender"), "Mixer Grinder"),
    (("cookware", "kadai", "tawa", "pressure cooker"), "Cookware"),
    (("bottle", "flask"), "Bottle"),
    (("bedsheet", "bed sheet", "pillow", "cushion"), "Home Linen"),
    (("backpack", "bag", "handbag", "wallet"), "Bag"),
]

GENDERS = {
    "men": "Men", "men's": "Men", "mens": "Men", "male": "Men",
    "women": "Women", "women's": "Women", "womens": "Women", "female": "Women",
    "boys": "Boys", "boy": "Boys", "girls": "Girls", "girl": "Girls",
    "unisex": "Unisex", "kids": "Kids", "kid": "Kids",
}

COLORS = {
    "black", "white", "blue", "navy", "red", "maroon", "green", "olive",
    "grey", "gray", "silver", "gold", "brown", "tan", "beige", "cream",
    "pink", "purple", "violet", "yellow", "orange", "peach", "teal", "turquoise",
    "multicolour", "multicolor", "rose gold", "charcoal", "khaki",
}

# Quantity / pack sizes: "2 kg", "500ml", "1 L", "pack of 3", "set of 2".
_PACK_RE = re.compile(
    r"\b(?:pack|set|combo)\s*of\s*(\d+)\b"
    r"|\b(\d+(?:\.\d+)?)\s*(kg|kgs|kilogram|kilograms|g|gm|gms|gram|grams|"
    r"l|ltr|litre|liter|litres|liters|ml|oz|piece|pieces|pcs|pc|count|"
    r"tablets|tablet|capsules|capsule|sheet|sheets|wash|washes)\b",
    re.I,
)

# Shoe/clothing sizes. These are tried in PRIORITY order rather than as one big
# alternation: in "Nike Revolution 7 UK 9", a combined pattern matches the
# leftmost "7 UK" and reports size 7. An explicit "UK 9" must win over a bare
# "N UK". The final bare-letter pattern is guarded against a preceding
# apostrophe, because "Men's" otherwise matches the letter "s" and every men's
# item comes back with a bogus size of S.
_SIZE_PATTERNS = (
    re.compile(r"\bsize\s*[:\-]?\s*(\d{1,2}(?:\.\d)?|[XSML]{1,3}|XXL|XXXL)\b", re.I),
    re.compile(r"\b(?:uk|us|eu|india)\s*[-]?\s*(\d{1,2}(?:\.\d)?)\b", re.I),
    re.compile(r"\b(\d{1,2}(?:\.\d)?)\s*(?:uk|us|eu)\b", re.I),
    re.compile(
        r"(?<![A-Za-z'])(XXS|XS|S|M|L|XL|XXL|XXXL|3XL|4XL|5XL)(?!['A-Za-z])",
        re.I,
    ),
)

# The same shapes again, but matching the whole span so size text can be removed
# from a title before the model is derived from what is left.
_SIZE_STRIP_RE = re.compile(
    r"\bsize\s*[:\-]?\s*(?:\d{1,2}(?:\.\d)?|[XSML]{1,3}|XXL|XXXL)\b"
    r"|\b(?:uk|us|eu|india)\s*[-]?\s*\d{1,2}(?:\.\d)?\b"
    r"|\b\d{1,2}(?:\.\d)?\s*(?:uk|us|eu)\b"
    r"|(?<![A-Za-z'])(?:XXS|XS|S|M|L|XL|XXL|XXXL|3XL|4XL|5XL)(?!['A-Za-z])",
    re.I,
)

# Model numbers / SKUs that make a match confident even without a brand.
_MODEL_CODE_RE = re.compile(r"\b([A-Z]{1,5}[-]?\d{2,5}[A-Z0-9-]*)\b")

# Words that carry no identity and would otherwise poison the model string.
# The "form factor" group matters for comparison: "Surf Excel Matic Detergent
# Powder 2 kg" and "Surf Excel Matic Detergent 2kg Pack" are the same product,
# and leaving "powder" in the model gave them different identity keys.
_STOPWORDS = {
    "buy", "online", "india", "indian", "best", "price", "prices", "offer",
    "offers", "deal", "deals", "sale", "discount", "free", "shipping",
    "original", "genuine", "authentic", "new", "latest", "pack", "combo",
    "with", "and", "for", "the", "of", "in", "at", "on", "to", "by", "from",
    "men", "women", "mens", "womens", "men's", "women's", "boy", "boys",
    "girl", "girls", "kid", "kids", "unisex", "male", "female",
    "shoe", "shoes", "running", "sport", "sports", "road", "training",
    "piece", "pieces", "set", "multipack", "litre", "liter", "kg", "ml",
    "online shopping", "flipkart", "amazon", "myntra", "ajio", "meesho",
    "nykaa", "croma", "snapdeal", "tatacliq",
    # Form factors: the same product in a different shape is a different SKU,
    # but the word itself is not part of the model name.
    "powder", "liquid", "gel", "soap", "bar", "spray", "refill", "pouch",
    "sachet", "bottle", "jar", "packet",
}


# Store product pages wrap the real name in boilerplate: Flipkart's og:title is
# "Tide Plus Detergent Powder (Jasmine & Rose) Price in India - Buy Tide Plus ...",
# Myntra/AJIO use "Buy SuperBottoms ... Online | Ajio.". Left alone, every card
# would show that noise and the identity parser would choke on it.
_TITLE_NOISE = [
    re.compile(r"\s+Price in India\b.*$", re.I),
    re.compile(r"\s+[-–|]\s+Buy\b.*$", re.I),
    re.compile(r"\s+Online\s*[|·]\s*\S.*$", re.I),
    re.compile(r"\s+Online at\b.*$", re.I),
    re.compile(r"\s+at Best Price\b.*$", re.I),
    re.compile(r"\s+[|·]\s+(?:Myntra|Ajio|Flipkart|Amazon|Meesho|Nykaa\b.*|"
               r"Croma|Tata CLiQ|Snapdeal)\b.*$", re.I),
    re.compile(r"\s+[-–:]\s+(?:Amazon\.in|Flipkart\.com|Myntra\.com|Ajio\.com)\b.*$", re.I),
    re.compile(r"\s*\|\s*Free Shipping\b.*$", re.I),
    re.compile(r"\s*[-–|]\s*Upto \d+% Off\b.*$", re.I),
    re.compile(r"^\s*Buy\s+", re.I),
    re.compile(r"\s+Online\s*$", re.I),
]


def _clean_title(title: str) -> str:
    text = re.sub(r"<[^>]+>", " ", title or "")
    text = text.replace("&amp;", "&").replace("&#39;", "'").replace("&quot;", '"')
    text = re.sub(r"\s+", " ", text).strip()
    for pattern in _TITLE_NOISE:
        text = pattern.sub(" ", text)
    # Tidy separators and whitespace the substitutions leave behind.
    text = re.sub(r"^[\s\-–—|:,·]+", "", text)
    text = re.sub(r"[\s\-–—|:,·]+$", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _find_brand(low: str, original: str = "") -> str:
    """Longest known brand present in the title (so 'surf excel' beats 'surf')."""
    best = ""
    for brand in KNOWN_BRANDS:
        if re.search(rf"(?<![a-z]){re.escape(brand)}(?![a-z])", low):
            if len(brand) > len(best):
                best = brand
    if best:
        return " ".join(w.capitalize() for w in best.split())
    # No known brand: a leading capitalised single word is a reasonable guess,
    # but only one word, so "Premium Blue Detergent" does not invent a brand
    # called "Premium Blue".
    m = re.match(r"^\s*([A-Z][A-Za-z&'-]{1,18})\s", original or "")
    if m:
        return m.group(1)
    return ""


def _find_category(low: str) -> str:
    for needles, label in CATEGORY_RULES:
        for needle in needles:
            if needle in low:
                return label
    return ""


def _find_gender(low: str) -> str:
    for needle, label in GENDERS.items():
        if re.search(rf"(?<![a-z]){re.escape(needle)}(?![a-z])", low):
            return label
    return ""


def _find_color(low: str) -> str:
    for color in sorted(COLORS, key=len, reverse=True):
        if re.search(rf"(?<![a-z]){re.escape(color)}(?![a-z])", low):
            return color.title()
    return ""


def _find_pack(low: str) -> str:
    m = _PACK_RE.search(low)
    if not m:
        return ""
    if m.group(1):
        return f"Pack of {m.group(1)}"
    return f"{m.group(2)} {m.group(3).lower()}"


def _find_size(low: str) -> str:
    for pattern in _SIZE_PATTERNS:
        m = pattern.search(low)
        if m and m.group(1):
            return m.group(1).upper()
    return ""


def _find_model(low: str, brand: str, category: str) -> str:
    """Whatever identity is left once brand/category/variant words are removed."""
    rest = low
    if brand:
        rest = rest.replace(brand.lower(), " ")
    if category:
        for token in category.lower().split():
            rest = rest.replace(token, " ")
    # Drop quantity/size/variant noise.
    rest = _PACK_RE.sub(" ", rest)
    rest = _SIZE_STRIP_RE.sub(" ", rest)
    for word in _STOPWORDS:
        rest = re.sub(rf"(?<![a-z]){re.escape(word)}(?![a-z])", " ", rest)
    rest = re.sub(r"[^a-z0-9 ]+", " ", rest)
    tokens = [t for t in rest.split() if len(t) > 1 and not t.isdigit() or
              (t.isdigit() and len(t) >= 2)]
    # Keep only named model tokens, not stray numbers/words.
    tokens = [t for t in tokens if t not in _STOPWORDS][:4]
    return " ".join(tokens).strip()


# ── Public API ──────────────────────────────────────────────────────────────

def parse_identity(title: str) -> dict:
    """Reduce a raw store title to a comparable identity.

    Returns a dict with `brand`, `model`, `category`, `gender`, `color`, `size`,
    `pack_size` and a `key` that is empty when the offer could not be
    confidently identified (in which case it is never grouped).
    """
    original = _clean_title(title)
    low = original.lower()
    brand = _find_brand(low, original)
    category = _find_category(low)
    identity = {
        "brand": brand,
        "category": category,
        "model": _find_model(low, brand, category),
        "gender": _find_gender(low),
        "color": _find_color(low),
        "size": _find_size(low),
        "pack_size": _find_pack(low),
    }
    identity["key"] = group_key_for(identity)
    return identity


def group_key_for(identity: dict) -> str:
    """Brand + category + model is the comparison key.

    Deliberately NOT part of the key: colour, size and pack size. Two offers of
    the same shoe in different sizes are still the same product for price
    comparison, and the app shows the variant text separately.
    """
    brand = (identity.get("brand") or "").lower().strip()
    category = (identity.get("category") or "").lower().strip()
    model = (identity.get("model") or "").lower().strip()
    model = re.sub(r"[^a-z0-9 ]+", " ", model)
    model = re.sub(r"\s+", " ", model).strip()
    # A single, very generic model token ("premium", "combo") is not enough to
    # safely claim two offers are the same product.
    if not (brand and category) and len(model.split()) < 2:
        return ""
    return "|".join(p for p in (brand, category, model) if p)


def normalize_url(url: str) -> str:
    """Strip tracking params so the same page dedupes to one row."""
    if not url:
        return ""
    try:
        parts = urlparse(url.strip())
        if not parts.scheme:
            url = "https:" + url if url.startswith("//") else "https://" + url
            parts = urlparse(url)
        drop = {
            "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
            "gclid", "fbclid", "srsltid", "ref", "referrer", "tag", "pid",
            "affid", "affExtParam1", "affExtParam2", "icid", "cid", "source",
        }
        kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=False)
                if k not in drop]
        return urlunparse((
            parts.scheme or "https", parts.netloc.lower(), parts.path.rstrip("/"),
            "", urlencode(kept), "",
        ))
    except Exception:
        return url.strip()


def normalize_image(url: str) -> str:
    """Protocol-relative and thumbnail URLs are common - make them loadable."""
    if not url:
        return ""
    url = url.strip()
    if url.startswith("//"):
        return "https:" + url
    if url.startswith("http://"):
        return "https://" + url[len("http://"):]
    return url


def hydrate_offer(offer: ProductOffer) -> ProductOffer:
    """Clean an offer's fields in place and attach its comparison identity."""
    offer.title = _clean_title(offer.title)
    offer.product_url = normalize_url(offer.product_url)
    offer.image_url = normalize_image(offer.image_url)
    if not offer.currency:
        offer.currency = "INR"
    if offer.price is not None and offer.price <= 0:
        offer.price = None
    if offer.rating is not None and not (0 < offer.rating <= 5):
        # A "rating" outside 1-5 is a parsing accident, not a rating.
        offer.rating = None
    if offer.review_count is not None and offer.review_count < 0:
        offer.review_count = None
    if not offer.product_id:
        offer.product_id = offer.product_url or offer.title
    offer.identity = parse_identity(offer.title)
    offer.group_key = offer.identity.get("key", "")
    return offer


def dedupe_offers(offers: list[ProductOffer]) -> list[ProductOffer]:
    """Drop unusable rows and collapse repeats of the same page on one store.

    When the same product page arrives twice the version with more data wins
    (a price beats no price), so no information is lost in the collapse.
    """
    best: dict[str, ProductOffer] = {}
    order: list[str] = []
    for offer in offers:
        if not offer.title or not offer.product_url:
            continue
        # Key on the store *and* the page: two stores may legitimately list the
        # exact same URL shape, but only one row per store page is useful.
        key = f"{offer.store_key or offer.store}|{offer.product_url}"
        current = best.get(key)
        if current is None:
            best[key] = offer
            order.append(key)
            continue
        if _completeness(offer) > _completeness(current):
            best[key] = offer
    return [best[k] for k in order]


def _completeness(offer: ProductOffer) -> int:
    """How much useful data a row carries - used to pick the better duplicate."""
    score = 0
    if offer.has_price:
        score += 4
    if offer.has_rating:
        score += 2
    if offer.image_url:
        score += 2
    if offer.review_count:
        score += 1
    return score

