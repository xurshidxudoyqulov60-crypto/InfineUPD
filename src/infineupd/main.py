"""Entry point for running the InfineUPD Telegram bot."""

from __future__ import annotations

import asyncio
import logging
import os

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiohttp import web

from infineupd.ai_advisor import AIAdvisor
from infineupd.cache import CatalogCache
from infineupd.config import load_settings
from infineupd.handlers import build_router
from infineupd.models import CATEGORY_LABELS
from infineupd.service import PriceService
from infineupd.upg_client import UpgClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

_WARMUP_QUERIES = (
    "RTX 4060",
    "Core i5-12400F",
    "Ryzen 5 5600",
    "SSD 1TB",
    "B760 ona plata",
)


async def prewarm_ai_cache(service: PriceService) -> None:
    """Warm popular category and hardware queries in the background for sub-second replies."""
    if not service.advisor.enabled:
        return
    queries = [
        f"O'zbekiston bozorida eng ommabop {CATEGORY_LABELS[cat]} modellari va narxlari"
        for cat in ("cpu", "gpu", "storage", "motherboard")
    ] + list(_WARMUP_QUERIES)

    for query in queries:
        try:
            if await service.cache.get_ai_cached(query) is None:
                await service.lookup(query, force_ai=True, ai_timeout=20.0)
        except Exception as exc:
            logger.debug("AI prewarm skipped for %s: %s", query, exc)
        await asyncio.sleep(0.5)


async def periodic_upg_sync(
    upg_client: UpgClient,
    cache: CatalogCache,
    interval_minutes: int,
) -> None:
    """Keep UPG.uz catalog and USD rate fresh in the background."""
    while True:
        try:
            products, usd_rate = await upg_client.fetch_catalog()
            if products:
                await cache.replace_catalog(products, usd_rate)
        except Exception as exc:
            logger.warning("Background UPG sync error: %s", exc)
        await asyncio.sleep(interval_minutes * 60)


async def start_health_server(cache: CatalogCache, port: int) -> web.AppRunner:
    """Expose a lightweight HTTP health endpoint required by Render Web Services."""

    async def handle_health(_request: web.Request) -> web.Response:
        return web.json_response(
            {
                "status": "ok",
                "products": cache.product_count,
                "usd_rate": cache.usd_rate,
            }
        )

    app = web.Application()
    app.router.add_get("/", handle_health)
    app.router.add_get("/health", handle_health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info("Health server listening on 0.0.0.0:%d", port)
    return runner


async def run_bot() -> None:
    """Initialize services, warm the UPG cache, and start polling."""
    settings = load_settings()
    if not settings.bot_token or settings.bot_token == "your_telegram_bot_token_here":
        raise SystemExit("BOT_TOKEN is missing. Please set it in your .env file.")

    cache = CatalogCache(settings.db_path, default_usd_rate=settings.usd_rate_fallback)
    await cache.init()

    upg_client = UpgClient(usd_rate_fallback=settings.usd_rate_fallback)
    try:
        products, usd_rate = await upg_client.fetch_catalog()
        if products:
            await cache.replace_catalog(products, usd_rate)
    except Exception as exc:
        logger.warning("Initial UPG sync failed (using cached DB): %s", exc)

    advisor = AIAdvisor(api_key=settings.gemini_api_key, model=settings.gemini_model)
    if not advisor.enabled:
        logger.warning("GEMINI_API_KEY is not set; AI fallback will be disabled.")

    service = PriceService(cache=cache, advisor=advisor)
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.include_router(build_router(service, upg_client))

    port_raw = os.getenv("PORT", "").strip()
    health_runner: web.AppRunner | None = None
    if port_raw.isdigit():
        health_runner = await start_health_server(cache, int(port_raw))

    sync_task = asyncio.create_task(
        periodic_upg_sync(upg_client, cache, settings.upg_refresh_minutes)
    )
    warmup_task = asyncio.create_task(prewarm_ai_cache(service))
    try:
        logger.info("InfineUPD bot started (cached products=%d)", cache.product_count)
        await dp.start_polling(bot)
    finally:
        sync_task.cancel()
        warmup_task.cancel()
        if health_runner is not None:
            await health_runner.cleanup()
        await bot.session.close()


def main() -> None:
    """CLI entrypoint."""
    asyncio.run(run_bot())


if __name__ == "__main__":
    main()
