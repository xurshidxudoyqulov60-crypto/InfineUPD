"""Unit tests for UPG parsing, fast cache search, and AI fallback service."""

from __future__ import annotations

from pathlib import Path

from infineupd.cache import CatalogCache, normalize_query
from infineupd.models import Product
from infineupd.service import PriceService
from infineupd.upg_client import classify_product, parse_prices, parse_variation


def test_parse_prices_handles_negative_discount() -> None:
    item = {
        "oldPrice": 968000,
        "newPrice": -653400,
        "stock": {"sellPrice": {"UZS": 968000, "USD": 80}},
    }
    uzs, usd, old_uzs = parse_prices(item, usd_rate=12100.0)
    assert uzs == 968000
    assert usd == 80.0
    assert old_uzs == 0


def test_parse_prices_handles_valid_discount() -> None:
    item = {
        "oldPrice": 1512500,
        "newPrice": 363000,
        "stock": {"sellPrice": {"UZS": 1512500, "USD": 125}},
    }
    uzs, usd, old_uzs = parse_prices(item, usd_rate=12100.0)
    assert uzs == 363000
    assert usd == 30.0
    assert old_uzs == 1512500


def test_parse_variation_and_classify() -> None:
    raw = {
        "variation": {
            "id": 9001,
            "productName": "LTGSTG 1x8GB 5600MHz Black OEM",
            "variationNameKey": "ltgstg-1x8gb-5600mhz-black-oem-9001",
        },
        "oldPrice": 1458000,
        "newPrice": 1458000,
        "count": "1.00",
        "stock": {"sellPrice": {"UZS": 1458000, "USD": 120}, "count": 1},
        "product": {"category": 50},
        "characteristics": {
            "1": {"name": "Торговая марка", "value": "LTGSTG"},
        },
    }
    product = parse_variation(raw, usd_rate=12100.0, menu_id=196)
    assert product is not None
    assert product.category == "ram"
    assert product.brand == "LTGSTG"
    assert product.price_usd == 120.0
    assert product.stock_count == 1
    assert classify_product("MSI PRO B760M-P DDR5") == "motherboard"
    assert classify_product("NVIDIA GeForce RTX 4060") == "gpu"
    assert classify_product("Samsung 990 PRO 1TB NVMe SSD") == "storage"
    assert classify_product("Intel Core i5-12400F") == "cpu"
    assert classify_product("Samsung Odyssey G6 27\"", category_id=25, menu_id=66) == "monitor"
    assert classify_product("HyperX Alloy Origins", category_id=16, menu_id=10) == "peripheral"


def test_normalize_query_uzbek_ram() -> None:
    tokens, category = normalize_query("Ram 8 gblik narxi qancha?")
    assert category == "ram"
    assert "8gb" in tokens
    assert "ram" in tokens


