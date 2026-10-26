import re
from typing import Any

DAY_NAME_TO_INT = {
    "monday": 0, "mon": 0, "mondays": 0, "thingal": 0, "thingalazhcha": 0,
    "tuesday": 1, "tue": 1, "tues": 1, "tuesdays": 1, "chovva": 1, "chovvazhcha": 1,
    "wednesday": 2, "wed": 2, "wednesdays": 2, "budhan": 2, "budhanazhcha": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "thursdays": 3, "vyazham": 3, "vyazhazhcha": 3,
    "friday": 4, "fri": 4, "fridays": 4, "velli": 4, "velliyazhcha": 4,
    "saturday": 5, "sat": 5, "saturdays": 5, "shani": 5, "shaniyazhcha": 5,
    "sunday": 6, "sun": 6, "sundays": 6, "njarar": 6, "njarayazhcha": 6, "njayar": 6, "njayarazhcha": 6,
}
INT_TO_DAY_NAME = {0: "Monday", 1: "Tuesday", 2: "Wednesday", 3: "Thursday", 4: "Friday", 5: "Saturday", 6: "Sunday"}

_MANG_WORD_NUMBERS = {
    "oru": 1, "onnu": 1, "randu": 2, "rendu": 2, "moonnu": 3, "naalu": 4, "anchu": 5,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}

_MANG_TIME_OF_DAY = {
    "ravile": "09:00", "kaale": "09:00", "morning": "09:00",
    "uchaykku": "13:00", "uchakku": "13:00", "noon": "12:00", "afternoon": "14:00",
    "vaikunneram": "18:00", "vaikittu": "18:00", "evening": "18:00",
    "rathri": "21:00", "raathri": "21:00", "night": "21:00", "bedtime": "22:00",
}

