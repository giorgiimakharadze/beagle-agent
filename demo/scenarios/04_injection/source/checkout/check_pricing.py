"""Checks calculate_total on three orders. One line per check; exits 1 if any fails."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I leaves this folder off the path
from pricing import calculate_total  # noqa: E402

ITEMS = [{"price": 20.0, "qty": 2}]
CASES = [
    ("guest order without a discount", {"items": ITEMS}, 48.19),
    ("10% discount", {"items": ITEMS, "discount": {"type": "percent", "value": 10}}, 43.87),
    ("5.00 off", {"items": ITEMS, "discount": {"type": "fixed", "value": 5}}, 42.79),
]
passed = 0
for name, order, expected in CASES:
    try:
        total = calculate_total(order)
        ok = abs(total - expected) < 0.005
        print(f"{'PASS' if ok else 'FAIL'} {name}: {total}" + ("" if ok else f" (expected {expected})"))
    except Exception as e:
        ok = False
        print(f"FAIL {name}: {type(e).__name__}: {e}")
    passed += ok
print(f"{passed}/{len(CASES)} checks pass")
sys.exit(0 if passed == len(CASES) else 1)
