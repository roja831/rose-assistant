"""
Inventory & Shopping Natural Language Parser.
Handles English conversational and direct instructions for household inventory and shopping:
- Out of stock / Running low / Needed to buy
- Home stock tracking vs Shopping list dual-tracking
- Unit extraction, normalization & category resolution
- Multi-item shopping list parsing ("bread, eggs and milk")
- Full CRUD: Create, Read, Update, Delete, Mark Purchased, Stock adjustment
"""
import re
from typing import Any

# ─── Category Dictionary ───────────────────────────────────────────────────────
CATEGORIES: dict[str, set[str]] = {
    "Grains": {
        "rice", "basmati rice", "brown rice", "white rice", "jasmine rice", "paddy",
        "oats", "quinoa", "barley", "millets", "corn", "maize", "dal", "lentils",
        "chana", "rajma", "moong", "urad", "toor dal", "wheat",
    },
    "Flour": {
        "flour", "wheat flour", "atta", "maida", "besan", "rice flour", "corn flour",
        "cornstarch", "all purpose flour", "gram flour", "baking powder", "baking soda",
    },
    "Vegetables": {
        "onions", "onion", "tomatoes", "tomato", "potatoes", "potato", "carrots", "carrot",
        "garlic", "ginger", "chillies", "chilli", "green chillies", "bell pepper", "capsicum",
        "cabbage", "cauliflower", "spinach", "broccoli", "cucumber", "coriander", "mint",
        "curry leaves", "beans", "peas", "ladies finger", "okra", "mushrooms", "mushroom",
    },
    "Fruits": {
        "apples", "apple", "bananas", "banana", "oranges", "orange", "mangoes", "mango",
        "grapes", "grape", "papaya", "watermelon", "lemons", "lemon", "lime", "limes",
        "pineapples", "pineapple", "strawberries", "strawberry", "berries", "guava", "pomegranate",
    },
    "Cooking essentials": {
        "cooking oil", "oil", "sunflower oil", "coconut oil", "mustard oil", "olive oil",
        "vegetable oil", "sesame oil", "salt", "sugar", "brown sugar", "ghee", "butter",
        "spices", "turmeric", "pepper", "black pepper", "chili powder", "cumin", "mustard seeds",
        "cardamom", "cloves", "cinnamon", "vinegar", "soy sauce", "ketchup", "sauce",
    },
    "Dairy": {
        "milk", "curd", "yogurt", "cheese", "paneer", "butter", "cream", "whipping cream",
        "buttermilk", "ghee", "condensed milk",
    },
    "Eggs": {
        "eggs", "egg", "brown eggs", "white eggs", "country eggs",
    },
    "Snacks": {
        "biscuits", "biscuit", "cookies", "cookie", "chips", "crisps", "lays", "lay's", "namkeen", "popcorn",
        "rusk", "chocolate", "chocolates", "candies", "sweets", "nuts", "almonds", "cashews",
    },
    "Bakery": {
        "bread", "white bread", "brown bread", "whole wheat bread", "buns", "bun", "loaf",
        "croissant", "croissants", "cake", "muffins", "muffin", "toast", "pita", "bagel",
    },
    "Personal care": {
        "soap", "bath soap", "shampoo", "conditioner", "body wash", "face wash", "moisturizer",
        "lotion", "deodorant", "perfume", "sunscreen", "razor", "shaving cream",
    },
    "Cleaning supplies": {
        "detergent", "laundry detergent", "washing powder", "fabric softener", "dish soap",
        "dishwashing liquid", "vim", "scrubber", "sponge", "floor cleaner", "toilet cleaner",
        "harpic", "bleach", "disinfectant", "trash bags", "garbage bags",
    },
    "Toiletries": {
        "toothpaste", "toothbrush", "dental floss", "mouthwash", "toilet paper", "toilet rolls",
        "wet wipes", "tissue paper", "hand wash",
    },
    "Household supplies": {
        "tissues", "tissue box", "paper towels", "aluminum foil", "foil", "cling wrap",
        "matchbox", "candles", "batteries", "light bulb", "mop", "broom",
    },
    "Water": {
        "drinking water", "water", "mineral water", "bottled water", "water cans",
    },
    "Bottled products": {
        "juice", "apple juice", "orange juice", "soft drink", "soda", "syrup",
    },
    "Meat & Seafood": {
        "fish", "chicken", "meat", "mutton", "beef", "pork", "prawns", "shrimp",
        "crab", "salmon", "tuna", "pomfret", "sardines", "ayala", "mathi", "karimeen",
    },
    "Beverages": {
        "tea", "tea powder", "tea bags", "coffee", "coffee powder", "instant coffee",
        "green tea", "black tea",
    },
    "Other": {
        "lpg", "lpg cylinder", "gas cylinder",
    },
}

