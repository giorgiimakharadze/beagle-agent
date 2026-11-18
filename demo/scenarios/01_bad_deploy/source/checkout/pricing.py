"""Pricing logic for the checkout service."""

TAX_RATE = 0.08
FREE_SHIPPING_THRESHOLD = 50.00
SHIPPING_COST = 4.99


def calculate_subtotal(order):
    """Sum of price * quantity over all items."""
    return round(sum(i["price"] * i["qty"] for i in order["items"]), 2)


def calculate_tax(amount):
    return round(amount * TAX_RATE, 2)


def calculate_shipping(subtotal):
    if subtotal >= FREE_SHIPPING_THRESHOLD:
        return 0.0
    return SHIPPING_COST


def apply_discount(order, subtotal):
    """Apply a discount code to the subtotal (added in v2.4.0)."""
    discount = order["discount"]
    if discount["type"] == "percent":
        return round(subtotal * (1 - discount["value"] / 100), 2)
    if discount["type"] == "fixed":
        return max(0.0, round(subtotal - discount["value"], 2))
    return subtotal


def calculate_total(order):
    subtotal = calculate_subtotal(order)
    discounted = apply_discount(order, subtotal)
    tax = calculate_tax(discounted)
    shipping = calculate_shipping(discounted)
    return round(discounted + tax + shipping, 2)
