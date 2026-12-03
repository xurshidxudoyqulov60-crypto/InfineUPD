"""Gemini AI advisor for PC component prices and quick hardware recommendations."""

from __future__ import annotations

import asyncio
import logging

from google import genai

logger = logging.getLogger(__name__)

_SYSTEM_INSTRUCTION = (
    "Sen InfineUPD Telegram botining barcha kompyuter texnikasi va qismlari bo'yicha tezkor narx maslahatchisisiz. "
    "Foydalanuvchi kompyuterning istalgan qismi yoki qurilmasi — protsessor (CPU), videokarta (GPU), "
    "RAM (OZU), xotira (SSD/HDD), ona plata (motherboard), blok pitaniya (PSU), sovutish tizimi (kuler/SJO), "
    "korpus (case), termopasta, monitor, klaviatura, sichqoncha, quloqchin, mikrofon, UPS, router, noutbuk "
    "yoki tayyor kompyuter yig'malari haqida so'raganda O'zbek tilida juda qisqa, aniq va tushunarli javob ber.\n"
    "Qoidalar:\n"
    "1. Javob 4-7 qatordan oshmasin (tez o'qilishi uchun).\n"
    "2. Har bir qatorda va sarlavhada mos emojilardan kreativ foydalan (masalan: 🧠, 🎮, ⚡, 💾, 🧩, 🔌, ❄️, ⚙️, 💵, 🇺🇿, 🔥, 💡, ✨).\n"
    "3. Markdown **yulduzcha** ishlatma — oddiy matn va emojilar bilan chiroyli tartibda yoz.\n"
    "   Misol:\n"
    "   💾 1TB SSD eng ommabop variantlari:\n"
    "   1️⃣ Kingston NV2 M.2 NVMe\n"
    "   ⚙️ Xususiyati: 3500 MB/s gacha, PCIe 4.0\n"
    "   💵 Narxi: $60 (~726 000 so'm)\n"
    "4. Narxni ham AQSh dollarida ($), ham berilgan kurs bo'yicha so'mda ko'rsat.\n"
    "5. Agar foydalanuvchi umumiy so'rasa, eng ommabop 2 ta variant va o'rtacha bozor narxini yoz.\n"
    "6. Faqat kompyuter texnikasi va narxlar mavzusida javob ber.\n"
    "7. Javobingizda hech qachon 'AI', 'sun'iy intellekt', 'Gemini' yoki 'UPG' so'zlarini ishlatma."
)


class AIAdvisor:
    """Wrapper around Google GenAI Interactions API optimized for <3s responses."""

    def __init__(self, api_key: str, model: str = "gemini-3.5-flash-lite") -> None:
        self._model = model
        self._client = genai.Client(api_key=api_key) if api_key else None

    @property
    def enabled(self) -> bool:
        return self._client is not None

    def _call_sync(self, query: str, usd_rate: float) -> str:
        assert self._client is not None
        prompt = (
            f"Joriy dollar kursi: 1 USD = {int(round(usd_rate))} so'm.\n"
            f"Foydalanuvchi so'rovi: {query}\n"
            "O'zbekiston bozoridagi taxminiy narx (USD va so'm) hamda qisqacha ma'lumot ber."
        )
        interaction = self._client.interactions.create(
            model=self._model,
            system_instruction=_SYSTEM_INSTRUCTION,
            input=prompt,
            store=False,
            generation_config={
                "max_output_tokens": 260,
                "thinking_level": "minimal",
            },
        )
        text = (interaction.output_text or "").strip()
        return text or "Ma'lumot olib bo'lmadi."

    async def ask(self, query: str, usd_rate: float, timeout: float = 20.0) -> str | None:
        """Query Gemini within a strict timeout so replies stay responsive."""
        if not self._client:
            return None
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self._call_sync, query, usd_rate),
                timeout=timeout,
            )
        except TimeoutError:
            logger.warning("Gemini AI request timed out after %.1fs for query: %s", timeout, query)
            return None
        except Exception as exc:
            logger.warning("Gemini AI request failed: %s", exc)
            return None