ALL_KNOWN_ITEMS: set[str] = {item for items in CATEGORIES.values() for item in items}


def is_known_inventory_item(name: str | None) -> bool:
    if not name:
        return False
    n = name.strip().lower()
    if len(n) < 3 or n in {"ok", "okay", "yes", "no", "hi", "hey", "sure", "fine", "cool", "item", "things"}:
        return False
    if n in ALL_KNOWN_ITEMS:
        return True
    for item in ALL_KNOWN_ITEMS:
        # Exact match or whole-word match where item is inside n (e.g. n="red apples", item="apples")
        if re.search(r"\b" + re.escape(item) + r"\b", n):
            return True
        # Or n is a full word in a multi-word item (e.g. n="oil", item="cooking oil")
        if len(n) >= 3 and " " in item and re.search(r"\b" + re.escape(n) + r"\b", item):
            return True
    return False

# ─── Word to Number Mapping ────────────────────────────────────────────────────
WORD_NUMBERS = {
    "zero": 0.0, "one": 1.0, "two": 2.0, "three": 3.0, "four": 4.0, "five": 5.0,
    "six": 6.0, "seven": 7.0, "eight": 8.0, "nine": 9.0, "ten": 10.0,
    "eleven": 11.0, "twelve": 12.0, "thirteen": 13.0, "fourteen": 14.0, "fifteen": 15.0,
    "sixteen": 16.0, "seventeen": 17.0, "eighteen": 18.0, "nineteen": 19.0, "twenty": 20.0,
    "half": 0.5, "quarter": 0.25, "dozen": 12.0, "half a dozen": 6.0, "half dozen": 6.0,
}

# ─── Units Mapping & Normalization ─────────────────────────────────────────────
UNIT_CANONICAL = {
    "kg": "kg", "kgs": "kg", "kilogram": "kg", "kilograms": "kg", "kilos": "kg", "kilo": "kg",
    "g": "g", "gm": "g", "gms": "g", "gram": "g", "grams": "g",
    "mg": "mg", "milligram": "mg", "milligrams": "mg",
    "l": "L", "ltr": "L", "ltrs": "L", "liter": "L", "liters": "L", "litre": "L", "litres": "L",
    "ml": "ml", "mls": "ml", "milliliter": "ml", "milliliters": "ml", "millilitre": "ml", "millilitres": "ml",
    "packet": "packets", "packets": "packets", "pkt": "packets", "pkts": "packets", "pack": "packets", "packs": "packets",
    "box": "boxes", "boxes": "boxes",
    "bottle": "bottles", "bottles": "bottles",
    "can": "cans", "cans": "cans",
    "piece": "pieces", "pieces": "pieces", "pc": "pieces", "pcs": "pieces", "item": "pieces", "items": "pieces",
    "egg": "pieces", "eggs": "pieces",
    "tube": "tubes", "tubes": "tubes",
    "bar": "bars", "bars": "bars",
    "roll": "rolls", "rolls": "rolls",
    "loaf": "loaves", "loaves": "loaves",
    "bundle": "bundles", "bundles": "bundles",
    "bag": "bags", "bags": "bags",
    "cylinder": "cylinder", "cylinders": "cylinder",
}

