import re
import calendar

def _clean_amt(amt_str: str) -> float:
    if not amt_str:
        return 0.0
    return float(amt_str.replace(",", "").strip())

MONTHS_REGEX = r"january|february|march|april|may|june|july|august|september|october|november|december"

def test_prototype_read(text: str):
    text = (text or "").strip()
    
    # ── Negative Guards ──
    # Guard 1: Monthly budget read with "do not change"
    if re.search(r"\bdo\s+not\s+(?:change|modify|update|overwrite)\b|\bdon'?t\s+(?:change|modify|update|overwrite)\b", text, re.IGNORECASE):
        if re.search(r"\b(?:budget|spent|spending)\b", text, re.IGNORECASE):
            return {"module": "expense", "action": "read", "entities": {"is_budget": True, "budget_type": "monthly"}}
        if re.search(r"\bbill\b", text, re.IGNORECASE):
            m_bill = re.search(r"\b([a-zA-Z\s]{2,25}?\s+bill)\b", text, re.IGNORECASE)
            b_name = m_bill.group(1).strip().title() if m_bill else "Bill"
            b_name = re.sub(r"^(?:how\s+|what\s+|much\s+|is\s+|show\s+|my\s+|the\s+)+", "", b_name, flags=re.I).strip()
            return {"module": "bill", "action": "read", "entities": {"name": b_name}}

    if re.search(r"\b(?:do\s+not|don'?t)\s+mark\s+(?:it\s+)?(?:as\s+)?paid\b", text, re.IGNORECASE):
        m_bill = re.search(r"\b([a-zA-Z\s]{2,25}?\s+bill)\b", text, re.IGNORECASE)
        b_name = m_bill.group(1).strip().title() if m_bill else "Bill"
        b_name = re.sub(r"^(?:how\s+|what\s+|much\s+|is\s+|show\s+|my\s+|the\s+)+", "", b_name, flags=re.I).strip()
        return {"module": "bill", "action": "read", "entities": {"name": b_name}}

    # ── Budget Read Queries ──
    # Daily budget
    if re.search(r"\b(?:remaining\s+daily\s+budget|how\s+much\s+(?:can|could)\s+i\s+spend\s+today|today(?:'s)?\s+spending\s+limit|how\s+much\s+is\s+left\s+(?:to\s+spend\s+)?today|daily\s+budget|how\s+much\s+is\s+left\s+today)\b", text, re.IGNORECASE) or \
       re.search(r"\bspent\b.*\btoday\b.*(?:how\s+much\s+is\s+left|what\s+is\s+left)", text, re.IGNORECASE):
        return {"module": "expense", "action": "read", "entities": {"is_budget": True, "budget_type": "daily"}}

    # Monthly budget
    if re.search(r"\b(?:what\s+is\s+my\s+(?:monthly\s+)?budget|how\s+much\s+of\s+my\s+(?:monthly\s+)?budget\s+is\s+remaining|am\s+i\s+exceeding\s+my\s+(?:monthly\s+)?budget|monthly\s+budget\s+remaining|how\s+much\s+is\s+left\s+in\s+my\s+(?:monthly\s+)?budget|budget\s+for\s+[a-zA-Z]+|my\s+monthly\s+budget)\b", text, re.IGNORECASE):
        entities = {"is_budget": True, "budget_type": "monthly"}
        m_m = re.search(rf"\b({MONTHS_REGEX})\b", text, re.IGNORECASE)
        if m_m:
            entities["month"] = m_m.group(1).title()
        return {"module": "expense", "action": "read", "entities": entities}

    # ── Bill Read Queries ──
    if re.search(r"\b(?:pending|unpaid)\s+bills?\b|\bbills?\s+(?:to\s+pay|pending|unpaid)\b|\bwhat\s+bills\s+(?:do\s+i\s+)?(?:need|have)\s+to\s+pay\b", text, re.IGNORECASE):
        return {"module": "bill", "action": "read", "entities": {"status": "pending"}}

    if re.search(r"\b(?:next\s+(?:seven|7)\s+days|this\s+week)\b", text, re.IGNORECASE) and re.search(r"\bbills?\b", text, re.IGNORECASE):
        return {"module": "bill", "action": "read", "entities": {"due_filter": "next_7_days"}}

    if re.search(r"\bnext\s+month\b", text, re.IGNORECASE) and re.search(r"\bbills?\b", text, re.IGNORECASE):
        return {"module": "bill", "action": "read", "entities": {"due_filter": "next_month"}}

    if re.search(r"\b(?:history|payments?)\b", text, re.IGNORECASE) and re.search(r"\bbill\b", text, re.IGNORECASE):
        m_b = re.search(r"\b([a-zA-Z\s]{2,25}?\s+bill)\b", text, re.IGNORECASE)
        b_name = m_b.group(1).strip().title() if m_b else "Bill"
        b_name = re.sub(r"^(?:Show\s+|My\s+|The\s+)+", "", b_name, flags=re.I).strip()
        return {"module": "bill", "action": "read", "entities": {"name": b_name, "history": True}}

    if re.search(r"\b(?:how\s+much\s+is|what\s+is)\s+(?:my\s+)?([a-zA-Z\s]{2,25}?\s+bill)\b", text, re.IGNORECASE):
        m_b = re.search(r"\b([a-zA-Z\s]{2,25}?\s+bill)\b", text, re.IGNORECASE)
        b_name = m_b.group(1).strip().title() if m_b else "Bill"
        b_name = re.sub(r"^(?:Show\s+|My\s+|The\s+)+", "", b_name, flags=re.I).strip()
        return {"module": "bill", "action": "read", "entities": {"name": b_name}}

    # ── Expense Read Queries ──
    is_exp_q = bool(re.search(r"\b(?:expenses?|spending|spent)\b", text, re.IGNORECASE)) and \
               bool(re.search(r"\b(?:show|list|how\s+much|what|biggest|largest|total)\b", text, re.IGNORECASE))
    if is_exp_q:
        entities = {}
        if re.search(r"\btoday\b", text, re.IGNORECASE):
            entities["time_frame"] = "today"
        elif re.search(r"\byesterday\b", text, re.IGNORECASE):
            entities["time_frame"] = "yesterday"
        elif re.search(r"\bthis\s+month\b", text, re.IGNORECASE):
            entities["time_frame"] = "month"

        if re.search(r"\b(?:biggest|largest)\b", text, re.IGNORECASE):
            entities["biggest"] = True

        m_above = re.search(r"\b(?:above|more\s+than|over|greater\s+than)\s+(?:rs\.?|inr|₹)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\b", text, re.IGNORECASE)
        if m_above:
            entities["min_amount"] = _clean_amt(m_above.group(1))

        m_cat = re.search(r"\b(grocery|groceries|food|transport|fuel|shopping|entertainment|health|education)\s+expenses?\b", text, re.IGNORECASE)
        if m_cat:
            cat_map = {"grocery": "Groceries", "groceries": "Groceries", "food": "Food & Dining", "fuel": "Transportation", "transport": "Transportation"}
            entities["category"] = cat_map.get(m_cat.group(1).lower(), m_cat.group(1).title())

        m_m = re.search(rf"\b({MONTHS_REGEX})\b", text, re.IGNORECASE)
        if m_m:
            entities["month"] = m_m.group(1).title()

        return {"module": "expense", "action": "read", "entities": entities}

    return None

