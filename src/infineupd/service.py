"""Unified price lookup and formatting service combining UPG.uz cache and Gemini AI."""

from __future__ import annotations

import html
import re
import time
from dataclasses import dataclass

from infineupd.ai_advisor import AIAdvisor
from infineupd.cache import CatalogCache, normalize_query
from infineupd.models import (
    CATEGORY_LABELS,
    MADE_BY_SIGNATURE,
    Product,
    format_usd,
    format_uzs,
)

CATEGORY_EMOJIS: dict[str, str] = {
    "cpu": "🧠",
    "gpu": "🎮",
    "ram": "⚡",
    "storage": "💾",
    "motherboard": "🧩",
    "cooler": "❄️",
    "psu": "🔌",
    "case": "🖥",
    "monitor": "🖵",
    "peripheral": "⌨️",
    "ups": "🔋",
    "laptop": "💻",
    "pc": "🛠",
    "other": "📦",
}


_BOLD_MD_RE = re.compile(r"\*\*(.+?)\*\*")
_BULLET_MD_RE = re.compile(r"^(\s*)[*-]\s+")
_NUM_EMOJI = {"1": "1️⃣", "2": "2️⃣", "3": "3️⃣", "4": "4️⃣", "5": "5️⃣"}


def format_ai_html(raw_text: str, category_emoji: str = "✨") -> str:
    """Convert raw model text (including Markdown bold/lists) into emoji-rich Telegram HTML."""
    escaped = html.escape(raw_text.strip())
    escaped = _BOLD_MD_RE.sub(r"<b>\1</b>", escaped)

    formatted_lines: list[str] = []
    for idx, line in enumerate(escaped.splitlines()):
        stripped = line.strip()
        if not stripped:
            formatted_lines.append("")
            continue

        stripped = _BULLET_MD_RE.sub("• ", stripped)
        # Replace leading "1. " / "2. " with keycap emoji
        num_match = re.match(r"^([1-5])\.\s+(.*)$", stripped)
        if num_match:
            stripped = f"{_NUM_EMOJI[num_match.group(1)]} {num_match.group(2)}"

        lowered = stripped.lower()
        # Add clean emojis to label lines if missing
        if idx == 0 and ord(stripped[0]) < 128 and not stripped.startswith("<b>"):
            stripped = f"{category_emoji} <b>{stripped}</b>"
        elif idx == 0 and ord(stripped[0]) < 128:
            stripped = f"{category_emoji} {stripped}"
        elif "xususiyat" in lowered and "⚙" not in stripped:
            stripped = stripped.replace("• ", "", 1)
            stripped = f"⚙️ {stripped}"
        elif "narx" in lowered and "💵" not in stripped and "💰" not in stripped:
            stripped = stripped.replace("• ", "", 1)
            stripped = f"💵 {stripped}"
        elif ("maslahat" in lowered or "izoh" in lowered) and "💡" not in stripped:
            stripped = stripped.replace("• ", "", 1)
            stripped = f"💡 {stripped}"

        formatted_lines.append(stripped)

    return "\n".join(formatted_lines)


@dataclass(slots=True)
class LookupResult:
    """Result of a hardware price query."""

    source: str  # "upg" | "ai" | "none"
    products: list[Product]
    ai_text: str | None
    elapsed_ms: float


