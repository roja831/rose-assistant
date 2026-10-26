"""Medication scheduling and recurrence engine.

Supports:
- Daily, multiple daily times
- Selected weekdays (e.g. Monday and Friday, Sunday and Wednesday)
- Weekends, single day per week, alternate Sundays
- Alternate calendar days / every other day (anchored to start date)
- Even calendar dates (2nd, 4th, 6th...)
- Odd calendar dates (1st, 3rd, 5th...)
- Specific dates of the month (e.g. 1st and 15th)
- Date ranges (e.g. daily for 14 days)
- Food instructions & timing (before food, after food, empty stomach, etc.)
- Administration route & site (eye drops, ear drops, nasal, oral)
- Multilingual keywords (English, Malayalam, Manglish)
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any


# ─── Day Mapping ─────────────────────────────────────────────────────────────

DAY_NAME_TO_INT = {
    "monday": 0, "mon": 0, "mondays": 0, "thingal": 0, "thingalazhcha": 0,
    "tuesday": 1, "tue": 1, "tues": 1, "tuesdays": 1, "chovva": 1, "chovvazhcha": 1,
    "wednesday": 2, "wed": 2, "wednesdays": 2, "budhan": 2, "budhanazhcha": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "thursdays": 3, "vyazham": 3, "vyazhazhcha": 3,
    "friday": 4, "fri": 4, "fridays": 4, "velli": 4, "velliyazhcha": 4,
    "saturday": 5, "sat": 5, "saturdays": 5, "shani": 5, "shaniyazhcha": 5,
    "sunday": 6, "sun": 6, "sundays": 6, "njarar": 6, "njarayazhcha": 6, "njayar": 6, "njayarazhcha": 6,
}

INT_TO_DAY_NAME = {
    0: "Monday",
    1: "Tuesday",
    2: "Wednesday",
    3: "Thursday",
    4: "Friday",
    5: "Saturday",
    6: "Sunday",
}

INT_TO_SHORT_DAY = {
    0: "Mon",
    1: "Tue",
    2: "Wed",
    3: "Thu",
    4: "Fri",
    5: "Sat",
    6: "Sun",
}


def parse_days_list(days_val: str | list[str] | None) -> list[int]:
    """Convert a day string (e.g. 'Monday, Friday') or list into weekday integers 0..6."""
    if not days_val:
        return []
    if isinstance(days_val, list):
        raw_tokens = days_val
    else:
        raw_tokens = re.findall(r"[a-zA-Z]+", str(days_val).lower())

    seen: set[int] = set()
    result: list[int] = []
    for tok in raw_tokens:
        tok_clean = tok.lower().strip()
        if tok_clean in DAY_NAME_TO_INT:
            idx = DAY_NAME_TO_INT[tok_clean]
            if idx not in seen:
                seen.add(idx)
                result.append(idx)
    return sorted(result)


def format_days_list(day_ints: list[int], short: bool = False) -> str:
    """Format weekday integers 0..6 to a clean comma-separated string."""
    fmt = INT_TO_SHORT_DAY if short else INT_TO_DAY_NAME
    return ", ".join(fmt[d] for d in sorted(set(day_ints)) if d in fmt)


# ─── Recurrence Rules ────────────────────────────────────────────────────────

def is_medication_due_on(med: Any, target_date: date) -> bool:
    """Determine whether a medication is scheduled to be taken on `target_date`.

    Respects:
    - Active status (`is_active`)
    - Start date & end date boundaries
    - Calendar recurrence rules:
      - 'even_dates': 2nd, 4th, 6th, etc.
      - 'odd_dates': 1st, 3rd, 5th, etc.
      - 'alternate_days' / 'every_other_day': anchored to start_date or created_at
      - 'specific_dates': e.g. 1st and 15th
      - 'first_sunday': first Sunday of month
      - 'alternate_sundays': every 2nd Sunday
    - Day-of-week selections (`days` column)
    - Exceptions: e.g. 'except Sunday'
    """
    # 1. Active status check
    if getattr(med, "is_active", True) is False:
        return False
    if getattr(med, "notifications_enabled", True) is False:
        # If explicitly disabled
        pass

    # 2. Date boundary checks
    start_dt = getattr(med, "start_date", None)
    if start_dt:
        s_date = start_dt.date() if isinstance(start_dt, datetime) else start_dt
        if target_date < s_date:
            return False

    end_dt = getattr(med, "end_date", None)
    if end_dt:
        e_date = end_dt.date() if isinstance(end_dt, datetime) else end_dt
        if target_date > e_date:
            return False

    rule = str(getattr(med, "recurrence_rule", "") or "").lower().strip()
    frequency = str(getattr(med, "frequency", "") or "").lower().strip()

    # Anchor date for alternating rules
    anchor = s_date if start_dt else None
    if not anchor:
        created = getattr(med, "created_at", None)
        if created:
            anchor = created.date() if isinstance(created, datetime) else created
        else:
            anchor = date(2026, 1, 1)

    # 3. Calendar recurrence checks
    if rule == "even_dates" or "even" in frequency and "date" in frequency:
        return target_date.day % 2 == 0

    if rule == "odd_dates" or "odd" in frequency and "date" in frequency:
        return target_date.day % 2 == 1

    if rule in ("alternate_days", "every_other_day") or "alternate" in frequency or "every other day" in frequency:
        delta_days = (target_date - anchor).days
        return delta_days % 2 == 0

    if rule == "specific_dates":
        raw_spec = str(getattr(med, "specific_dates", "") or "")
        match_days = [int(n) for n in re.findall(r"\b\d{1,2}\b", raw_spec)]
        if match_days:
            return target_date.day in match_days

    if rule == "first_sunday" or "first sunday" in frequency:
        return target_date.weekday() == 6 and target_date.day <= 7

    if rule == "alternate_sundays" or "alternate sunday" in frequency:
        if target_date.weekday() != 6:
            return False
        delta_weeks = (target_date - anchor).days // 7
        return delta_weeks % 2 == 0

    # 4. Day-of-week selection
    days_str = getattr(med, "days", None)
    if days_str and str(days_str).strip().lower() not in ("all", "daily", "none", ""):
        # Check exceptions: "except sunday"
        if "except" in str(days_str).lower():
            m_exc = re.search(r"except\s+([a-zA-Z]+)", str(days_str), re.IGNORECASE)
            if m_exc:
                exc_int = DAY_NAME_TO_INT.get(m_exc.group(1).lower())
                if exc_int is not None and target_date.weekday() == exc_int:
                    return False

        day_ints = parse_days_list(days_str)
        if day_ints:
            return target_date.weekday() in day_ints

    # 5. Check weekdays / weekends in frequency string if days column was empty
    if "weekday" in frequency:
        return target_date.weekday() in (0, 1, 2, 3, 4)
    if "weekend" in frequency:
        return target_date.weekday() in (5, 6)

    # Default: daily
    return True


def get_all_dose_times(med: Any) -> list[str]:
    """Return all explicit dose times for this medication as HH:MM strings."""
    raw_time = str(getattr(med, "time", "") or "09:00").strip()
    # Handle comma/semicolon/slash separated times
    parts = re.split(r"[,;/]+", raw_time)
    results: list[str] = []
    for p in parts:
        p = p.strip()
        m = re.match(r"^(\d{1,2}):(\d{2})$", p)
        if m:
            hr, mn = int(m.group(1)), int(m.group(2))
            results.append(f"{hr:02d}:{mn:02d}")
        else:
            m12 = re.match(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)$", p, re.IGNORECASE)
            if m12:
                hr = int(m12.group(1))
                mn = int(m12.group(2) or 0)
                sfx = m12.group(3).lower()
                if sfx == "pm" and hr != 12:
                    hr += 12
                elif sfx == "am" and hr == 12:
                    hr = 0
                results.append(f"{hr:02d}:{mn:02d}")
    if not results:
        results = ["09:00"]
    return sorted(set(results))


def get_next_medication_occurrence(
    med: Any,
    from_dt: datetime | None = None,
    max_days_ahead: int = 365,
) -> datetime | None:
    """Find the next occurrence datetime for a medication schedule."""
    now = from_dt or datetime.utcnow()
    dose_times = get_all_dose_times(med)

    curr_date = now.date()
    # Check today's remaining dose times
    if is_medication_due_on(med, curr_date):
        for t_str in dose_times:
            hr, mn = map(int, t_str.split(":"))
            cand = datetime(curr_date.year, curr_date.month, curr_date.day, hr, mn, tzinfo=now.tzinfo)
            if cand > now:
                return cand

    # Check future days
    for day_offset in range(1, max_days_ahead + 1):
        target_d = curr_date + timedelta(days=day_offset)
        if is_medication_due_on(med, target_d):
            first_time = dose_times[0]
            hr, mn = map(int, first_time.split(":"))
            return datetime(target_d.year, target_d.month, target_d.day, hr, mn, tzinfo=now.tzinfo)

    return None


def get_next_dose_occurrences(
    med: Any,
    from_dt: datetime | None = None,
    max_days_ahead: int = 365,
) -> list[tuple[str, datetime]]:
    """Return the upcoming occurrence datetime for each dose time of this medication.

    Returns a list of (dose_time_str, next_datetime) tuples, one per distinct dose time.
    """
    now = from_dt or datetime.utcnow()
    curr_date = now.date()
    dose_times = get_all_dose_times(med)
    results: list[tuple[str, datetime]] = []

    for t_str in dose_times:
        hr, mn = map(int, t_str.split(":"))
        found_dt = None

        # Check today if due and in future
        if is_medication_due_on(med, curr_date):
            cand = datetime(curr_date.year, curr_date.month, curr_date.day, hr, mn, tzinfo=now.tzinfo)
            if cand > now:
                found_dt = cand

        # Check future days
        if not found_dt:
            for day_offset in range(1, max_days_ahead + 1):
                target_d = curr_date + timedelta(days=day_offset)
                if is_medication_due_on(med, target_d):
                    found_dt = datetime(target_d.year, target_d.month, target_d.day, hr, mn, tzinfo=now.tzinfo)
                    break

        if found_dt:
            results.append((t_str, found_dt))

    return results


def get_scheduled_doses_for_day(med: Any, target_date: date) -> list[dict[str, Any]]:
    """Return structured scheduled doses for `med` on `target_date` if due."""
    if not is_medication_due_on(med, target_date):
        return []

    dose_times = get_all_dose_times(med)
    doses: list[dict[str, Any]] = []

    for t_str in dose_times:
        hr, mn = map(int, t_str.split(":"))
        sched_dt = datetime(target_date.year, target_date.month, target_date.day, hr, mn)
        doses.append({
            "medication_id": getattr(med, "id", ""),
            "name": getattr(med, "name", ""),
            "dosage": getattr(med, "dosage", ""),
            "strength": getattr(med, "strength", None),
            "dose_quantity": getattr(med, "dose_quantity", "1"),
            "dose_unit": getattr(med, "dose_unit", "tablet"),
            "dosage_form": getattr(med, "dosage_form", "tablet"),
            "route": getattr(med, "route", "oral"),
            "site": getattr(med, "site", None),
            "food_instruction": getattr(med, "food_instruction", None),
            "food_timing": getattr(med, "food_timing", None),
            "time": t_str,
            "scheduled_time": sched_dt,
            "scheduled_iso": sched_dt.isoformat(),
        })

    return doses


# ─── Natural Language Parsing Helpers (English + Malayalam/Manglish) ────────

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
    """Extract complete schedule, frequency, days, food instructions, route, and unit.

    Supports English, Malayalam, and Manglish sentences.
    """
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

    # Weekdays / weekends keywords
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

    # Specific dates e.g. "1st and 15th"
    m_spec = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:and|&|,)\s+(\d{1,2})(?:st|nd|rd|th)?\s*(?:of\s+every\s+month|every\s+month|\b)", low)
    specific_dates = None
    if m_spec:
        recurrence_rule = "specific_dates"
        specific_dates = f"{m_spec.group(1)}, {m_spec.group(2)}"
        frequency = f"on the {m_spec.group(1)}th and {m_spec.group(2)}th of every month"
        explicit.append("specific_dates")

    # 3. Route & Site (Oral, Eye, Ear, Nasal, Topical)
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
            site = "both ears"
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

    # 6. Strength (e.g. 500 mg, 1000 IU)
    m_strength = re.search(r"\b(\d+(?:\.\d+)?)\s*(mg|mcg|iu|ml|g)\b", low)
    if m_strength:
        num_str = m_strength.group(1)
        u_str = m_strength.group(2).lower()
        u_canon = "IU" if u_str == "iu" else u_str
        strength = f"{num_str} {u_canon}"
        explicit.append("strength")
        explicit.append("dosage")
    else:
        strength = None

    # 7. Time extraction: FIND ALL matching times
    time_regex = re.compile(
        r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)\b|"
        r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*o'?clock(?:\s*([ap]\.?m\.?))?\b|"
        r"\bat\s+(\d{1,2})(?::(\d{2}))?\b|"
        r"\b(\d{1,2}):(\d{2})\b|"
        r"(\d{1,2})\s*manikku\b",
        re.IGNORECASE,
    )

    found_times: list[str] = []
    for m in time_regex.finditer(low):
        if m.group(1):  # HH[:MM] am/pm
            hr = int(m.group(1))
            mn = int(m.group(2) or 0)
            sfx = m.group(3).lower().replace(".", "")
        elif m.group(4):  # [at] HH[:MM] o'clock [am/pm]
            hr = int(m.group(4))
            mn = int(m.group(5) or 0)
            sfx = (m.group(6) or "").lower().replace(".", "")
        elif m.group(7):  # at HH[:MM]
            hr = int(m.group(7))
            mn = int(m.group(8) or 0)
            sfx = ""
        elif m.group(9):  # HH:MM
            hr = int(m.group(9))
            mn = int(m.group(10) or 0)
            sfx = ""
        elif m.group(11):  # HH manikku
            hr = int(m.group(11))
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
                # Bare hours 1 to 6 without AM/PM are afternoon/evening doses (13:xx to 18:xx)
                hr += 12
        t_str = f"{hr:02d}:{mn:02d}"
        if t_str not in found_times:
            found_times.append(t_str)

    found_times = sorted(set(found_times))

    if found_times:
        explicit.append("time")
    else:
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

    # 8. Duration (e.g. "for 14 days")
    m_dur = re.search(r"\bfor\s+(\d+)\s+days?\b", low)
    duration_days = int(m_dur.group(1)) if m_dur else None

    # 9. Stock quantity (e.g. "30 tablets remaining" or "stock 50")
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
    """Extract and clean the core medication name from user speech/text.

    Removes conversational openers, action verbs, day names, temporal expressions,
    routes, sites, units (when a substantive name remains), and food instructions.

    Returns clean title-cased name, or empty string if no valid name is found.
    """
    if not text:
        return ""

    s = text

    # 1. Strip introductory conversational prefixes (English & Malayalam/Manglish)
    s = re.sub(
        r"^(?:\s*it'?s|\s*that'?s|\s*it\s+is|\s*that\s+is|\s*actually|\s*i\s+mean|\s*no,?\s+|\s*enikku|\s*njan|"
        r"(?:please\s+)?remind\s+(?:me\s+)?(?:to\s+)?)?\s*",
        "", s, flags=re.IGNORECASE,
    )
    # Strip "the timing of", "timing of", "the time of", "time of", "schedule for"
    s = re.sub(r"\b(?:the\s+)?(?:timing|time|schedule)\s+(?:of|for)\b", "", s, flags=re.IGNORECASE)

    # Strip desire/action and CRUD verbs
    s = re.sub(
        r"\b(?:delete|remove|stop\s+taking|cancel|drop|change|update|modify|mark\s+as\s+taken|took|taken|completed?)\b",
        "", s, flags=re.IGNORECASE,
    )
    s = re.sub(
        r"\b(?:i\s+)?(?:need\s+to|have\s+to|want\s+to|must|remind\s+(?:me\s+)?to|remind\s+me|please|schedule)?\s*(?:take|have|consume|drink|schedule|put)\b",
        "", s, flags=re.IGNORECASE,
    )
    s = re.sub(r"\b(?:i\s+)?(?:need|want|require)\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:to\s+take|to\s+put|to\s+have|to\s+drink)\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:i\s+can|i\s+could|can\s+i|you\s+can|can\s+we)\b", "", s, flags=re.IGNORECASE)
    s = re.sub(
        r"\b(?:kazhikkanam|kudikkanam|ozhikkanam|edukkanam|vekkannam|kazhikkuka|kazhichu)\b",
        "", s, flags=re.IGNORECASE,
    )

    # 2. Strip times
    s = re.sub(r"\b(?:at\s+)?\d{1,2}(?::\d{2})?\s*o'?clock(?:\s*(?:am|pm|a\.m\.?|p\.m\.?))?\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\bat\s+\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.?|p\.m\.?)?\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b\d{1,2}:\d{2}\s*(?:am|pm|a\.m\.?|p\.m\.?)?\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b\d{1,2}\s*(?:am|pm|a\.m\.?|p\.m\.?)\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b\d{1,2}\s*manikku\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:am|pm|a\.m\.?|p\.m\.?)\b", "", s, flags=re.IGNORECASE)
    s = re.sub(
        r"\b(?:every|ella)?\s*(?:in\s+the\s+morning|in\s+the\s+evening|in\s+the\s+afternoon|at\s+night|at\s+bedtime|morning|evening|night|bedtime|ravile|uchaykku|vaikunneram|vaikittu|rathri|raathri)\b",
        "", s, flags=re.IGNORECASE,
    )

    # 3. Strip frequency & recurrence phrases (English & Malayalam/Manglish)
    s = re.sub(
        r"\b(?:everyday|daily|every\s+day|weekly|once\s+a\s+week|twice\s+a\s+day|thrice\s+a\s+day|"
        r"twice\s+daily|thrice\s+daily|(?:one|two|three|four|five|six|\d+)\s+times(?:\s+(?:a|per)\s+day|\s+daily)?|"
        r"alternate\s+days?|every\s+other\s+day|"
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

    # 7. Strip strength (e.g. 500mg, 1000 IU)
    s = re.sub(r"\b\d+(?:\.\d+)?\s*(?:mg|mcg|iu|ml|g)\b", "", s, flags=re.IGNORECASE)

    # 8. Strip leading quantity numbers or number words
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
        "breakfast", "lunch", "dinner", "am", "pm", "p", "m", "times",
    }

    if cleaned_candidate and len(cleaned_candidate) >= 2:
        raw_tokens = re.findall(r"[a-zA-Z0-9]+", cleaned_candidate)
        filtered_tokens = []
        for i, w in enumerate(raw_tokens):
            w_low = w.lower()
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
    candidate = re.sub(r"\b(?:my|the|an|to|of|for|in|on|at|is|was|are|and|or|then|also|can|am|pm)\b", "", candidate, flags=re.IGNORECASE)
    candidate = re.sub(r"(?<!vitamin\s)\ba\b", "", candidate, flags=re.IGNORECASE)
    candidate = re.sub(r"\s+", " ", candidate).strip(" ,.-")

    return candidate.title() if candidate else ""

