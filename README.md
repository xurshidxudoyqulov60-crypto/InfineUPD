# InfineUPD Telegram Bot

Kompyuter qismlari (**Protsessor, Videokarta, RAM, Xotira SSD/HDD, Ona plata**) narxlarini **UPG.uz** do‘konidan va **Google Gemini AI** yordamida **3 soniyadan tez** ko‘rsatib beruvchi Telegram bot.

## Imkoniyatlari
- **UPG.uz real kesh bazasi:** Sayt katalogi fonda yangilanib, SQLite + xotirada saqlanadi (qidiruv javobi ~0.01 soniya).
- **Gemini AI zaxira va tahlil:** UPG.uz da yo‘q qismlar (masalan, alohida `RTX 4060`, `Core i5-12400F`, `B760`) so‘ralganda Gemini (`gemini-3.5-flash-lite`) orqali USD va So‘mda bozor narxi chiqariladi.
- **Ikki valyuta:** USD (`$`) va So‘m (`UZS`) birga ko‘rsatiladi.
- **Inline qidiruv:** Istalgan Telegram chatda `@InfineUPD... RTX 4060` ko‘rinishida ishlaydi.

## Ishga tushirish

1. `.env.example` dan `.env` fayl yarating va kalitlarni kiriting:
   ```powershell
   Copy-Item .env.example .env
   ```
   - `BOT_TOKEN` — `@BotFather` dan olingan token
   - `GEMINI_API_KEY` — Google AI Studio dan olingan API kalit
2. Inline rejimni yoqish uchun `@BotFather` da `/setinline` buyrug‘ini yuborib, botingizni tanlang.
3. Botni ishga tushiring:
   ```powershell
   uv run python -m infineupd.main
   ```