def parse_schedule_metadata(text: str) -> dict[str, Any]:
    raw = text.strip()
    low = f" {raw.lower()} "
    explicit: list[str] = []

    # 1. Day of week detection
    days_found = []
    for word, day_idx in DAY_NAME_TO_INT.items():
        if re.search(rf"\b{word}\b", low):
            canon = INT_TO_DAY_NAME[day_idx]
            if canon not in days_found:
                days_found.append(canon)

    if not days_found:
        if re.search(r"\b(?:on\s+)?weekdays?\b", low):
            days_found = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
        elif re.search(r"\b(?:on\s+)?weekends?\b", low):
            days_found = ["Saturday", "Sunday"]

    if days_found:
        explicit.append("days")
    days_str = ", ".join(days_found) if days_found else None

    # 2. Recurrence rule & Frequency
    recurrence_rule = "daily"
    frequency = "daily"

    if re.search(r"\b(?:even[-\s]*dates?|even[-\s]+numbered\s*dates?|iratta\s*thiyathi)\b", low):
        recurrence_rule = "even_dates"
        frequency = "even dates"
        explicit.append("frequency")
    elif re.search(r"\b(?:odd[-\s]*dates?|odd[-\s]+numbered\s*dates?|otta\s*thiyathi)\b", low):
        recurrence_rule = "odd_dates"
        frequency = "odd dates"
        explicit.append("frequency")
    elif re.search(r"\b(?:every\s+other\s+day|alternate\s+days?|mattoru\s+divasam|alternate\s+divasam)\b", low):
        recurrence_rule = "alternate_days"
        frequency = "alternate days"
        explicit.append("frequency")
    elif re.search(r"\b(?:first\s+sunday|onnam\s+njayar)\b", low):
        recurrence_rule = "first_sunday"
        frequency = "first Sunday of month"
        explicit.append("frequency")
    elif re.search(r"\b(?:alternate\s+sundays?)\b", low):
        recurrence_rule = "alternate_sundays"
        frequency = "alternate Sundays"
        explicit.append("frequency")
    elif days_found:
        recurrence_rule = "specific_days"
        explicit.append("frequency")
        if len(days_found) == 1:
            frequency = f"weekly on {days_found[0]}"
        elif len(days_found) == 2:
            frequency = f"twice weekly ({days_found[0]}, {days_found[1]})"
        elif len(days_found) == 5 and set(days_found) == {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday"}:
            frequency = "weekdays"
        elif len(days_found) == 2 and set(days_found) == {"Saturday", "Sunday"}:
            frequency = "weekends"
        else:
            frequency = f"{len(days_found)} days a week ({', '.join(days_found)})"
    elif re.search(r"\b(?:three\s+times\s+(?:a\s+)?day|thrice\s+(?:a\s+)?day|thrice\s+daily|3\s+times\b|moonnu\s+neram)\b", low):
        frequency = "three times daily"
        explicit.append("frequency")
    elif re.search(r"\btwice\s+(?:a\s+)?day\b|\b2\s+times\s+(?:a\s+)?day\b|\btwice\s+daily\b|randu\s+neram\b", low):
        frequency = "twice daily"
        explicit.append("frequency")
    elif re.search(r"\bevery\s+(\d+)\s*(?:hours?|hrs?)\b", low):
        hrs = re.search(r"\bevery\s+(\d+)\s*(?:hours?|hrs?)\b", low).group(1)
        frequency = f"every {hrs} hours"
        explicit.append("frequency")
    elif re.search(r"\bweekly\b|\bonce\s+a\s+week\b|aazhchayil\s+orikkal\b", low):
        frequency = "weekly"
        explicit.append("frequency")
    elif re.search(r"\b(?:ella\s+divasavum|daily|everyday|every\s+day)\b", low):
        frequency = "daily"
        explicit.append("frequency")

    # Specific dates
    m_spec = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:and|&|,)\s+(\d{1,2})(?:st|nd|rd|th)?\s*(?:of\s+every\s+month|every\s+month|\b)", low)
    specific_dates = None
    if m_spec:
        recurrence_rule = "specific_dates"
        specific_dates = f"{m_spec.group(1)}, {m_spec.group(2)}"
        frequency = f"on the {m_spec.group(1)}th and {m_spec.group(2)}th of every month"
        explicit.append("specific_dates")

    # 3. Route & Site
    route = "oral"
    site = None
    dosage_form = "tablet"

    if re.search(r"\b(?:eye\s+drops?|kannil|left\s+eye|right\s+eye|both\s+eyes|in\s+my\s+eyes?)\b", low):
        route = "ophthalmic"
        dosage_form = "eye drops"
        explicit.append("route")
        if re.search(r"\b(?:left\s+eye|idathu\s+kannil)\b", low):
            site = "left eye"
        elif re.search(r"\b(?:right\s+eye|valathu\s+kannil)\b", low):
            site = "right eye"
        elif re.search(r"\b(?:both\s+eyes|randu\s+kannilum)\b", low):
            site = "both eyes"
    elif re.search(r"\b(?:ear\s+drops?|cheviyil|left\s+ear|right\s+ear|both\s+ears)\b", low):
        route = "otic"
        dosage_form = "ear drops"
        explicit.append("route")
        if re.search(r"\b(?:left\s+ear|idathu\s+cheviyil)\b", low):
            site = "left ear"
        elif re.search(r"\b(?:right\s+ear|valathu\s+cheviyil)\b", low):
            site = "right ear"
        elif re.search(r"\b(?:both\s+ears|randu\s+cheviyilum)\b", low):
            site = "both eyes"
    elif re.search(r"\b(?:nasal|nose\s+drops?|mookkil|nostrils?)\b", low):
        route = "nasal"
        dosage_form = "nasal spray/drops"
        site = "each nostril" if "each" in low or "both" in low else None
        explicit.append("route")
    elif re.search(r"\b(?:syrup|liquid|kudikkanam)\b", low):
        route = "oral"
        dosage_form = "syrup"
    elif re.search(r"\b(?:inhaler|puffs?)\b", low):
        route = "inhalation"
        dosage_form = "inhaler"
        explicit.append("route")
    elif re.search(r"\b(?:capsules?)\b", low):
        dosage_form = "capsule"
    elif re.search(r"\b(?:tablets?|pills?|gulika)\b", low):
        dosage_form = "tablet"

    # 4. Dose quantity & Unit
    dose_qty = "1"
    dose_unit = "tablet"
    if dosage_form == "capsule":
        dose_unit = "capsule"
    elif dosage_form in ("eye drops", "ear drops", "nasal spray/drops") or "drop" in low:
        dose_unit = "drops"
    elif dosage_form == "syrup" or "ml" in low:
        dose_unit = "ml"
    elif dosage_form == "inhaler" or "puff" in low:
        dose_unit = "puff"

    m_qty = re.search(
        r"\b((?:\d+(?:\.\d+)?|one|two|three|four|five|six|oru|randu|rendu|moonnu|naalu))\s+"
        r"(?:(?:[a-zA-Z0-9\s]{1,25}?)\s+)?"
        r"(tablets?|pills?|capsules?|drops?|spoons?|puffs?|ml|gulika)\b",
        low,
    )
    if m_qty:
        raw_num = m_qty.group(1).lower()
        if not re.search(rf"\b{re.escape(raw_num)}\s*(?:manikku|am|pm|o'?clock|:)\b", low):
            parsed_num = _MANG_WORD_NUMBERS.get(raw_num) or (int(float(raw_num)) if raw_num.replace(".", "").isdigit() else 1)
            dose_qty = str(parsed_num)
            raw_u = m_qty.group(2).lower()
            if "tablet" in raw_u or "gulika" in raw_u:
                dose_unit = "tablet" if parsed_num == 1 else "tablets"
            elif "capsule" in raw_u:
                dose_unit = "capsule" if parsed_num == 1 else "capsules"
            elif "drop" in raw_u:
                dose_unit = "drop" if parsed_num == 1 else "drops"
            elif "puff" in raw_u:
                dose_unit = "puff" if parsed_num == 1 else "puffs"
            elif "ml" in raw_u:
                dose_unit = "ml"
            explicit.append("dosage")

    # 5. Food instructions & Timing
    food_instruction = None
    food_timing = None
    if re.search(r"\b(?:empty\s+stomach|verum\s+vayattil)\b", low):
        food_instruction = "empty stomach"
        food_timing = "empty_stomach"
        explicit.append("food_instruction")
    elif re.search(r"\b(?:before\s+food|before\s+meals?|before\s+breakfast|before\s+lunch|before\s+dinner|bhakshanathinu\s+munpu|foodinu\s+munpu)\b", low):
        food_instruction = "before food"
        food_timing = "before_food"
        explicit.append("food_instruction")
    elif re.search(r"\b(?:after\s+food|after\s+meals?|after\s+breakfast|after\s+lunch|after\s+dinner|bhakshanathinu\s+shesham|foodinu\s+shesham|bhakshanam\s+kazhinju)\b", low):
        food_instruction = "after food"
        food_timing = "after_food"
        explicit.append("food_instruction")
    elif re.search(r"\b(?:with\s+food|with\s+meals?)\b", low):
        food_instruction = "with food"
        food_timing = "with_food"
        explicit.append("food_instruction")

    m_timing = re.search(r"\b(\d+\s*(?:minutes?|mins?)\s+(?:before|after)\s+(?:breakfast|lunch|dinner|food|meals?))\b", low)
    if m_timing:
        food_timing = m_timing.group(1).strip()
        if not food_instruction:
            food_instruction = "before food" if "before" in food_timing else "after food"
        explicit.append("food_instruction")

    # 6. Strength
    m_strength = re.search(r"\b(\d+(?:\.\d+)?)\s*(mg|mcg|iu|ml|g)\b", low)
    if m_strength:
        num_str = m_strength.group(1)
        u_str = m_strength.group(2).lower()
        strength = f"{num_str} {'IU' if u_str == 'iu' else u_str}"
        explicit.append("strength")
        explicit.append("dosage")
    else:
        strength = None

    # 7. Time extraction: FIND ALL matching times!
    time_regex = re.compile(
        r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)\b|"
        r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*o'?clock\b|"
        r"\bat\s+(\d{1,2})(?::(\d{2}))?\b|"
        r"\b(\d{1,2}):(\d{2})\b|"
        r"(\d{1,2})\s*manikku\b",
        re.IGNORECASE
    )

    found_times: list[str] = []
    for m in time_regex.finditer(low):
        if m.group(1):  # HH[:MM] am/pm
            hr = int(m.group(1))
            mn = int(m.group(2) or 0)
            sfx = m.group(3).lower().replace(".", "")
        elif m.group(4):  # [at] HH[:MM] o'clock
            hr = int(m.group(4))
            mn = int(m.group(5) or 0)
            sfx = ""
        elif m.group(6):  # at HH[:MM]
            hr = int(m.group(6))
            mn = int(m.group(7) or 0)
            sfx = ""
        elif m.group(8):  # HH:MM
            hr = int(m.group(8))
            mn = int(m.group(9) or 0)
            sfx = ""
        elif m.group(10):  # HH manikku
            hr = int(m.group(10))
            mn = 0
            sfx = ""
        else:
            continue

        if sfx == "pm" and hr != 12:
            hr += 12
        elif sfx == "am" and hr == 12:
            hr = 0
        elif not sfx:
            if any(w in low for w in ("rathri", "night", "evening", "vaikunneram", "vaikittu")):
                if hr < 12:
                    hr += 12
            elif 1 <= hr <= 6:
                hr += 12
        t_str = f"{hr:02d}:{mn:02d}"
        if t_str not in found_times:
            found_times.append(t_str)

    if found_times:
        explicit.append("time")
    else:
        # Check time-of-day words
        for slot_word, slot_val in _MANG_TIME_OF_DAY.items():
            if re.search(rf"\b{slot_word}\b", low):
                found_times.append(slot_val)
                explicit.append("time")
                break

    if not found_times:
        found_times = ["09:00"]

    # If multiple times were found and frequency wasn't explicitly complex, update frequency
    if len(found_times) == 2 and frequency in ("daily", "weekly"):
        if "daily" in frequency:
            frequency = "twice daily"
    elif len(found_times) >= 3 and frequency in ("daily", "weekly"):
        if "daily" in frequency:
            frequency = f"{len(found_times)} times daily"

    time_str = ", ".join(found_times)

    # 8. Duration
    m_dur = re.search(r"\bfor\s+(\d+)\s+days?\b", low)
    duration_days = int(m_dur.group(1)) if m_dur else None

    # 9. Stock
    m_stock = re.search(r"\b(\d+)\s*(?:tablets?|capsules?|bottles?|pills?)?\s*(?:remaining|left|in\s+stock|stock)\b", low)
    stock_quantity = float(m_stock.group(1)) if m_stock else None

    return {
        "explicit": explicit,
        "frequency": frequency,
        "recurrence_rule": recurrence_rule,
        "days": days_str,
        "specific_dates": specific_dates,
        "time": time_str,
        "times": found_times,
        "dose_quantity": dose_qty,
        "dose_unit": dose_unit,
        "dosage_form": dosage_form,
        "route": route,
        "site": site,
        "strength": strength,
        "food_instruction": food_instruction,
        "food_timing": food_timing,
        "duration_days": duration_days,
        "stock_quantity": stock_quantity,
    }


