"""Prices are whole numbers of cents (demo stub)."""

PRICES_CENTS = {"mug": 1200, "poster": 1850, "sticker": 300}


def line_total(item: str, quantity: int) -> int:
    return PRICES_CENTS[item] * quantity


def cart_total(cart: dict[str, int]) -> int:
    return sum(line_total(item, qty) for item, qty in cart.items())


def format_cents(cents: int) -> str:
    return f"${cents // 100}.{cents % 100:02d}"
