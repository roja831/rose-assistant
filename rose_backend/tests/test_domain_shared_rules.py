from core.services.domain_services import normalize_domain_key, find_duplicate_in_domain


def test_normalize_domain_key_collapses_spacing_and_case():
    assert normalize_domain_key("  DBMS Assignment  ") == "dbms assignment"
    assert normalize_domain_key("Vitamin D Tablet!!!") == "vitamin d tablet"


def test_find_duplicate_in_domain_uses_normalized_key():
    items = [
        {"module": "task", "title": "DBMS Assignment"},
        {"module": "task", "title": "dbms assignment"},
        {"module": "expense", "category": "Groceries"},
    ]
    assert find_duplicate_in_domain("task", "DBMS Assignment", items) is not None
    assert find_duplicate_in_domain("expense", "Vegetables", items) is None