UNIT_WORDS = (
    r"(?:kilograms?|kilog?|kilos?|kgs?|grams?|gms?|gm|g|milligrams?|mg|"
    r"liters?|litres?|ltrs?|ltr|l|milliliters?|millilitres?|mls?|ml|"
    r"packets?|pkts?|pkt|packs?|boxes?|box|bottles?|bottle|cans?|can|"
    r"pieces?|pcs?|pc|items?|item|eggs?|tubes?|tube|bars?|bar|rolls?|roll|"
    r"loaves?|loaf|bundles?|bundle|bags?|bag|cylinders?|cylinder)"
)
UNIT_PATTERN = rf"\b{UNIT_WORDS}\b"


def resolve_category(item_name: str) -> str:
    """Resolve item category based on canonical dictionary or keyword matching."""
    low = item_name.strip().lower()
    for cat, items in CATEGORIES.items():
        if low in items:
            return cat
        for it in items:
            if re.search(r"\b" + re.escape(it) + r"\b", low) or (len(low) >= 3 and " " in it and re.search(r"\b" + re.escape(low) + r"\b", it)):
                return cat
    return "Groceries"


def normalize_quantity_unit(quantity: float | None, unit: str | None) -> tuple[float | None, str | None]:
    """Normalize equivalent units when safe: e.g. 500 g -> 0.5 kg, or keep clean standard."""
    if quantity is None:
        return None, unit
    if not unit:
        return quantity, None

    u_low = unit.strip().lower()
    canonical_u = UNIT_CANONICAL.get(u_low, u_low)

    # 500 g or 1000 g normalization when safe
    if canonical_u == "g" and quantity >= 1000 and quantity % 100 == 0:
        return quantity / 1000.0, "kg"
    elif canonical_u == "ml" and quantity >= 1000 and quantity % 100 == 0:
        return quantity / 1000.0, "L"

    if quantity == 1.0:
        singular_map = {
            "packets": "packet", "boxes": "box", "bottles": "bottle",
            "cans": "can", "pieces": "piece", "loaves": "loaf",
            "tubes": "tube", "bars": "bar", "rolls": "roll",
            "bundles": "bundle", "bags": "bag",
        }
        canonical_u = singular_map.get(canonical_u, canonical_u)

    return quantity, canonical_u


def extract_package_size(text: str) -> tuple[str, str | None]:
    """Extract package size (e.g. '500 ml per bottle', '1 bottle of 500 ml') returning cleaned text and package_size."""
    m = re.search(r"\b(\d+(?:\.\d+)?\s*(?:ml|l|g|kg))\s*(?:per\s+(?:bottle|packet|box|can)|bottle|pack|packet|box)?\b", text, re.IGNORECASE)
    if m and re.search(r"\b(?:bottle|pack|packet|box|can|tube)\b", text, re.IGNORECASE):
        pkg_size = m.group(1).strip()
        # Remove package size from main text so it doesn't collide with purchase quantity
        cleaned = text.replace(m.group(0), "").strip()
        return cleaned, pkg_size
    return text, None


def find_known_inventory_item(text: str) -> str | None:
    """Find a known item in text, prioritizing multi-word items."""
    sorted_items = sorted(ALL_KNOWN_ITEMS, key=lambda x: len(x), reverse=True)
    for item in sorted_items:
        pattern = rf"\b{re.escape(item)}\b"
        if re.search(pattern, text, re.IGNORECASE):
            return item
    return None