def test_prototype_write(text: str):
    text = (text or "").strip()
    
    # ── Bill Creation Guard (not paid yet) ──
    if re.search(r"\b(?:have\s+not|haven'?t|not)\s+paid\b|\bunpaid\b", text, re.IGNORECASE) and re.search(r"\bbill\b", text, re.IGNORECASE):
        m_b = re.search(r"\b([a-zA-Z\s]{2,25}?\s+bill)\b", text, re.IGNORECASE)
        b_name = m_b.group(1).strip().title() if m_b else "Bill"
        m_amt = re.search(r"(?:rs\.?|inr|₹)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(?:rupees|rs)?", text, re.IGNORECASE)
        amt = _clean_amt(m_amt.group(1)) if m_amt else 0.0
        return {
            "module": "bill",
            "action": "create",
            "entities": {"name": b_name, "amount": amt, "due_date": "today" if "today" in text.lower() else ""}
        }

    # ── Budget Setting Commands (Daily & Monthly) ──
    # Daily budget
    m_daily = re.search(r"\b(?:set|change|update)\s+(?:my\s+)?(?:daily\s+budget|today(?:'s)?\s+spending\s+limit|daily\s+spending\s+limit)\s+(?:to|as)?\s*(?:rs\.?|inr|₹)?\s*(\d+(?:,\d+)*(?:\.\d+)?)", text, re.IGNORECASE)
    if m_daily:
        amt = _clean_amt(m_daily.group(1))
        act = "update" if any(w in text.lower() for w in ("change", "update", "modify")) else "create"
        return {
            "module": "expense",
            "action": act,
            "entities": {"is_budget": True, "budget_type": "daily", "amount": amt, "date": "today" if "today" in text.lower() else "DEFAULT"}
        }

    # Monthly budget
    m_monthly = re.search(r"\b(?:set|change|update|my|increase)\s+(?:my\s+)?(?:monthly\s+budget|budget\s+for\s+([a-zA-Z]+)|budget)\s*(?:by|to|is)?\s*(?:rs\.?|inr|₹)?\s*(\d+(?:,\d+)*(?:\.\d+)?)", text, re.IGNORECASE)
    if m_monthly and not re.search(r"\b(?:spent|bought|paid|expense)\b", text, re.IGNORECASE):
        month_target = m_monthly.group(1)
        amt_str = m_monthly.group(2)
        if not amt_str:
            m_alt = re.search(r"(?:rs\.?|inr|₹)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(?:rupees|rs)?", text, re.IGNORECASE)
            amt = _clean_amt(m_alt.group(1)) if m_alt else 0.0
        else:
            amt = _clean_amt(amt_str)

        is_rel = "increase" in text.lower() or "by " in text.lower()
        act = "update" if ("change" in text.lower() or "update" in text.lower() or is_rel) else "create"
        entities = {"is_budget": True, "budget_type": "monthly", "amount": amt}
        if is_rel:
            entities["is_relative"] = True
        if month_target and month_target.lower() in [m.lower() for m in calendar.month_name if m]:
            entities["month"] = month_target.title()
        else:
            m_m = re.search(rf"\b({MONTHS_REGEX})\b", text, re.IGNORECASE)
            if m_m:
                entities["month"] = m_m.group(1).title()

        return {
            "module": "expense",
            "action": act,
            "entities": entities
        }

    # ── Bill Partial / Full Payment ──
    # "I paid ₹2,000 towards my ₹3,000 electricity bill"
    m_towards = re.search(r"\b(?:paid|pay)\s+(?:rs\.?|inr|₹)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(?:rupees|rs)?\s+towards\s+(?:my\s+)?(?:(?:rs\.?|inr|₹)?\s*\d+(?:,\d+)*(?:\.\d+)?\s*(?:rupees|rs)?\s+)?([a-zA-Z\s]{2,25}?\s+bill)\b", text, re.IGNORECASE)
    if m_towards:
        amt = _clean_amt(m_towards.group(1))
        b_name = m_towards.group(2).strip().title()
        return {
            "module": "bill",
            "action": "mark_paid",
            "entities": {"name": b_name, "amount": amt}
        }

    # "paid ₹3,000 for electricity" / "paid 2000 for wifi bill"
    m_for_bill = re.search(r"\b(?:paid|pay)\s+(?:rs\.?|inr|₹)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(?:rupees|rs)?\s+(?:for|towards)\s+([a-zA-Z\s]{2,25}?)(?:$|\s+and|\s+bill)", text, re.IGNORECASE)
    if m_for_bill:
        raw_b = m_for_bill.group(2).strip().lower()
        utility_names = ("electricity", "water", "wifi", "internet", "broadband", "gas", "recharge", "rent", "emi", "current")
        if any(u in raw_b for u in utility_names):
            amt = _clean_amt(m_for_bill.group(1))
            b_name = f"{m_for_bill.group(2).strip().title()} Bill" if not raw_b.endswith("bill") else m_for_bill.group(2).strip().title()
            return {
                "module": "bill",
                "action": "mark_paid",
                "entities": {"name": b_name, "amount": amt}
            }

    # ── Multi-Expense in single message ──
    multi_exps = re.findall(
        r"(?:(?:spent|spend|paid|pay|bought|purchased)\s+)?(?:rs\.?|inr|₹)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(?:rupees|rs)?\s+(?:on|for)\s+([a-zA-Z\s]{2,25}?)(?=\s+(?:and|\$|₹|rs|paid|spent)|$)",
        text, re.IGNORECASE
    )
    if len(multi_exps) >= 2:
        actions = []
        for amt_s, cat_s in multi_exps:
            actions.append({
                "module": "expense",
                "action": "create",
                "entities": {
                    "amount": _clean_amt(amt_s),
                    "category": cat_s.strip().title(),
                    "description": cat_s.strip().title(),
                }
            })
        return actions

    # ── Single Expense ──
    m_exp = re.search(
        r"\b(?:i\s+)?(?:have\s+)?(?:spent|spend|paid|pay|bought|purchased)\s+"
        r"(?:rs\.?|inr|₹)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*"
        r"(?:rupees?\s+)?(?:on|for|to)?\s*([a-zA-Z][a-zA-Z\s]{1,30})?",
        text,
        re.IGNORECASE,
    )
    if m_exp and "?" not in text:
        amt = _clean_amt(m_exp.group(1))
        category = (m_exp.group(2) or "").strip().rstrip(".") or "General"
        if not re.search(r"\b(?:bill|recharge|emi|rent|electricity|water|wifi|broadband|gas)\b", text, re.IGNORECASE):
            return {
                "module": "expense",
                "action": "create",
                "entities": {"amount": amt, "category": category, "description": category}
            }

    return None

