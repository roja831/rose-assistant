"""Regression tests for free-form domain → real module resolution.

The original bug: `CanonicalUnderstanding.to_module_action()` fell back to
`domain_map.get(domain, domain.split()[0])`. For a domain the map did not know
("DOSE_SCHEDULE", "SCHEDULE", "HOME_STOCK") that returned the RAW word, so the
plan carried `module="dose"` / `module="schedule"`. `process_actions` has no
such handler, so it answered "Unknown module dose" and the user's data was
SILENTLY DROPPED — the medicine never appeared on the medication page.

These tests pin the contract:
- every module a plan can carry must be one `process_actions` really dispatches
- descriptive domains resolve onto the right real module
- unresolvable domains yield None (acted on as chat) — never a bogus module
"""

from __future__ import annotations

import re

from app.intelligence.canonical import (
    CanonicalUnderstanding,
    _KNOWN_MODULES,
    resolve_domain_keywords,
)


# ─── The resolved module must always be dispatchable ──────────────────────────

def _dispatched_modules() -> set[str]:
    """Read the module names `process_actions` actually branches on."""
    import pathlib
    src = pathlib.Path("core/services/domain_services.py").read_text(encoding="utf-8")
    body = src[src.index("async def process_actions"):]
    # Stop at the next top-level definition so we only read the dispatcher.
    nxt = body.find("\nasync def ", 10)
    if nxt != -1:
        body = body[:nxt]
    return set(re.findall(r'(?:if|elif) module == "([a-z_]+)"', body))


def test_known_modules_match_the_real_dispatcher():
    """Guards against the two lists drifting apart — the exact class of bug
    that let module="dose" reach the dispatcher."""
    dispatched = _dispatched_modules()
    assert dispatched, "could not read the dispatcher branch list"
    assert _KNOWN_MODULES == dispatched, (
        f"_KNOWN_MODULES={sorted(_KNOWN_MODULES)} but dispatcher handles "
        f"{sorted(dispatched)}"
    )


# ─── Descriptive domains resolve onto real modules ────────────────────────────

def test_medication_domain_variants_resolve():
    for domain in ("DOSE_SCHEDULE", "MEDICATION", "MEDICATION_INFO",
                   "DOSAGE_SCHEDULE", "prescription refill", "tablet schedule"):
        assert resolve_domain_keywords(domain) == "medication", domain


def test_other_domain_variants_resolve():
    assert resolve_domain_keywords("HOME_STOCK") == "inventory"
    assert resolve_domain_keywords("GROCERY_LIST") == "inventory"
    assert resolve_domain_keywords("RECHARGE_SCHEDULE") == "bill"
    assert resolve_domain_keywords("EMPLOYMENT_STATUS_UPDATE") == "memory"
    assert resolve_domain_keywords("COMPANY_NAME") == "memory"
    assert resolve_domain_keywords("MARK_TRANSACTION") == "expense"
    assert resolve_domain_keywords("TASK_LIST") == "task"
    assert resolve_domain_keywords("BIRTHDAY") == "calendar"


def test_unresolvable_domain_returns_none_not_a_bogus_module():
    """None means 'handle as chat' — the safe outcome. A raw word would be
    dispatched to a non-existent handler and error."""
    assert resolve_domain_keywords("SCHEDULE") is None
    assert resolve_domain_keywords("WHATEVER") is None
    assert resolve_domain_keywords("") is None
    assert resolve_domain_keywords(None) is None


def test_resolver_never_returns_an_undispatchable_module():
    for probe in ("dose", "schedule", "unknown thing", "HOME_STOCK",
                  "COMPANY_NAME", "AMOUNT_SPENT", "RELATIVE_DATE"):
        resolved = resolve_domain_keywords(probe)
        assert resolved is None or resolved in _KNOWN_MODULES, probe


# ─── to_module_action() end-to-end ────────────────────────────────────────────

def _canon(domain, entity_type=None, entity_name=None, intent=None):
    return CanonicalUnderstanding(
        intent=intent, domain=domain,
        entity_type=entity_type, entity_name=entity_name,
    )


def test_medication_plan_is_reachable_by_vague_domain():
    """The reported failure: 'I take Paracetamol 500mg twice a day' arrived as
    domain=SCHEDULE with the medicine only in the entity text."""
    ma = _canon("SCHEDULE", "SCHEDULE", "Paracetamol dosage schedule",
                "ADD_SCHEDULE").to_module_action()
    assert ma["module"] == "medication"


def test_entity_name_is_used_when_domain_is_vague():
    ma = _canon("SCHEDULE", None, "Paracetamol dosage").to_module_action()
    assert ma["module"] == "medication"


def test_entity_type_is_used_when_domain_is_vague():
    ma = _canon("SCHEDULE", "MEDICATION", None).to_module_action()
    assert ma["module"] == "medication"


def test_bill_domain_wins_over_generic_words():
    ma = _canon("BILL", "BILL", "mobile recharge", "CREATE_BILL").to_module_action()
    assert ma["module"] == "bill"


def test_job_fact_becomes_memory():
    ma = _canon("MEMORY", "MEMORY", "Works at TCS", "SAVE_MEMORY").to_module_action()
    assert ma["module"] == "memory"


def test_unknown_domain_produces_no_action():
    """A plan with module=None is skipped by chat.py — no handler is called,
    so nothing errors and nothing is silently written to the wrong table."""
    ma = _canon("WHATEVER", "SOMETHING_ODD", "mystery", "DO_THING").to_module_action()
    assert ma["module"] is None
    assert ma["entities"] == {}


def test_every_plan_module_is_dispatchable():
    """Broad sweep: no input may produce a module the dispatcher cannot serve."""
    domains = [
        "TASK", "MEDICATION", "EXPENSE", "BILL", "CALENDAR", "SHOPPING",
        "INVENTORY", "REMINDER", "MEMORY", "DOSE_SCHEDULE", "SCHEDULE",
        "HOME_STOCK", "COMPANY_NAME", "AMOUNT_SPENT", "TRANSACTION",
        "RECHARGE_SCHEDULE", "EVENT", "WEB_SEARCH", "CONVERSATION", "WHATEVER",
    ]
    for d in domains:
        ma = _canon(d, d, d, d).to_module_action()
        assert ma["module"] is None or ma["module"] in _KNOWN_MODULES, d