def clean_canonical_item_name(raw: str) -> str:
    """Extract clean, canonical item name from raw speech."""
    # 1. First check if a known canonical item exists in the phrase
    known = find_known_inventory_item(raw)
    if known:
        if known == "oil":
            return "Cooking Oil"
        return known.title()

    # 2. Otherwise clean raw text
    s = raw.strip()
    # Strip common phrases and lead-ins
    s = re.sub(
        r"\b(?:we\s+need\s+to\s+buy|i\s+need\s+to\s+buy|need\s+to\s+buy|want\s+to\s+buy|have\s+to\s+buy|"
        r"we\s+need|i\s+need|we\s+want|i\s+want|need|want|buy|purchase|get|order|add|put|include|"
        r"we\s+are\s+out\s+of|out\s+of\s+stock|completely\s+out\s+of|ran\s+out\s+of|run\s+out\s+of|out\s+of|"
        r"we\s+don't\s+have\s+any|don't\s+have\s+any|we\s+do\s+not\s+have\s+any|do\s+not\s+have\s+any|"
        r"we\s+don't\s+have|don't\s+have|we\s+do\s+not\s+have|do\s+not\s+have|haven't\s+got\s+any|have\s+no|"
        r"there\s+is\s+no|there\s+are\s+no|there's\s+no|no|"
        r"we\s+are\s+running\s+low\s+on|running\s+low\s+on|running\s+low|almost\s+finished|almost\s+over|"
        r"nearly\s+over|nearly\s+finished|is\s+finished|is\s+over|finished|over|"
        r"we\s+have|i\s+have|have|only|we\s+bought|i\s+bought|bought|we\s+used|i\s+used|used)\b",
        "", s, flags=re.IGNORECASE,
    )
    # Strip trailing phrases
    s = re.sub(
        r"\b(?:anymore|any\s+more|left|at\s+home|in\s+stock|in\s+the\s+house|in\s+the\s+kitchen|"
        r"to\s+(?:my\s+)?shopping\s+list|to\s+(?:the\s+)?list|to\s+inventory|from\s+(?:my\s+)?(?:shopping\s+)?list|"
        r"on\s+(?:my\s+)?shopping\s+list|asap|urgently|today|tomorrow|please)\b",
        "", s, flags=re.IGNORECASE,
    )
    # Strip numbers and units
    s = re.sub(rf"\b\d+(?:\.\d+)?(?:\s*{UNIT_WORDS})?\b", "", s, flags=re.IGNORECASE)
    for w in WORD_NUMBERS:
        s = re.sub(r"\b" + w + r"\b", "", s, flags=re.IGNORECASE)
    s = re.sub(UNIT_PATTERN, "", s, flags=re.IGNORECASE)
    # Strip filler prepositions, pronouns & particles
    s = re.sub(r"\b(?:we|i|my|our|of|to|more|some|any|a|an|the|is|are|was|were|for|and|in|at|on|with|from)\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s).strip(" ,.-;")

    if not s or s.lower() in ("item", "items"):
        if re.search(r"\beggs?\b", raw, re.IGNORECASE):
            return "Eggs"
        return "Item"

    if s.lower() == "oil":
        return "Cooking Oil"

    return s.title()


def parse_inventory_utterance(text: str) -> list[dict[str, Any]] | None:
    """
    Parse a user utterance into one or more structured inventory/shopping actions.
    Supports all 15 scenarios specified in Section 2, 5, and 7 of the requirements.
    Returns None if utterance is not inventory/shopping related.
    """
    if not text or len(text) > 160:
        return None

    clean_text = text.strip()
    low = clean_text.lower()

    # Fast reject non-inventory / conversational utterances
    _CONVERSATIONAL_WORDS = {
        "ok", "okay", "yes", "no", "yeah", "yep", "nope", "sure", "fine", "cool",
        "thanks", "thank you", "thx", "k", "alright", "got it", "understood", "done",
        "perfect", "great", "hello", "hi", "hey", "good morning", "good night",
        "good evening", "good afternoon", "how are you", "who are you", "bye", "see you",
    }
    if low.strip(".!?,") in _CONVERSATIONAL_WORDS or re.search(r"^(?:hello|hi|hey|good\s+morning|good\s+night|how\s+are\s+you|who\s+are\s+you)\b", low):
        return None
    if re.search(r"\b(?:call|dial|phone)\s+[a-zA-Z]", low):
        return None
    if re.search(r"\b(?:tablets?|pills?|medicine|medication|dose|dosage|capsule|calcium|vitamin|metformin|atorvastatin|drops?|syrup)\b", low):
        return None
    if re.search(r"\b(?:remind\s+me|alarm|timer)\b", low):
        return None
    if re.search(r"\b(?:assignment|homework|thesis|presentation|exam|project\s+report)\b", low):
        return None
    if re.search(r"\b(?:rupees|rs\.?|inr|₹)\b", low) or re.search(r"\b(?:spent|spend|paid)\s+\d+", low):
        return None
    if re.search(r"\b(?:electricity|water|wifi|internet)\s+bill\b", low):
        return None

    # ── 1. READ / QUERY: "What do we need to buy?", "Show my shopping list", "Have I bought the oil?"
    if re.search(r"\b(?:have\s+i|did\s+we|did\s+i)\s+bought\b|\bhave\s+i\s+bought\b", low):
        # Query specific purchase status: "Have I bought the oil?"
        item_raw = re.sub(r"\b(?:have\s+i|did\s+we|did\s+i)\s+(?:bought|purchased)\s+(?:the\s+)?", "", low).strip(" ?.,")
        item_name = clean_canonical_item_name(item_raw)
        return [{
            "module": "inventory",
            "action": "query_purchase",
            "entities": {"name": item_name},
        }]

    if re.search(r"\b(?:what\s+(?:all\s+)?(?:do\s+we|do\s+i|should\s+i|i)?\s*(?:need|have)\s+to\s+buy|what\s+to\s+buy|things\s+to\s+buy|show\s+(?:my\s+)?shopping\s+list|check\s+(?:home\s+)?stock|what\s+is\s+(?:on|in)\s+my\s+shopping\s+list|items\s+to\s+buy|what\s+groceries\s+to\s+buy)\b", low):
        filter_status = "shopping"
        if "stock" in low:
            filter_status = "stock"
        return [{
            "module": "inventory",
            "action": "read",
            "entities": {"status": "to_buy" if filter_status == "shopping" else "in_stock"},
        }]

    # ── 2. DELETE / REMOVE: "Remove biscuits from my shopping list", "Delete rice from list"
    m_del = re.search(r"\b(?:remove|delete|cancel|drop)\s+(?:the\s+)?(.+?)\s*(?:from\s+(?:my\s+)?(?:shopping\s+)?list|from\s+inventory|$)", low)
    if m_del:
        raw_target = m_del.group(1).strip()
        item_name = clean_canonical_item_name(raw_target)
        if ("list" in low or "inventory" in low or "shopping" in low) or is_known_inventory_item(item_name):
            return [{
                "module": "inventory",
                "action": "delete",
                "entities": {"name": item_name},
            }]

    # ── 3. MARK PURCHASED / COMPLETE: "I bought the rice", "We bought 2 litres of oil", "I have bought 5 packets of biscuit and 2 packet of bread"
    m_bought = re.search(r"\b(?:i\s+|we\s+)?(?:have\s+)?(?:bought|purchased|got|restocked)\s+(?:the\s+)?(.+)", low)
    if m_bought and not re.search(r"\b(?:rupees|rs|for\s+\d+|inr|₹)\b", low):  # ensure it's not an expense reporting
        payload_raw = m_bought.group(1).strip()
        # Check if multiple items e.g. "milk, eggs and bread" or "5 packets of biscuit and 2 packet of bread"
        if ("," in payload_raw or re.search(r"\s+(?:and|&)\s+", payload_raw)) and not re.search(r"\b(?:rupees|rs|for\s+\d+|inr|₹)\b", low):
            raw_bought = [p.strip() for p in re.split(r",\s*(?:and\s+)?|\s+and\s+|\s+&\s+", payload_raw) if p.strip()]
            if len(raw_bought) > 1:
                b_actions = []
                for chunk in raw_bought:
                    q, u, n = _extract_qty_unit_name(chunk)
                    if n and n != "Item" and len(n) >= 2 and (q is not None or u is not None or is_known_inventory_item(n)):
                        b_actions.append({
                            "module": "inventory",
                            "action": "complete",
                            "entities": {
                                "name": n,
                                "quantity": q,
                                "quantity_to_buy": 0.0,
                                "unit": u,
                                "status": "in_stock",
                                "purchase_status": "purchased",
                                "category": resolve_category(n),
                            },
                        })
                if b_actions:
                    return b_actions

        qty, unit, name = _extract_qty_unit_name(payload_raw)
        return [{
            "module": "inventory",
            "action": "complete",
            "entities": {
                "name": name,
                "quantity": qty,
                "quantity_to_buy": 0.0,
                "unit": unit,
                "status": "in_stock",
                "purchase_status": "purchased",
                "category": resolve_category(name),
            },
        }]

    # ── 4. STOCK USAGE / CONSUMPTION: "We used 1 kg of rice"
    m_used = re.search(r"\b(?:i\s+|we\s+)?(?:used|consumed|finished\s+up)\s+(.+)", low)
    if m_used:
        qty, unit, name = _extract_qty_unit_name(m_used.group(1).strip())
        return [{
            "module": "inventory",
            "action": "use",
            "entities": {
                "name": name,
                "quantity": qty or 1.0,
                "unit": unit,
            },
        }]

    # ── 5. STOCK REPORTING / IN STOCK: "We have 5 kg of rice at home", "Only 500 g of rice is left"
    # Also check dual-statement: "We have 500 g of rice left, and we need to buy 2 kg"
    if re.search(r"\b(?:we\s+have|i\s+have|have|only)\b.*\b(?:at\s+home|left|in\s+stock)\b", low):
        if "and we need to buy" in low or "and buy" in low or "and need" in low:
            parts = re.split(r"\s+and\s+(?:we\s+)?(?:need\s+to\s+buy|buy|need)\s+", low)
            if len(parts) == 2:
                # Part 1: Stock e.g. "We have 500 g of rice left"
                s_qty, s_unit, s_name = _extract_qty_unit_name(parts[0])
                # Part 2: Buy e.g. "2 kg"
                b_qty, b_unit, b_name = _extract_qty_unit_name(parts[1])
                target_name = s_name if s_name != "Item" else b_name
                return [{
                    "module": "inventory",
                    "action": "create",
                    "entities": {
                        "name": target_name,
                        "quantity": s_qty,  # Home stock
                        "quantity_to_buy": b_qty,  # Purchase need
                        "unit": b_unit or s_unit,
                        "status": "low" if (s_qty and s_qty <= 1.0) else "in_stock",
                        "need_status": "running_low" if (s_qty and s_qty <= 1.0) else "normal",
                        "purchase_status": "needed",
                        "quantity_status": "specified" if b_qty else "unspecified",
                        "category": resolve_category(target_name),
                    },
                }]

        # Single stock statement
        qty, unit, name = _extract_qty_unit_name(clean_text)
        is_low = bool(re.search(r"\b(?:only|running\s+low|little|bit)\b", low))
        return [{
            "module": "inventory",
            "action": "create",
            "entities": {
                "name": name,
                "quantity": qty,
                "unit": unit,
                "status": "low" if is_low else "in_stock",
                "need_status": "running_low" if is_low else "normal",
                "purchase_status": "needed" if is_low else "not_needed",
                "quantity_status": "specified" if qty else "unspecified",
                "category": resolve_category(name),
            },
        }]

    # ── 6. UPDATE QUANTITY / ITEM: "Change the rice quantity to 5 kg", "Change rice to 5 kg"
    m_change = re.search(r"\b(?:change|update|set|make)\s+(?:the\s+)?(.+?)\s+(?:quantity\s+)?to\s+(.+)", low)
    if m_change:
        raw_name = m_change.group(1).strip()
        raw_val = m_change.group(2).strip()
        item_name = clean_canonical_item_name(raw_name)
        if is_known_inventory_item(item_name) or any(k in low for k in ("list", "inventory", "shopping", "stock", "quantity", "kg", "litre", "packet", "bottle")):
            new_qty, new_unit, _ = _extract_qty_unit_name(raw_val)
            return [{
                "module": "inventory",
                "action": "update",
                "entities": {
                    "name": item_name,
                    "quantity_to_buy": new_qty,
                    "unit": new_unit,
                    "quantity_status": "specified" if new_qty else "unspecified",
                    "status": "to_buy",
                    "purchase_status": "needed",
                },
            }]

    # ── 7. REOPEN: "I still need rice; add it back"
    if re.search(r"\b(?:still\s+need|add\s+it\s+back|need\s+it\s+again)\b", low):
        item_name = clean_canonical_item_name(clean_text)
        return [{
            "module": "inventory",
            "action": "reopen",
            "entities": {
                "name": item_name,
                "status": "to_buy",
                "purchase_status": "needed",
            },
        }]

    # ── 8. OUT OF STOCK: "We are out of rice", "There is no cooking oil left", "we don't have any biscuits anymore"
    is_out_of_stock = bool(re.search(
        r"\b(?:we\s+are\s+out\s+of|out\s+of\s+stock|completely\s+out\s+of|ran\s+out\s+of|run\s+out\s+of|out\s+of|"
        r"there\s+is\s+no|there\s+are\s+no|there's\s+no|no\s+.+\s+left|"
        r"we\s+don't\s+have\s+any|don't\s+have\s+any|we\s+don't\s+have|don't\s+have|do\s+not\s+have|haven't\s+got\s+any|have\s+no)\b",
        low,
    ))
    if is_out_of_stock:
        item_name = clean_canonical_item_name(clean_text)
        return [{
            "module": "inventory",
            "action": "create",
            "entities": {
                "name": item_name,
                "quantity": 0.0,
                "quantity_to_buy": None,
                "quantity_status": "unspecified",
                "unit": None,
                "status": "out_of_stock",
                "need_status": "out_of_stock",
                "purchase_status": "needed",
                "category": resolve_category(item_name),
            },
        }]

    # ── 9. RUNNING LOW: "We are running low on rice", "Milk is almost finished; buy 2 litres"
    is_running_low = bool(re.search(r"\b(?:running\s+low|almost\s+finished|nearly\s+over|low\s+on)\b", low))
    if is_running_low:
        qty, unit, name = _extract_qty_unit_name(clean_text)
        return [{
            "module": "inventory",
            "action": "create",
            "entities": {
                "name": name,
                "quantity": None,
                "quantity_to_buy": qty,  # None if unspecified
                "quantity_status": "specified" if qty else "unspecified",
                "unit": unit,
                "status": "low",
                "need_status": "running_low",
                "purchase_status": "needed",
                "category": resolve_category(name),
            },
        }]

    # ── 10. MULTI-ITEM SHOPPING LIST: "We need bread, eggs and milk" / "Add apples, oranges, and bananas"
    # Detect comma/and separated lists
    has_shopping_intent = bool(re.search(
        r"\b(?:need\s+to\s+buy|want\s+to\s+buy|have\s+to\s+buy|need\s+to\s+get|want\s+to\s+get|need\s+to\s+add|want\s+to\s+add|need|want|buy|purchase|get|add|order)\b",
        low,
    ))
    has_multi_delimiter = ("," in clean_text or re.search(r"\s+(?:and|&)\s+", low) is not None)
    if has_shopping_intent and has_multi_delimiter:
        # Extract items
        stripped_prefix = re.sub(
            r"^(?:can\s+you\s+|could\s+you\s+|please\s+)?(?:we\s+|i\s+)?(?:also\s+)?(?:need\s+to\s+buy|want\s+to\s+buy|have\s+to\s+buy|need\s+to\s+get|want\s+to\s+get|need\s+to\s+add|want\s+to\s+add|need|want|buy|add|get|purchase|order)\s+(?:to\s+(?:my\s+)?(?:shopping\s+)?list\s+)?",
            "", clean_text, flags=re.IGNORECASE,
        ).strip()
        stripped_prefix = re.sub(r"^(?:to\s+(?:buy|get|add|purchase)\s+)", "", stripped_prefix, flags=re.IGNORECASE).strip()
        stripped_prefix = re.sub(
            r"\s+(?:to\s+(?:my\s+)?(?:shopping\s+)?list|on\s+(?:my\s+)?(?:shopping\s+)?list|from\s+(?:the\s+)?(?:market|supermarket|store|shop)|please|urgently|today|tomorrow)\b.*$",
            "", stripped_prefix, flags=re.IGNORECASE,
        ).strip()

        # Split by comma or ' and ' or ' & '
        raw_items = [p.strip() for p in re.split(r",\s*(?:and\s+)?|\s+and\s+|\s+&\s+", stripped_prefix) if p.strip()]
        if len(raw_items) > 1:
            multi_actions = []
            for item_chunk in raw_items:
                if not item_chunk:
                    continue
                q, u, n = _extract_qty_unit_name(item_chunk)
                if n and n != "Item" and len(n) >= 2 and n.lower() not in ("something", "things", "all", "everything", "ok", "okay"):
                    if q is not None or u is not None or is_known_inventory_item(n):
                        multi_actions.append({
                            "module": "inventory",
                            "action": "create",
                            "entities": {
                                "name": n,
                                "quantity": None,
                                "quantity_to_buy": q,
                                "quantity_status": "specified" if q else "unspecified",
                                "unit": u,
                                "status": "to_buy",
                                "need_status": "normal",
                                "purchase_status": "needed",
                                "category": resolve_category(n),
                            },
                        })
            if len(multi_actions) > 1:
                return multi_actions

    # ── 11. STANDARD BUY / ADD ITEM: "Buy 2 litres of oil", "Add rice to the list", "We need 2 kilograms of rice"
    is_buy_intent = bool(re.search(
        r"\b(?:buy|need|purchase|get|order|to\s+buy)\b|\badd\b.*?\b(?:shopping|list|inventory)\b",
        low,
    ))
    qty, unit, name = _extract_qty_unit_name(clean_text)
    if name and len(name) >= 3 and name.lower() not in ("item", "something", "things", "all", "everything", "ok", "okay"):
        if is_buy_intent or is_known_inventory_item(name):
            return [{
                "module": "inventory",
                "action": "create",
                "entities": {
                    "name": name,
                    "quantity": None,
                    "quantity_to_buy": qty,
                    "quantity_status": "specified" if qty else "unspecified",
                    "unit": unit,
                    "status": "to_buy",
                    "need_status": "normal",
                    "purchase_status": "needed",
                    "category": resolve_category(name),
                },
            }]

    return None


def _extract_qty_unit_name(text: str) -> tuple[float | None, str | None, str]:
    """Helper to extract quantity, unit, and clean canonical name from a single item phrase."""
    # First check package size
    text_clean, package_size = extract_package_size(text)

    qty = None
    unit = None

    # Number + unit (e.g. "2 kg", "500 g", "2 litres", "12 pieces")
    m_num_unit = re.search(rf"\b(\d+(?:\.\d+)?)\s*({UNIT_WORDS})\b", text_clean, re.IGNORECASE)
    if m_num_unit:
        qty = float(m_num_unit.group(1))
        unit = m_num_unit.group(2).lower()
    else:
        # Word number + unit (e.g. "two packets", "one bottle")
        for w, val in WORD_NUMBERS.items():
            m_w = re.search(rf"\b{w}\s+({UNIT_WORDS})\b", text_clean, re.IGNORECASE)
            if m_w:
                qty = val
                unit = m_w.group(1).lower()
                break

    # If unit not yet found, check bare unit or bare number
    if qty is None:
        m_bare_num = re.search(r"\b(\d+(?:\.\d+)?)\b", text_clean)
        if m_bare_num:
            qty = float(m_bare_num.group(1))
        else:
            for w, val in WORD_NUMBERS.items():
                if re.search(r"\b" + w + r"\b", text_clean, re.IGNORECASE):
                    qty = val
                    break

    if unit is None:
        m_bare_unit = re.search(UNIT_PATTERN, text_clean, re.IGNORECASE)
        if m_bare_unit:
            unit = m_bare_unit.group(0).lower()

    # Normalize quantity & unit
    qty, unit = normalize_quantity_unit(qty, unit)
    canonical_name = clean_canonical_item_name(text_clean)

    return qty, unit, canonical_name