def run_tests():
    test_cases_read = [
        ("Show my expenses for today", "expense", "read", {"time_frame": "today"}),
        ("How much have I spent this month?", "expense", "read", {"time_frame": "month"}),
        ("Show my biggest expense this month", "expense", "read", {"biggest": True, "time_frame": "month"}),
        ("Show all expenses above \u20b91,000", "expense", "read", {"min_amount": 1000.0}),
        ("Show my grocery expenses for October", "expense", "read", {"category": "Groceries", "month": "October"}),
        ("What is my monthly budget?", "expense", "read", {"is_budget": True, "budget_type": "monthly"}),
        ("How much of my monthly budget is remaining?", "expense", "read", {"is_budget": True, "budget_type": "monthly"}),
        ("Am I exceeding my monthly budget?", "expense", "read", {"is_budget": True, "budget_type": "monthly"}),
        ("What is my remaining daily budget?", "expense", "read", {"is_budget": True, "budget_type": "daily"}),
        ("How much can I spend today?", "expense", "read", {"is_budget": True, "budget_type": "daily"}),
        ("I have spent \u20b9350 today; how much is left?", "expense", "read", {"is_budget": True, "budget_type": "daily"}),
        ("My monthly budget is \u20b920,000. How much have I spent? Do not change the budget", "expense", "read", {"is_budget": True, "budget_type": "monthly"}),
        ("Show my pending/unpaid bills", "bill", "read", {"status": "pending"}),
        ("Which bills are due in the next seven days?", "bill", "read", {"due_filter": "next_7_days"}),
        ("Show all bills due next month", "bill", "read", {"due_filter": "next_month"}),
        ("Show my electricity bill history", "bill", "read", {"name": "Electricity Bill", "history": True}),
        ("How much is my electricity bill? Do not mark it as paid", "bill", "read", {"name": "Electricity Bill"}),
    ]

    print("=== TESTING READ CASES ===")
    for query, exp_mod, exp_act, exp_ent in test_cases_read:
        res = test_prototype_read(query)
        assert res is not None, f"Failed to match query: '{query}'"
        assert res["module"] == exp_mod, f"Mismatch module for '{query}': got {res['module']}, expected {exp_mod}"
        assert res["action"] == exp_act, f"Mismatch action for '{query}': got {res['action']}, expected {exp_act}"
        for k, v in exp_ent.items():
            assert res["entities"].get(k) == v, f"Mismatch entity {k} for '{query}': got {res['entities'].get(k)}, expected {v}"
        ascii_q = query.encode('ascii', 'backslashreplace').decode('ascii')
        print(f" PASS: {ascii_q[:45]:<45} -> {res}")

    test_cases_write = [
        ("I spent \u20b9400 on lunch and \u20b9250 on dinner", 2),
        ("I paid \u20b92,000 towards my \u20b93,000 electricity bill", {"module": "bill", "action": "mark_paid", "amount": 2000.0}),
        ("I paid \u20b93,000 for electricity", {"module": "bill", "action": "mark_paid", "amount": 3000.0}),
        ("I received my electricity bill today, but I have not paid it yet", {"module": "bill", "action": "create"}),
        ("Set my monthly budget to \u20b920,000", {"module": "expense", "action": "create", "amount": 20000.0, "type": "monthly"}),
        ("Change my monthly budget to \u20b925,000", {"module": "expense", "action": "update", "amount": 25000.0, "type": "monthly"}),
        ("My budget for November is \u20b918,000", {"module": "expense", "action": "create", "amount": 18000.0, "month": "November"}),
        ("Increase my monthly budget by \u20b92,000", {"module": "expense", "action": "update", "amount": 2000.0, "is_relative": True}),
        ("Set my daily budget to \u20b9500", {"module": "expense", "action": "create", "amount": 500.0, "type": "daily"}),
        ("Change today's spending limit to \u20b9700", {"module": "expense", "action": "update", "amount": 700.0, "type": "daily"}),
    ]

    print("\n=== TESTING WRITE CASES ===")
    for cmd, expected in test_cases_write:
        res = test_prototype_write(cmd)
        assert res is not None, f"Failed to match cmd: '{cmd}'"
        ascii_c = cmd.encode('ascii', 'backslashreplace').decode('ascii')
        if isinstance(expected, int):
            assert len(res) == expected, f"Expected {expected} actions, got {len(res)}"
            print(f" PASS: {ascii_c[:45]:<45} -> {len(res)} actions")
        else:
            assert res["module"] == expected["module"]
            assert res["action"] == expected["action"]
            if "amount" in expected:
                assert res["entities"]["amount"] == expected["amount"], f"Amt mismatch: {res['entities']['amount']} vs {expected['amount']}"
            print(f" PASS: {ascii_c[:45]:<45} -> {res}")

    print("\nALL 27 TESTS PASSED PERFECTLY!")

if __name__ == "__main__":
    run_tests()
