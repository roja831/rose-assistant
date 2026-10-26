"""
End-to-end test suite for Home Inventory & Shopping List module.
Tests parsing through orchestrator.understand, database execution, dual-state separation,
and non-inventory command isolation.
"""
import sys
import os
sys.path.insert(0, ".")
os.environ["ROSE_SECRET_KEY"] = "test_secret_key_rose_for_testing_12345678"
import asyncio
import uuid
from sqlalchemy import select, delete
from models.database import AsyncSessionLocal, User, InventoryItem, Medication
from app.intelligence.orchestrator import understand
from core.services.domain_services import process_actions


async def run_tests():
    async with AsyncSessionLocal() as db:
        # 1. Fetch or create test user
        u = (await db.execute(select(User))).scalars().first()
        if not u:
            u = User(id="test_user_inv", email="test@rose.ai", name="Test User", hashed_password="pw")
            db.add(u)
            await db.commit()
        user_id = u.id

        # Clean any prior test inventory items
        await db.execute(delete(InventoryItem).where(InventoryItem.user_id == user_id))
        await db.commit()

        print("\n=======================================================")
        print("  TEST 1: Out of stock - 'We are out of rice.'")
        print("=======================================================")
        plans = await understand(user_id, "conv1", "We are out of rice.", db)
        print("Plan:", plans)
        assert len(plans) == 1
        assert plans[0]["module"] == "inventory"
        assert plans[0]["action"] == "create"
        res = await process_actions(plans, user_id, db)
        await db.commit()
        print("Execution Result:", res)

        # Check DB
        rice = (await db.execute(select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name == "Rice"))).scalars().first()
        assert rice is not None, "Rice should exist in DB"
        assert rice.status == "out_of_stock"
        assert rice.need_status == "out_of_stock"
        assert rice.quantity == 0.0
        assert rice.quantity_to_buy is None
        assert rice.quantity_status == "unspecified"
        print(f"[PASS] DB: Rice -> stock: {rice.quantity}, to_buy: {rice.quantity_to_buy}, status: {rice.status}, need_status: {rice.need_status}")

        print("\n=======================================================")
        print("  TEST 2: Explicit need - 'Buy 2 litres of oil.'")
        print("=======================================================")
        plans = await understand(user_id, "conv1", "Buy 2 litres of oil.", db)
        print("Plan:", plans)
        assert len(plans) == 1
        assert plans[0]["module"] == "inventory"
        res = await process_actions(plans, user_id, db)
        await db.commit()

        oil = (await db.execute(select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name == "Cooking Oil"))).scalars().first()
        assert oil is not None
        assert oil.quantity_to_buy == 2.0
        assert oil.unit == "L"
        assert oil.category == "Cooking essentials"
        print(f"[PASS] DB: Cooking Oil -> to_buy: {oil.quantity_to_buy} {oil.unit}, category: {oil.category}")

        print("\n=======================================================")
        print("  TEST 3: Multi-item need - 'We need bread, eggs and milk.'")
        print("=======================================================")
        plans = await understand(user_id, "conv1", "We need bread, eggs and milk.", db)
        print("Plan count:", len(plans))
        assert len(plans) == 3
        res = await process_actions(plans, user_id, db)
        await db.commit()

        items = (await db.execute(select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name.in_(["Bread", "Eggs", "Milk"])))).scalars().all()
        assert len(items) == 3
        for item in items:
            print(f"[PASS] DB: {item.name} -> to_buy: {item.quantity_to_buy}, category: {item.category}, status: {item.status}")

        print("\n=======================================================")
        print("  TEST 4: Dual-state - 'We have 500 g of rice left, and we need to buy 2 kg.'")
        print("=======================================================")
        plans = await understand(user_id, "conv1", "We have 500 g of rice left, and we need to buy 2 kg.", db)
        print("Plan:", plans)
        res = await process_actions(plans, user_id, db)
        await db.commit()

        rice = (await db.execute(select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name == "Rice"))).scalars().first()
        assert rice.quantity == 500.0, f"Expected 500.0 g home stock, got {rice.quantity}"
        assert rice.quantity_to_buy == 2.0, f"Expected 2.0 kg to buy, got {rice.quantity_to_buy}"
        assert rice.unit == "kg"
        print(f"[PASS] DB Dual-state: Rice -> home stock: {rice.quantity} g, to buy: {rice.quantity_to_buy} {rice.unit}")

        print("\n=======================================================")
        print("  TEST 5: Update quantity - 'Change the rice quantity to 5 kg.'")
        print("=======================================================")
        plans = await understand(user_id, "conv1", "Change the rice quantity to 5 kg.", db)
        print("Plan:", plans)
        res = await process_actions(plans, user_id, db)
        await db.commit()

        rice = (await db.execute(select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name == "Rice"))).scalars().first()
        assert rice.quantity_to_buy == 5.0, f"Expected 5.0 kg to buy, got {rice.quantity_to_buy}"
        # Home stock must be preserved!
        assert rice.quantity == 500.0, f"Home stock should still be 500.0, got {rice.quantity}"
        print(f"[PASS] DB Update: Rice -> to buy: {rice.quantity_to_buy} {rice.unit}, preserved home stock: {rice.quantity}")

        print("\n=======================================================")
        print("  TEST 6: Purchase tracking - 'I bought the rice.'")
        print("=======================================================")
        plans = await understand(user_id, "conv1", "I bought the rice.", db)
        print("Plan:", plans)
        res = await process_actions(plans, user_id, db)
        await db.commit()

        rice = (await db.execute(select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name == "Rice"))).scalars().first()
        assert rice.purchase_status == "purchased"
        assert rice.quantity_to_buy == 0.0
        assert rice.quantity == 505.0  # 500 + 5 bought
        print(f"[PASS] DB Purchased: Rice -> purchase_status: {rice.purchase_status}, new stock: {rice.quantity}, to_buy: {rice.quantity_to_buy}")

        print("\n=======================================================")
        print("  TEST 7: Stock consumption - 'We used 1 kg of rice.'")
        print("=======================================================")
        plans = await understand(user_id, "conv1", "We used 1 kg of rice.", db)
        print("Plan:", plans)
        res = await process_actions(plans, user_id, db)
        await db.commit()

        rice = (await db.execute(select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name == "Rice"))).scalars().first()
        assert rice.quantity == 504.0
        print(f"[PASS] DB Used: Rice -> new stock: {rice.quantity}")

        print("\n=======================================================")
        print("  TEST 8: Query purchase - 'Have I bought the oil?'")
        print("=======================================================")
        plans = await understand(user_id, "conv1", "Have I bought the oil?", db)
        print("Plan:", plans)
        res = await process_actions(plans, user_id, db)
        print("Result:", res["success"][0]["message"])
        assert "Cooking Oil" in res["success"][0]["message"]

        print("\n=======================================================")
        print("  TEST 9: Read shopping list - 'What do we need to buy?'")
        print("=======================================================")
        plans = await understand(user_id, "conv1", "What do we need to buy?", db)
        print("Plan:", plans)
        res = await process_actions(plans, user_id, db)
        print("Shopping list output:\n", res["success"][0]["message"])

        print("\n=======================================================")
        print("  TEST 10: Delete item - 'Remove biscuits from my shopping list.'")
        print("=======================================================")
        # First add biscuits
        p_add = await understand(user_id, "conv1", "Add two packets of biscuits to my shopping list.", db)
        await process_actions(p_add, user_id, db)
        await db.commit()
        bisc = (await db.execute(select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name == "Biscuits"))).scalars().first()
        assert bisc is not None

        # Now remove
        p_del = await understand(user_id, "conv1", "Remove biscuits from my shopping list.", db)
        print("Plan del:", p_del)
        res = await process_actions(p_del, user_id, db)
        await db.commit()
        bisc_after = (await db.execute(select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name == "Biscuits"))).scalars().first()
        assert bisc_after is None, "Biscuits should be deleted"
        print("[PASS] DB Delete: Biscuits removed successfully")

        print("\n=======================================================")
        print("  TEST 11: Non-inventory isolation checks")
        print("=======================================================")
        p_chat = await understand(user_id, "conv1", "Hello Rose, how are you?", db)
        assert p_chat[0]["module"] != "inventory", f"Expected not inventory, got {p_chat}"
        print("[PASS] 'Hello Rose':", p_chat[0]["module"])

        p_med = await understand(user_id, "conv1", "Delete Vitamin C", db)
        assert p_med[0]["module"] == "medication", f"Expected medication, got {p_med}"
        assert p_med[0]["action"] == "delete"
        print("[PASS] 'Delete Vitamin C':", p_med[0]["module"], p_med[0]["action"], p_med[0]["entities"])

        p_exp = await understand(user_id, "conv1", "I spent 250 on groceries", db)
        assert p_exp[0]["module"] == "expense", f"Expected expense, got {p_exp}"
        print("[PASS] 'I spent 250 on groceries':", p_exp[0]["module"])

        print("\n=== ALL 11 END-TO-END TESTS PASSED COMPLETELY! ===\n")


if __name__ == "__main__":
    asyncio.run(run_tests())
