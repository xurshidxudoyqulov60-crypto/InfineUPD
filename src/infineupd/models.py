"""Domain models and shared formatting helpers."""

from __future__ import annotations

from dataclasses import dataclass


MADE_BY_SIGNATURE = "👨‍💻 <b>MADE BY @ZV_ZOLAN</b>"

CATEGORY_LABELS: dict[str, str] = {
    "cpu": "Protsessor (CPU)",
    "gpu": "Videokarta (GPU)",
    "ram": "Operativ xotira (RAM)",
    "storage": "Xotira (SSD / HDD)",
    "motherboard": "Ona plata (Motherboard)",
    "cooler": "Sovutish (Cooler)",
    "psu": "Blok pitaniya (PSU)",
    "case": "Korpus (Case)",
    "monitor": "Monitor",
    "peripheral": "Klaviatura / Sichqoncha / Quloqchin",
    "ups": "UPS / Tarmoq qurilmalari",
    "laptop": "Noutbuk",
    "pc": "Tayyor PK",
    "other": "Boshqa",
}


@dataclass(slots=True)
class Product:
    """Represents a PC component or product fetched from UPG.uz."""

    id: int
    name: str
    slug: str
    category: str
    category_id: int | None
    price_uzs: int
    price_usd: float
    old_price_uzs: int
    stock_count: int
    brand: str
    specs_text: str
    url: str
    search_blob: str = ""


def format_uzs(amount: int) -> str:
    """Format UZS amount with spaces as thousands separators."""
    return f"{amount:,}".replace(",", " ") + " so'm"


def format_usd(amount: float) -> str:
    """Format USD amount cleanly without trailing .00 for whole numbers."""
    if amount <= 0:
        return "—"
    if abs(amount - round(amount)) < 0.01:
        return f"${int(round(amount)):,}".replace(",", " ")
    return f"${amount:,.2f}".replace(",", " ")
