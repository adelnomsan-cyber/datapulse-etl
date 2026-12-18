"""Seeded reference lists.

These identifiers are the contract between the fixture generator and the
importer: a row whose ``store_id`` or ``product_id`` is not in these lists is
rejected with ``E_UNKNOWN_STORE`` / ``E_UNKNOWN_PRODUCT``.

The same rows are inserted by the first Alembic migration, so the database and
the generator cannot drift apart silently.
"""

from __future__ import annotations

STORES: tuple[tuple[str, str], ...] = (
    ("S001", "Alexandria Central"),
    ("S002", "Cairo Downtown"),
    ("S003", "Giza Pyramids"),
    ("S004", "Damanhour Market"),
    ("S005", "Tanta Station"),
)

PRODUCTS: tuple[tuple[str, str, str], ...] = (
    ("P001", "Wireless Earbuds", "Electronics"),
    ("P002", "USB-C Charger 65W", "Electronics"),
    ("P003", "Mechanical Keyboard", "Electronics"),
    ("P004", "27in Monitor", "Electronics"),
    ("P005", "Power Bank 20000", "Electronics"),
    ("P006", "Arabica Coffee 1kg", "Grocery"),
    ("P007", "Olive Oil 1L", "Grocery"),
    ("P008", "Basmati Rice 5kg", "Grocery"),
    ("P009", "Green Tea 200g", "Grocery"),
    ("P010", "Mineral Water 6x1.5L", "Grocery"),
    ("P011", "Cotton Towel Set", "Household"),
    ("P012", "Laundry Detergent 3L", "Household"),
    ("P013", "Storage Box 50L", "Household"),
    ("P014", "LED Bulb 9W", "Household"),
    ("P015", "Dish Rack", "Household"),
    ("P016", "Cotton T-Shirt", "Apparel"),
    ("P017", "Running Socks 3-Pack", "Apparel"),
    ("P018", "Rain Jacket", "Apparel"),
    ("P019", "Yoga Mat", "Sports"),
    ("P020", "Adjustable Dumbbell 20kg", "Sports"),
)

STORE_IDS: frozenset[str] = frozenset(store_id for store_id, _ in STORES)
PRODUCT_IDS: frozenset[str] = frozenset(product_id for product_id, _, _ in PRODUCTS)
PRODUCT_CATEGORY: dict[str, str] = {pid: category for pid, _, category in PRODUCTS}
STORE_NAME: dict[str, str] = dict(STORES)
PRODUCT_NAME: dict[str, str] = {pid: name for pid, name, _ in PRODUCTS}
CATEGORIES: tuple[str, ...] = tuple(sorted({category for _, _, category in PRODUCTS}))
