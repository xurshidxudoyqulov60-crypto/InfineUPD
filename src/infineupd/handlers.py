"""Aiogram 3 handlers for chat commands, bottom menu, text search, history, and inline queries."""

from __future__ import annotations

import hashlib
import html
import logging
from datetime import datetime

from aiogram import F, Router
from aiogram.enums import ChatAction
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQuery,
    InlineQueryResultArticle,
    InputTextMessageContent,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

from infineupd.models import CATEGORY_LABELS, MADE_BY_SIGNATURE, format_usd, format_uzs
from infineupd.service import PriceService, format_ai_html
from infineupd.upg_client import UpgClient

logger = logging.getLogger(__name__)

CATEGORY_OPTIONS: tuple[tuple[str, str], ...] = (
    ("🧠 Protsessor (CPU)", "cpu"),
    ("🎮 Videokarta (GPU)", "gpu"),
    ("⚡ RAM (OZU)", "ram"),
    ("💾 Xotira (SSD/HDD)", "storage"),
    ("🧩 Ona plata (Motherboard)", "motherboard"),
)


def build_main_keyboard() -> ReplyKeyboardMarkup:
    """Create the persistent bottom keyboard with price, start, and history buttons."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="price"),
                KeyboardButton(text="start"),
                KeyboardButton(text="history"),
            ]
        ],
        resize_keyboard=True,
    )


def build_price_categories_keyboard() -> InlineKeyboardMarkup:
    """Create inline category buttons shown when the user selects `price`."""
    rows = [
        [
            InlineKeyboardButton(text="🧠 Protsessor (CPU)", callback_data="cat:cpu"),
            InlineKeyboardButton(text="🎮 Videokarta (GPU)", callback_data="cat:gpu"),
        ],
        [
            InlineKeyboardButton(text="⚡ RAM (OZU)", callback_data="cat:ram"),
            InlineKeyboardButton(text="💾 Xotira (SSD/HDD)", callback_data="cat:storage"),
        ],
        [
            InlineKeyboardButton(text="🧩 Ona plata", callback_data="cat:motherboard"),
            InlineKeyboardButton(text="🔌 Blok pitaniya", callback_data="cat:psu"),
        ],
        [
            InlineKeyboardButton(text="❄️ Sovutish (Cooler)", callback_data="cat:cooler"),
            InlineKeyboardButton(text="🖥 Korpus (Case)", callback_data="cat:case"),
        ],
        [
            InlineKeyboardButton(text="🖵 Monitor", callback_data="cat:monitor"),
            InlineKeyboardButton(text="⌨️ Periferiya", callback_data="cat:peripheral"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_router(service: PriceService, upg_client: UpgClient) -> Router:
    """Construct the Aiogram router wired to PriceService and UpgClient."""
    router = Router()

    @router.message(CommandStart())
    @router.message(F.text.casefold() == "start")
    async def cmd_start(message: Message) -> None:
        rate_str = f"{int(round(service.cache.usd_rate)):,}".replace(",", " ")
        await message.answer(
            "👋 <b>InfineUPD</b> kompyuter texnikasi va qismlari narx botiga xush kelibsiz!\n\n"
            "Men <b>barcha kompyuter qismlari</b> (protsessor, videokarta, RAM, SSD/HDD, ona plata, "
            "blok pitaniya, kuler, korpus, monitor, klaviatura, sichqoncha, noutbuk va boshqalar) "
            "narxlarini <b>tezkor</b> topib beraman.\n\n"
            "🔎 <b>Qanday ishlatish:</b>\n"
            "• Istalgan qism nomini yozing: <code>Ram 8 gblik</code>, <code>RTX 4060</code>, <code>i5 12400F</code>\n"
            "• Pastdagi <b>price</b> tugmasini bosib bo'limlarni ko'ring\n"
            "• <b>history</b> tugmasi orqali oxirgi qidiruvlaringizni ko'ring\n"
            "• Istalgan chatda inline qidiring: <code>@InfineUPD_bot RTX 4060</code>\n\n"
            f"📦 Bazadagi tovarlar: <b>{service.cache.product_count}</b> ta | "
            f"💵 Kurs: <b>1$ = {rate_str} so'm</b>\n\n"
            f"{MADE_BY_SIGNATURE}",
            reply_markup=build_main_keyboard(),
        )

    @router.message(Command("help"))
    async def cmd_help(message: Message) -> None:
        await cmd_start(message)

    @router.message(Command("price"))
    @router.message(F.text.casefold() == "price")
    async def cmd_price(message: Message) -> None:
        await message.answer(
            "💰 <b>Qaysi kompyuter qismi narxini bilmoqchisiz?</b>\n"
            "Quyidagi bo'limlardan birini tanlang yoki istalgan qism/qurilma nomini yozing "
            "(masalan: <code>Ram 8 gblik</code>, <code>RTX 4060</code>, <code>blok pitaniya 650W</code>, <code>monitor 27</code>):\n\n"
            f"{MADE_BY_SIGNATURE}",
            reply_markup=build_price_categories_keyboard(),
        )

    @router.message(Command("history"))
    @router.message(F.text.casefold() == "history")
    async def cmd_history(message: Message) -> None:
        user_id = message.from_user.id if message.from_user else 0
        items = await service.cache.get_history(user_id, limit=10)
        if not items:
            await message.answer(
                "📜 Qidiruv tarixi hozircha bo'sh.\n"
                "Istalgan kompyuter qismi nomini yozing (masalan: <code>RTX 4060</code>).\n\n"
                f"{MADE_BY_SIGNATURE}",
                reply_markup=build_main_keyboard(),
            )
            return

        lines = ["📜 <b>Oxirgi qidiruvlaringiz:</b>\n"]
        for idx, (q, ts) in enumerate(items, start=1):
            dt_str = datetime.fromtimestamp(ts).strftime("%d.%m %H:%M")
            lines.append(f"{idx}. <code>{html.escape(q)}</code> — <i>{dt_str}</i>")
        lines.append(f"\n{MADE_BY_SIGNATURE}")

        clear_kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🗑 Tarixni tozalash", callback_data="hist:clear")]
            ]
        )
        await message.answer("\n".join(lines), reply_markup=clear_kb)

    @router.callback_query(F.data == "hist:clear")
    async def handle_clear_history(callback: CallbackQuery) -> None:
        user_id = callback.from_user.id
        await service.cache.clear_history(user_id)
        await callback.answer("Tarix tozalandi")
        if callback.message:
            await callback.message.edit_text("🗑 Qidiruv tarixi tozalandi.")

    @router.callback_query(F.data.startswith("cat:"))
    async def handle_category_callback(callback: CallbackQuery) -> None:
        cat_key = (callback.data or "").removeprefix("cat:")
        if cat_key not in CATEGORY_LABELS:
            await callback.answer("Noma'lum kategoriya")
            return
        await callback.answer()
        if callback.message:
            await callback.message.bot.send_chat_action(
                chat_id=callback.message.chat.id, action=ChatAction.TYPING
            )
            result = await service.category_summary(cat_key, ai_timeout=20.0)
            await callback.message.answer(
                service.format_chat_reply(CATEGORY_LABELS[cat_key], result, from_category=cat_key),
                disable_web_page_preview=True,
            )

    @router.message(Command("kurs"))
    async def cmd_rate(message: Message) -> None:
        rate_str = f"{int(round(service.cache.usd_rate)):,}".replace(",", " ")
        sync_str = (
            datetime.fromtimestamp(service.cache.last_sync_ts).strftime("%Y-%m-%d %H:%M")
            if service.cache.last_sync_ts
            else "Hali yangilanmagan"
        )
        await message.answer(
            f"💵 Joriy kurs: <b>1 USD = {rate_str} so'm</b>\n"
            f"📦 Bazada: <b>{service.cache.product_count}</b> ta mahsulot\n"
            f"🕒 Oxirgi yangilanish: <code>{sync_str}</code>\n\n"
            f"{MADE_BY_SIGNATURE}"
        )

    @router.message(Command("refresh"))
    async def cmd_refresh(message: Message) -> None:
        status_msg = await message.answer("🔄 Katalog yangilanmoqda...")
        try:
            products, usd_rate = await upg_client.fetch_catalog()
            await service.cache.replace_catalog(products, usd_rate)
            rate_str = f"{int(round(usd_rate)):,}".replace(",", " ")
            await status_msg.edit_text(
                f"✅ Katalog yangilandi!\n"
                f"📦 Jami mahsulotlar: <b>{len(products)}</b> ta\n"
                f"💵 Kurs: <b>1$ = {rate_str} so'm</b>\n\n"
                f"{MADE_BY_SIGNATURE}"
            )
        except Exception as exc:
            logger.exception("Manual catalog refresh failed: %s", exc)
            await status_msg.edit_text(
                "⚠️ Yangilashda xatolik yuz berdi. Eski ma'lumotlar saqlanib qoldi.\n\n"
                f"{MADE_BY_SIGNATURE}"
            )

    @router.message(Command("ai"))
    async def cmd_ai(message: Message) -> None:
        query = (message.text or "").removeprefix("/ai").strip()
        if not query:
            await message.answer("Misol: <code>RTX 4060 narxi qancha?</code>")
            return
        if message.from_user:
            await service.cache.add_history(message.from_user.id, query)
        await message.bot.send_chat_action(chat_id=message.chat.id, action=ChatAction.TYPING)
        result = await service.lookup(query, force_ai=True, ai_timeout=20.0)
        await message.answer(service.format_chat_reply(query, result), disable_web_page_preview=True)

    @router.message(F.text)
    async def handle_text_query(message: Message) -> None:
        query = (message.text or "").strip()
        if not query or query.startswith("/"):
            return

        if message.from_user:
            await service.cache.add_history(message.from_user.id, query)

        await message.bot.send_chat_action(chat_id=message.chat.id, action=ChatAction.TYPING)
        result = await service.lookup(query, force_ai=False, limit=5, ai_timeout=20.0)
        await message.answer(
            service.format_chat_reply(query, result),
            disable_web_page_preview=True,
        )

    @router.inline_query()
    async def handle_inline_query(inline_query: InlineQuery) -> None:
        query = inline_query.query.strip()
        if not query:
            sample = service.cache.get_by_category("ram", limit=3) + service.cache.get_by_category("cooler", limit=2)
            results = [
                InlineQueryResultArticle(
                    id=f"upg_{p.id}",
                    title=p.name,
                    description=f"{format_usd(p.price_usd)} • {format_uzs(p.price_uzs)}",
                    input_message_content=InputTextMessageContent(
                        message_text=f"{service.format_product_card(p)}\n\n{MADE_BY_SIGNATURE}",
                        parse_mode="HTML",
                        disable_web_page_preview=True,
                    ),
                )
                for p in sample
            ]
            await inline_query.answer(results, cache_time=30, is_personal=False)
            return

        lookup_res = await service.lookup(query, force_ai=False, limit=5, ai_timeout=8.5)
        articles: list[InlineQueryResultArticle] = []

        for p in lookup_res.products:
            stock_icon = "✅" if p.stock_count > 0 else "⚠️"
            articles.append(
                InlineQueryResultArticle(
                    id=f"upg_{p.id}",
                    title=f"{stock_icon} {p.name}",
                    description=f"{format_usd(p.price_usd)} | {format_uzs(p.price_uzs)}",
                    input_message_content=InputTextMessageContent(
                        message_text=f"{service.format_product_card(p)}\n\n{MADE_BY_SIGNATURE}",
                        parse_mode="HTML",
                        disable_web_page_preview=True,
                    ),
                )
            )

        if lookup_res.source == "ai" and lookup_res.ai_text:
            preview = lookup_res.ai_text.replace("*", "").replace("\n", " ")[:90]
            articles.append(
                InlineQueryResultArticle(
                    id=f"ai_{hashlib.md5(query.encode()).hexdigest()[:10]}",
                    title=query,
                    description=preview,
                    input_message_content=InputTextMessageContent(
                        message_text=f"{format_ai_html(lookup_res.ai_text)}\n\n{MADE_BY_SIGNATURE}",
                        parse_mode="HTML",
                        disable_web_page_preview=True,
                    ),
                )
            )

        if not articles:
            articles.append(
                InlineQueryResultArticle(
                    id="empty_hint",
                    title=f"'{query}' bo'yicha botda qidiring",
                    description="Batafsil narx uchun botning o'ziga yozing",
                    input_message_content=InputTextMessageContent(
                        message_text=f"🔎 <b>{html.escape(query)}</b> — ma'lumot topilmadi.\n\n{MADE_BY_SIGNATURE}",
                        parse_mode="HTML",
                    ),
                )
            )

        await inline_query.answer(articles, cache_time=60, is_personal=False)

    return router