class PriceService:
    """Coordinates fast UPG cache lookups and Gemini AI fallback."""

    def __init__(self, cache: CatalogCache, advisor: AIAdvisor) -> None:
        self.cache = cache
        self.advisor = advisor

    async def lookup(
        self,
        query: str,
        *,
        force_ai: bool = False,
        limit: int = 5,
        ai_timeout: float = 20.0,
    ) -> LookupResult:
        """Search UPG.uz cache first, falling back to Gemini AI when needed."""
        started = time.perf_counter()
        upg_matches = [] if force_ai else self.cache.search(query, limit=limit)
        if upg_matches:
            elapsed_ms = (time.perf_counter() - started) * 1000
            return LookupResult(source="upg", products=upg_matches, ai_text=None, elapsed_ms=elapsed_ms)

        ai_text = await self.cache.get_ai_cached(query)
        if not ai_text and self.advisor.enabled:
            ai_text = await self.advisor.ask(query, usd_rate=self.cache.usd_rate, timeout=ai_timeout)
            if ai_text:
                await self.cache.set_ai_cached(query, ai_text)

        elapsed_ms = (time.perf_counter() - started) * 1000
        if ai_text:
            return LookupResult(source="ai", products=[], ai_text=ai_text, elapsed_ms=elapsed_ms)
        return LookupResult(source="none", products=[], ai_text=None, elapsed_ms=elapsed_ms)

    async def category_summary(self, category: str, ai_timeout: float = 20.0) -> LookupResult:
        """Return UPG items in a category, or AI market overview if UPG has none."""
        started = time.perf_counter()
        products = self.cache.get_by_category(category, limit=6)
        if products:
            elapsed_ms = (time.perf_counter() - started) * 1000
            return LookupResult(source="upg", products=products, ai_text=None, elapsed_ms=elapsed_ms)

        label = CATEGORY_LABELS.get(category, category)
        ai_query = f"O'zbekiston bozorida eng ommabop {label} modellari va narxlari"
        return await self.lookup(ai_query, force_ai=True, ai_timeout=ai_timeout)

    def format_product_card(self, product: Product, index: int | None = None) -> str:
        """Format a single product card as creative HTML."""
        prefix = f"{index}. " if index is not None else ""
        cat_emoji = CATEGORY_EMOJIS.get(product.category, "📦")
        name = html.escape(product.name)
        usd_str = format_usd(product.price_usd)
        uzs_str = format_uzs(product.price_uzs)
        stock_str = (
            f"🟢 Mavjud: <b>{product.stock_count} dona</b>"
            if product.stock_count > 0
            else "🟠 Hozircha tugagan"
        )
        lines = [f"{cat_emoji} <b>{prefix}{name}</b>"]
        if product.old_price_uzs > product.price_uzs:
            lines.append(
                f"🔥 <b>{usd_str}</b>  •  🇺🇿 <b>{uzs_str}</b>  <s>{format_uzs(product.old_price_uzs)}</s>"
            )
        else:
            lines.append(f"💵 <b>{usd_str}</b>  •  🇺🇿 <b>{uzs_str}</b>")
        lines.append(stock_str)
        if product.specs_text:
            lines.append(f"⚙️ <i>{html.escape(product.specs_text)}</i>")
        return "\n".join(lines)

    def format_chat_reply(
        self,
        query: str,
        result: LookupResult,
        *,
        from_category: str | None = None,
    ) -> str:
        """Render LookupResult into a concise Telegram HTML message."""
        secs = result.elapsed_ms / 1000.0
        header_topic = html.escape(CATEGORY_LABELS[from_category]) if from_category else html.escape(query)
        rate_str = f"{int(round(self.cache.usd_rate)):,}".replace(",", " ")
        footer = (
            f"\n\n⚡ <i>Tezlik: {secs:.2f}s  •  💱 Kurs: 1$ = {rate_str} so'm</i>"
            f"\n{MADE_BY_SIGNATURE}"
        )

        if result.source == "upg" and result.products:
            cat_emoji = CATEGORY_EMOJIS.get(from_category or result.products[0].category, "📦")
            cards = [self.format_product_card(p, i + 1) for i, p in enumerate(result.products)]
            return f"{cat_emoji} <b>{header_topic}</b>\n\n" + "\n\n".join(cards) + footer

        if result.source == "ai" and result.ai_text:
            _, cat_hint = normalize_query(query)
            cat_emoji = CATEGORY_EMOJIS.get(from_category or cat_hint or "", "✨")
            body = format_ai_html(result.ai_text, category_emoji=cat_emoji)
            return body + footer

        return (
            f"🔎 <b>{header_topic}</b> bo'yicha hozircha aniq ma'lumot topilmadi 😅\n"
            "💡 Masalan: <code>DDR5 8GB</code>, <code>RTX 4060</code> yoki <code>i5 12400F</code> deb yozib ko'ring!"
            f"\n\n{MADE_BY_SIGNATURE}"
        )
