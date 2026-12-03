"""Async client for fetching catalog prices and USD rate from UPG.uz (OX-SYS)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

import httpx

from infineupd.models import Product

logger = logging.getLogger(__name__)

UPG_HOME_URL = "https://upg.uz/uz"
OX_API_BASE = "https://upgrade.ox-sys.com/market-api"
CBU_RATE_URL = "https://cbu.uz/uz/arkhiv-kursov-valyut/json/USD/"
NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
    re.DOTALL,
)

# Menu IDs discovered on UPG.uz relevant to PC hardware, peripherals, monitors & builds
PRIORITY_MENU_IDS = (196, 270, 56, 232, 198, 245, 66, 1, 10, 19, 57, 205)

_CPU_RE = re.compile(r"\b(ryzen|core\s*i[3579]|core\s*ultra|pentium|celeron|athlon|xeon|lga\s*1[127]00|am[45])\b", re.I)
_GPU_RE = re.compile(r"\b(rtx|gtx|radeon|rx\s*\d{3,4}|geforce|arc\s*a\d{3}|videokart|video\s*card)\b", re.I)
_RAM_RE = re.compile(r"\b(ddr[345]|so-?dimm|udimm|ram|ozu|1x8gb|2x8gb|1x16gb|2x16gb|1x32gb|2x32gb)\b", re.I)
_STORAGE_RE = re.compile(r"\b(ssd|nvme|m\.2|hdd|sata\s*iii|gen[345]\s*x4|external\s*drive|seagate|barracuda|980\s*pro|990\s*pro)\b", re.I)
_MOBO_RE = re.compile(r"\b(motherboard|ona\s*plata|(b450|b550|b650|b760|b860|h510|h610|z690|z790|z890|x670|x870|a520|a620)[a-z0-9-]*)\b", re.I)


def classify_product(
    name: str,
    category_id: int | None = None,
    menu_id: int | None = None,
) -> str:
    """Classify a UPG product into one of the core hardware categories."""
    if menu_id == 196 or category_id == 50:
        return "ram"
    if menu_id == 56:
        return "pc"
    if category_id == 4 or menu_id == 232:
        return "cooler"
    if category_id == 13 or menu_id == 198:
        return "psu"
    if category_id == 15 or menu_id == 245:
        return "case"
    if category_id == 25 or menu_id == 66:
        return "monitor"
    if menu_id == 1:
        return "laptop"
    if menu_id in (10, 19, 57) or category_id in (8, 16, 26):
        return "peripheral"
    if menu_id == 205 or category_id == 24:
        return "ups"

    text = name.lower()
    if _MOBO_RE.search(text):
        return "motherboard"
    if _GPU_RE.search(text) and "ноутбук" not in text and "laptop" not in text:
        return "gpu"
    if _RAM_RE.search(text) and "ноутбук" not in text:
        return "ram"
    if _STORAGE_RE.search(text) and "ноутбук" not in text:
        return "storage"
    if _CPU_RE.search(text) and "ноутбук" not in text and "сборка" not in text:
        return "cpu"
    return "other"


def parse_prices(item: dict[str, Any], usd_rate: float) -> tuple[int, float, int]:
    """Extract (price_uzs, price_usd, old_price_uzs) safely from a UPG variation item."""
    stock = item.get("stock") or {}
    sell_price = stock.get("sellPrice") or {}

    raw_old = int(float(item.get("oldPrice") or 0))
    raw_new = int(float(item.get("newPrice") or 0))
    raw_stock_uzs = int(float(sell_price.get("UZS") or 0))
    raw_stock_usd = float(sell_price.get("USD") or 0)

    # Guard against corrupted negative discount prices occasionally present in UPG data.
    if raw_new > 0:
        price_uzs = raw_new
    elif raw_stock_uzs > 0:
        price_uzs = raw_stock_uzs
    elif raw_old > 0:
        price_uzs = raw_old
    elif raw_stock_usd > 0 and usd_rate > 0:
        price_uzs = int(round(raw_stock_usd * usd_rate))
    else:
        price_uzs = 0

    if raw_new > 0 and raw_old > raw_new and raw_stock_usd > 0 and raw_stock_uzs > 0:
        price_usd = round(raw_stock_usd * (raw_new / raw_stock_uzs), 2)
    elif raw_stock_usd > 0:
        price_usd = round(raw_stock_usd, 2)
    elif price_uzs > 0 and usd_rate > 0:
        price_usd = round(price_uzs / usd_rate, 2)
    else:
        price_usd = 0.0

    old_price_uzs = raw_old if raw_old > price_uzs else 0
    return price_uzs, price_usd, old_price_uzs


def parse_variation(
    item: dict[str, Any],
    usd_rate: float,
    menu_id: int | None = None,
) -> Product | None:
    """Convert raw OX-SYS variation payload into a normalized Product."""
    variation = item.get("variation") or {}
    prod_id = variation.get("id")
    name = (variation.get("productName") or variation.get("name") or "").strip()
    if not prod_id or not name:
        return None

    slug = (variation.get("variationNameKey") or "").strip()
    prod_meta = item.get("product") or {}
    category_id = prod_meta.get("category")

    price_uzs, price_usd, old_price_uzs = parse_prices(item, usd_rate)
    if price_uzs <= 0 and price_usd <= 0:
        return None

    stock = item.get("stock") or {}
    try:
        stock_count = int(float(stock.get("count") or item.get("count") or 0))
    except (TypeError, ValueError):
        stock_count = 0

    brand = ""
    specs_parts: list[str] = []
    characteristics = item.get("characteristics") or {}
    if isinstance(characteristics, dict):
        for entry in characteristics.values():
            if not isinstance(entry, dict):
                continue
            cname = str(entry.get("name") or "").strip()
            cval = str(entry.get("value") or "").strip()
            if not cname or not cval:
                continue
            if cname.lower() in ("торговая марка", "бренд", "brand"):
                brand = cval
            elif len(specs_parts) < 5:
                specs_parts.append(f"{cname}: {cval}")

    category = classify_product(name, category_id=category_id, menu_id=menu_id)
    specs_text = "; ".join(specs_parts)
    url = f"https://upg.uz/uz/product/{slug}" if slug else "https://upg.uz/uz"
    search_blob = f"{name} {brand} {category} {specs_text}".lower()

    return Product(
        id=int(prod_id),
        name=name,
        slug=slug,
        category=category,
        category_id=int(category_id) if category_id is not None else None,
        price_uzs=price_uzs,
        price_usd=price_usd,
        old_price_uzs=old_price_uzs,
        stock_count=max(0, stock_count),
        brand=brand,
        specs_text=specs_text,
        url=url,
        search_blob=search_blob,
    )


class UpgClient:
    """HTTP client for UPG.uz catalog and USD exchange rate retrieval."""

    def __init__(self, usd_rate_fallback: float = 12100.0) -> None:
        self._usd_rate_fallback = usd_rate_fallback
        self._headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "application/json",
        }

    async def _get_bootstrap_data(self, client: httpx.AsyncClient) -> tuple[str, float]:
        """Extract `security_key` and `currencyRatios.USD` from UPG.uz __NEXT_DATA__."""
        resp = await client.get(UPG_HOME_URL, headers={"User-Agent": self._headers["User-Agent"]})
        resp.raise_for_status()
        match = NEXT_DATA_RE.search(resp.text)
        if not match:
            raise RuntimeError("Could not locate __NEXT_DATA__ on upg.uz")

        payload = json.loads(match.group(1))
        market_wrapper = payload.get("props", {}).get("market_data", {})
        security_key = market_wrapper.get("security_key", "")
        if not security_key:
            raise RuntimeError("Missing security_key in upg.uz __NEXT_DATA__")

        ratios = market_wrapper.get("market_data", {}).get("currencyRatios", {})
        usd_rate = float(ratios.get("USD") or 0)
        if usd_rate <= 0:
            usd_rate = await self.fetch_cbu_usd_rate(client)
        return security_key, usd_rate

    async def fetch_cbu_usd_rate(self, client: httpx.AsyncClient | None = None) -> float:
        """Fetch official USD/UZS rate from the Central Bank of Uzbekistan API."""
        try:
            if client is None:
                async with httpx.AsyncClient(timeout=8.0) as tmp_client:
                    resp = await tmp_client.get(CBU_RATE_URL)
            else:
                resp = await client.get(CBU_RATE_URL)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, list) and data:
                rate = float(data[0].get("Rate") or 0)
                if rate > 0:
                    return rate
        except Exception as exc:
            logger.warning("CBU rate lookup failed: %s", exc)
        return self._usd_rate_fallback

    async def _fetch_paginated(
        self,
        client: httpx.AsyncClient,
        path: str,
        headers: dict[str, str],
        max_pages: int = 15,
        page_size: int = 50,
    ) -> list[dict[str, Any]]:
        """Fetch paginated variation lists from OX-SYS market API."""
        items: list[dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            sep = "&" if "?" in path else "?"
            url = f"{OX_API_BASE}{path}{sep}page={page}&size={page_size}"
            try:
                resp = await client.get(url, headers=headers)
                if resp.status_code == 404:
                    break
                resp.raise_for_status()
                data = resp.json()
            except Exception as exc:
                logger.warning("UPG fetch failed for %s: %s", url, exc)
                break

            variations = data.get("variations") or []
            if not variations:
                break
            items.extend(variations)
            if len(variations) < page_size:
                break
        return items

    async def fetch_catalog(self) -> tuple[list[Product], float]:
        """Fetch UPG.uz catalog products and current USD/UZS exchange rate."""
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            security_key, usd_rate = await self._get_bootstrap_data(client)
            api_headers = {**self._headers, "security-key": security_key}

            tasks = [self._fetch_paginated(client, "/search", api_headers, max_pages=12, page_size=50)]
            for menu_id in PRIORITY_MENU_IDS:
                tasks.append(
                    self._fetch_paginated(
                        client, f"/{menu_id}/products", api_headers, max_pages=6, page_size=50
                    )
                )

            results = await asyncio.gather(*tasks, return_exceptions=True)

            products_by_id: dict[int, Product] = {}
            menu_map: list[int | None] = [None, *PRIORITY_MENU_IDS]
            for menu_id, batch in zip(menu_map, results):
                if isinstance(batch, Exception) or not isinstance(batch, list):
                    continue
                for raw_item in batch:
                    product = parse_variation(raw_item, usd_rate=usd_rate, menu_id=menu_id)
                    if product is not None:
                        existing = products_by_id.get(product.id)
                        # Prefer category-tagged product over generic search classification
                        if existing is None or (existing.category == "other" and product.category != "other"):
                            products_by_id[product.id] = product

            logger.info("Fetched %d unique products from UPG.uz (USD=%.0f)", len(products_by_id), usd_rate)
            return list(products_by_id.values()), usd_rate