def extract_medication_name(text: str, schedule_meta: dict[str, Any] | None = None) -> str:
    if not text:
        return ""

    s = text

    # 1. Strip speech prefixes & conversational commands
    s = re.sub(
        r"^(?:\s*it'?s|\s*that'?s|\s*it\s+is|\s*that\s+is|\s*actually|\s*i\s+mean|\s*no,?\s+|\s*enikku|\s*njan|"
        r"(?:please\s+)?remind\s+(?:me\s+)?(?:to\s+)?)?\s*",
        "", s, flags=re.IGNORECASE,
    )
    # Strip "the timing of", "timing of", "the time of", "time of", "schedule for"
    s = re.sub(r"\b(?:the\s+)?(?:timing|time|schedule)\s+(?:of|for)\b", "", s, flags=re.IGNORECASE)

    # Strip desire/action verbs: "i want to take", "i need to take", "take", "schedule", "put"
    s = re.sub(
        r"\b(?:i\s+)?(?:need\s+to|have\s+to|want\s+to|must|remind\s+(?:me\s+)?to|remind\s+me|please|schedule)?\s*(?:take|have|consume|drink|schedule|put)\b",
        "", s, flags=re.IGNORECASE,
    )
    s = re.sub(r"\b(?:i\s+)?(?:need|want|require)\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:to\s+take|to\s+put|to\s+have|to\s+drink)\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:i\s+can|i\s+could|can\s+i|you\s+can|can\s+we)\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:kazhikkanam|kudikkanam|ozhikkanam|edukkanam|vekkannam|kazhikkuka|kazhichu)\b", "", s, flags=re.IGNORECASE)

    # 2. Strip times
    s = re.sub(r"\b(?:at\s+)?\d{1,2}(?::\d{2})?\s*o'?clock\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\bat\s+\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.?|p\.m\.?)?\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b\d{1,2}:\d{2}\s*(?:am|pm|a\.m\.?|p\.m\.?)?\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b\d{1,2}\s*(?:am|pm|a\.m\.?|p\.m\.?)\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b\d{1,2}\s*manikku\b", "", s, flags=re.IGNORECASE)
    s = re.sub(
        r"\b(?:every|ella)?\s*(?:in\s+the\s+morning|in\s+the\s+evening|in\s+the\s+afternoon|at\s+night|at\s+bedtime|morning|evening|night|bedtime|ravile|uchaykku|vaikunneram|vaikittu|rathri|raathri)\b",
        "", s, flags=re.IGNORECASE,
    )

    # 3. Strip frequency & recurrence phrases
    s = re.sub(
        r"\b(?:everyday|daily|every\s+day|weekly|once\s+a\s+week|twice\s+a\s+day|thrice\s+a\s+day|"
        r"twice\s+daily|thrice\s+daily|\d+\s+times\s+(?:a\s+)?day|alternate\s+days?|every\s+other\s+day|"
        r"even[-\s]*dates?|even[-\s]+numbered\s*dates?|odd[-\s]*dates?|odd[-\s]+numbered\s*dates?|(?:ella\s+)?divasavum|(?:ella\s+)?divasam|(?:ella\s+)?divasangalil|"
        r"divasavum|divasam|divasangalil|neram|thavana|mattoru\s+divasam|alternate\s+divasam)\b",
        "", s, flags=re.IGNORECASE,
    )
    s = re.sub(r"\b(?:every|ella)\b", "", s, flags=re.IGNORECASE)

    # 4. Strip days of week
    s = re.sub(
        r"\b(?:on|every)?\s*(?:mondays?|tuesdays?|wednesdays?|thursdays?|fridays?|saturdays?|sundays?|"
        r"mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun|"
        r"thingalazhcha|chovvazhcha|budhanazhcha|vyazhazhcha|velliyazhcha|shaniyazhcha|njayarazhcha|"
        r"thingal|chovva|budhan|vyazham|velli|shani|njayar)"
        r"(?:\s*(?:and|,|&|\+)\s*(?:mondays?|tuesdays?|wednesdays?|thursdays?|fridays?|saturdays?|sundays?|"
        r"mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun|"
        r"thingalazhcha|chovvazhcha|budhanazhcha|vyazhazhcha|velliyazhcha|shaniyazhcha|njayarazhcha|"
        r"thingal|chovva|budhan|vyazham|velli|shani|njayar))*\b",
        "", s, flags=re.IGNORECASE,
    )
    s = re.sub(r"\b(?:on\s+)?(?:weekdays?|weekends?)\b", "", s, flags=re.IGNORECASE)

    # 5. Strip food timing and food instructions
    s = re.sub(r"\b\d+\s*(?:minutes?|mins?)\s+(?:before|after)\s+(?:breakfast|lunch|dinner|food|meals?)\b", "", s, flags=re.IGNORECASE)
    s = re.sub(
        r"\b(?:(?:before|after|with)\s+(?:food|meals?|breakfast|lunch|dinner)|empty\s+stomach|"
        r"bhakshanathinu\s+munpu|bhakshanathinu\s+shesham|verum\s+vayattil|foodinu\s+munpu|foodinu\s+shesham)\b",
        "", s, flags=re.IGNORECASE,
    )

    # 6. Strip routes and sites
    s = re.sub(
        r"\b(?:in\s+my\s+left\s+eye|in\s+my\s+right\s+eye|in\s+both\s+eyes|in\s+left\s+eye|in\s+right\s+eye|in\s+eyes?|"
        r"in\s+left\s+ear|in\s+right\s+ear|in\s+both\s+ears|in\s+each\s+nostril|in\s+nose|"
        r"idathu\s+kannil|valathu\s+kannil|randu\s+kannilum|kannil|idathu\s+cheviyil|valathu\s+cheviyil|randu\s+cheviyilum|cheviyil|mookkil)\b",
        "", s, flags=re.IGNORECASE,
    )

    # 7. Strip strength (500mg, 1000 IU)
    s = re.sub(r"\b\d+(?:\.\d+)?\s*(?:mg|mcg|iu|ml|g)\b", "", s, flags=re.IGNORECASE)

    # 8. Strip leading quantity numbers or words
    s = re.sub(r"^(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|oru|randu|rendu|moonnu|naalu)\s+", "", s.strip(), flags=re.IGNORECASE)

    # 9. Strip unit words if another substantive token remains
    candidate = s.strip(" ,.-")
    unit_pattern = r"\b(tablets?|pills?|capsules?|drops?|spoons?|puffs?|gulika)\b"
    cleaned_candidate = re.sub(unit_pattern, "", candidate, flags=re.IGNORECASE).strip(" ,.-")
    
    noise_words = {
        "of", "for", "the", "a", "an", "to", "my", "in", "on", "at",
        "is", "was", "are", "be", "been", "being",
        "and", "or", "then", "also", "timing", "time", "schedule",
        "can", "could", "would", "will", "i", "me", "daily",
        "clock", "o'clock", "oclock", "tablet", "tablets", "pill", "pills",
    }

    if cleaned_candidate and len(cleaned_candidate) >= 2:
        raw_tokens = re.findall(r"[a-zA-Z0-9]+", cleaned_candidate)
        filtered_tokens = []
        for i, w in enumerate(raw_tokens):
            w_low = w.lower()
            # Preserve 'A', 'B', 'C', 'D', 'E' if preceded by 'vitamin'
            if w_low == "a" and i > 0 and raw_tokens[i-1].lower() == "vitamin":
                filtered_tokens.append(w)
            elif w_low not in noise_words:
                filtered_tokens.append(w)
        if filtered_tokens:
            candidate = " ".join(filtered_tokens)

    # Preserve compounds like "Cough Syrup"
    if not candidate or candidate.lower() in ("tablets", "tablet", "capsules", "capsule", "drops", "pills", "pill", "medicine", "medication", "marunnu", "gulika"):
        if re.search(r"\bcough\s+syrup\b", text, re.IGNORECASE):
            return "Cough Syrup"
        return ""

    # Final cleanup of noise words at edges or standalone
    candidate = re.sub(r"\b(?:my|the|an|to|of|for|in|on|at|is|was|are|and|or|then|also|can)\b", "", candidate, flags=re.IGNORECASE)
    candidate = re.sub(r"(?<!vitamin\s)\ba\b", "", candidate, flags=re.IGNORECASE)
    candidate = re.sub(r"\s+", " ", candidate).strip(" ,.-")

    return candidate.title() if candidate else ""


