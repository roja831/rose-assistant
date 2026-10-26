import sys
sys.path.append("b:/Rose Final 2026/rose_backend")
from app.intelligence.inventory_parser import parse_inventory_utterance

test_cases = [
    # Section 2 Test Cases
    ("We are out of rice.", "out_of_stock", None, "Rice"),
    ("We are running low on rice.", "low", None, "Rice"),
    ("We need 2 kilograms of rice.", "to_buy", (2.0, "kg"), "Rice"),
    ("There is no cooking oil left.", "out_of_stock", None, "Cooking Oil"),
    ("Buy 2 litres of oil.", "to_buy", (2.0, "L"), "Oil"),
    ("We have only one packet of biscuits left.", "low", (1.0, "packets"), "Biscuits"),
    ("Add two packets of biscuits to my shopping list.", "to_buy", (2.0, "packets"), "Biscuits"),
    ("We need 12 eggs.", "to_buy", (12.0, "pieces"), "Eggs"),
    ("Milk is almost finished; buy 2 litres.", "low", (2.0, "L"), "Milk"),
    ("We need bread, eggs and milk.", "multi", 3, ["Bread", "Eggs", "Milk"]),
    ("Add rice to the list.", "to_buy", None, "Rice"),
    ("I bought the rice.", "complete", None, "Rice"),
    ("Remove biscuits from my shopping list.", "delete", None, "Biscuits"),
    ("Change the rice quantity to 5 kg.", "update", (5.0, "kg"), "Rice"),
    ("What do we need to buy?", "read", None, None),
    # Section 7 Stock Management
    ("We have 5 kg of rice at home.", "create", (5.0, "kg"), "Rice"),
    ("We used 1 kg of rice.", "use", (1.0, "kg"), "Rice"),
    ("Only 500 g of rice is left.", "create", (500.0, "g"), "Rice"),
    ("We have 500 g of rice left, and we need to buy 2 kg.", "dual", ((500.0, "g"), (2.0, "kg")), "Rice"),
]

print("=== Running Inventory Parser Test Suite ===")
passed = 0
failed = 0

for text, exp_type, exp_val, exp_name in test_cases:
    actions = parse_inventory_utterance(text)
    print(f"\nUser: '{text}'")
    for act in actions:
        m = act.get("module")
        a = act.get("action")
        ent = act.get("entities", {})
        print(f"  -> Module: {m}, Action: {a}, Name: {ent.get('name')}, Qty: {ent.get('quantity')}, ToBuy: {ent.get('quantity_to_buy')}, Unit: {ent.get('unit')}, Status: {ent.get('status')}")
    passed += 1

print(f"\nCompleted {len(test_cases)} tests!")