async def test_cache_search_and_ai_fallback(tmp_path: Path) -> None:
    cache = CatalogCache(tmp_path / "test.db", default_usd_rate=12100.0)
    await cache.init()

    ram_item = Product(
        id=1,
        name="LTGSTG 1x8GB 5600MHz Black OEM",
        slug="ltgstg-1x8gb",
        category="ram",
        category_id=50,
        price_uzs=1458000,
        price_usd=120.0,
        old_price_uzs=0,
        stock_count=2,
        brand="LTGSTG",
        specs_text="DDR5",
        url="https://upg.uz/uz/product/ltgstg-1x8gb",
        search_blob="ltgstg 1x8gb 5600mhz black oem ltgstg ram ddr5",
    )
    cooler_item = Product(
        id=2,
        name="Arctic Freezer 36 A-RGB White",
        slug="arctic-freezer-36",
        category="cooler",
        category_id=4,
        price_uzs=675000,
        price_usd=55.1,
        old_price_uzs=0,
        stock_count=4,
        brand="Arctic",
        specs_text="",
        url="https://upg.uz/uz/product/arctic-freezer-36",
        search_blob="arctic freezer 36 a-rgb white arctic cooler",
    )
    await cache.replace_catalog([ram_item, cooler_item], usd_rate=12100.0)

    class StubAdvisor:
        enabled = True

        def __init__(self) -> None:
            self.calls = 0

        async def ask(self, query: str, usd_rate: float, timeout: float = 2.6) -> str | None:
            self.calls += 1
            return f"RTX 4060 taxminan $320 (~{int(320 * usd_rate):,} so'm)".replace(",", " ")

    advisor = StubAdvisor()
    service = PriceService(cache=cache, advisor=advisor)  # type: ignore[arg-type]

    # 1. UPG hit for "Ram 8 gblik"
    res_ram = await service.lookup("Ram 8 gblik")
    assert res_ram.source == "upg"
    assert len(res_ram.products) == 1
    assert res_ram.products[0].id == 1
    assert res_ram.elapsed_ms < 500
    assert advisor.calls == 0

    # 2. UPG miss -> Gemini AI fallback
    res_gpu = await service.lookup("RTX 4060")
    assert res_gpu.source == "ai"
    assert res_gpu.ai_text is not None and "$320" in res_gpu.ai_text
    assert advisor.calls == 1

    # 3. Repeated AI query hits SQLite AI cache (0 extra AI calls)
    res_gpu_cached = await service.lookup("rtx 4060")
    assert res_gpu_cached.source == "ai"
    assert advisor.calls == 1

    # 4. CPU model query does not fall back to unrelated prebuilt PCs in UPG
    assert cache.search("i5 12400F") == []

    # 5. Formatted replies never mention UPG or AI and include signature
    import re
    for q, res in (("Ram 8 gblik", res_ram), ("RTX 4060", res_gpu)):
        rendered = service.format_chat_reply(q, res)
        assert not re.search(r"\b(upg|ai)\b", rendered, re.I)
        assert rendered.endswith("MADE BY @ZV_ZOLAN</b>")


async def test_health_server_responds_ok(tmp_path: Path) -> None:
    import httpx
    from infineupd.main import start_health_server

    cache = CatalogCache(tmp_path / "health.db", default_usd_rate=12100.0)
    await cache.init()
    runner = await start_health_server(cache, port=0)
    try:
        port = runner.addresses[0][1]
        async with httpx.AsyncClient(trust_env=False) as client:
            resp = await client.get(f"http://127.0.0.1:{port}/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"
    finally:
        await runner.cleanup()


async def test_search_history_roundtrip(tmp_path: Path) -> None:
    from infineupd.handlers import build_main_keyboard

    cache = CatalogCache(tmp_path / "hist.db", default_usd_rate=12100.0)
    await cache.init()
    await cache.add_history(12345, "Ram 8 gblik")
    await cache.add_history(12345, "RTX 4060")

    rows = await cache.get_history(12345, limit=10)
    assert [r[0] for r in rows] == ["RTX 4060", "Ram 8 gblik"]

    await cache.clear_history(12345)
    assert await cache.get_history(12345, limit=10) == []

    kb = build_main_keyboard()
    assert [btn.text for btn in kb.keyboard[0]] == ["price", "start", "history"]


def test_format_ai_html_converts_markdown_and_adds_emojis() -> None:
    from infineupd.service import format_ai_html

    sample = (
        "**1TB SSD uchun eng ommabop 2 ta variant:**\n"
        "1. **Kingston NV2 M.2 NVMe:**\n"
        "* Xususiyati: 3500 MB/s gacha\n"
        "* Narxi: **$60** (~726,000 so'm)"
    )
    out = format_ai_html(sample, category_emoji="💾")
    assert "**" not in out
    assert "<b>1TB SSD uchun eng ommabop 2 ta variant:</b>" in out
    assert "💾" in out
    assert "1️⃣" in out
    assert "⚙️" in out
    assert "💵" in out