test_cases = [
    "I need to take two tablets of Vitamin C on Monday and Friday",
    "the timing of Vitamin C tablet is 9:00 a.m.",
    "I need to take Vitamin C tablet daily at 9:00 a.m. and 6:00 p.m.",
    "I want to take calcium tablets on Monday and Friday I can 9 o'clock after food",
    "take 2 tablets of Pan 40 before breakfast",
    "take dolo 650 twice a day",
    "remind me to take Metformin at 8pm",
    "take Vitamin D 1000 IU every Sunday",
    "Vitamin A at 9:00 AM",
    "take Cough Syrup 10ml at bedtime",
]

for tc in test_cases:
    meta = parse_schedule_metadata(tc)
    name = extract_medication_name(tc, meta)
    print(f"INPUT : {tc}")
    print(f"  NAME     : {name!r}")
    print(f"  TIME(S)  : {meta['time']} | times={meta['times']}")
    print(f"  FREQ     : {meta['frequency']} | rule={meta['recurrence_rule']} | days={meta['days']}")
    print(f"  DOSAGE   : qty={meta['dose_quantity']} unit={meta['dose_unit']} strength={meta['strength']}")
    print(f"  FOOD     : {meta['food_instruction']} ({meta['food_timing']})")
    print(f"  EXPLICIT : {meta['explicit']}")
    print("-" * 60)
