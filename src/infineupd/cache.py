"""SQLite persistence and fast in-memory search index for UPG catalog and AI responses."""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path

import aiosqlite

from infineupd.models import Product

logger = logging.getLogger(__name__)

AI_CACHE_VERSION = "v2_emoji_html"

_UZ_SUFFIX_RE = re.compile(r"(lik|lar|ning|ni|ga|da|dan|cha)$", re.I)
_STOPWORDS = {
    "narx", "narxi", "narxlari", "qancha", "necha", "pul", "bormi", "bor",
    "kerak", "menga", "ayt", "aytib", "ber", "bering", "qaysi", "yaxshi",
    "yoki", "va", "ham", "uchun", "kompyuter", "pc", "pk",
}

_SYNONYM_CATEGORY: dict[str, str] = {
    "cpu": "cpu",
    "protsessor": "cpu",
    "procesor": "cpu",
    "processor": "cpu",
    "ryzen": "cpu",
    "intel": "cpu",
    "core": "cpu",
    "i3": "cpu",
    "i5": "cpu",
    "i7": "cpu",
    "i9": "cpu",
    "gpu": "gpu",
    "videokarta": "gpu",
    "video": "gpu",
    "rtx": "gpu",
    "gtx": "gpu",
    "radeon": "gpu",
    "rx": "gpu",
    "ram": "ram",
    "ozu": "ram",
    "operativ": "ram",
    "operativka": "ram",
    "ddr4": "ram",
    "ddr5": "ram",
    "ddr3": "ram",
    "xotira": "storage",
    "ssd": "storage",
    "hdd": "storage",
    "nvme": "storage",
    "disk": "storage",
    "nakopitel": "storage",
    "plata": "motherboard",
    "motherboard": "motherboard",
    "materinka": "motherboard",
    "ona": "motherboard",
    "kuler": "cooler",
    "cooler": "cooler",
    "sovutish": "cooler",
    "sjo": "cooler",
    "aio": "cooler",
    "ventilyator": "cooler",
    "termopasta": "cooler",
    "blok": "psu",
    "psu": "psu",
    "pitaniya": "psu",
    "bp": "psu",
    "quvvat": "psu",
    "korpus": "case",
    "case": "case",
    "keys": "case",
    "monitor": "monitor",
    "ekran": "monitor",
    "displey": "monitor",
    "klaviatura": "peripheral",
    "keyboard": "peripheral",
    "sichqoncha": "peripheral",
    "mishka": "peripheral",
    "mouse": "peripheral",
    "naushnik": "peripheral",
    "quloqchin": "peripheral",
    "headset": "peripheral",
    "mikrofon": "peripheral",
    "kolonka": "peripheral",
    "ups": "ups",
    "ibp": "ups",
    "router": "ups",
    "noutbuk": "laptop",
    "laptop": "laptop",
    "pk": "pc",
    "sborka": "pc",
}


def normalize_query(query: str) -> tuple[list[str], str | None]:
    """Extract normalized search tokens and an optional hardware category hint."""
    cleaned = query.lower().strip()
    # Merge "8 gb", "8 gblik", "16 gb" -> "8gb", "16gb" without emitting noisy bare digits.
    cleaned = re.sub(r"(\d+)\s*(gb|tb|mhz)\w*", r"\1\2", cleaned)
    raw_tokens = re.findall(r"[a-z0-9\.\-]+", cleaned)

    tokens: list[str] = []
    category_hint: str | None = None
    for tok in raw_tokens:
        base = _UZ_SUFFIX_RE.sub("", tok) if len(tok) > 4 else tok
        if base in _STOPWORDS or tok in _STOPWORDS:
            continue
        if base in _SYNONYM_CATEGORY and category_hint is None:
            category_hint = _SYNONYM_CATEGORY[base]
        elif tok in _SYNONYM_CATEGORY and category_hint is None:
            category_hint = _SYNONYM_CATEGORY[tok]
        tokens.append(base)

    # Deduplicate preserving order
    seen: set[str] = set()
    unique_tokens = [t for t in tokens if not (t in seen or seen.add(t))]
    return unique_tokens, category_hint


class CatalogCache:
    """Thread-safe SQLite + in-memory cache for sub-20ms product & AI lookups."""

    def __init__(self, db_path: Path, default_usd_rate: float = 12100.0) -> None:
        self._db_path = db_path
        self._products: list[Product] = []
        self._usd_rate: float = default_usd_rate
        self._last_sync_ts: float = 0.0

    @property
    def usd_rate(self) -> float:
        return self._usd_rate

    @property
    def product_count(self) -> int:
        return len(self._products)

    @property
    def last_sync_ts(self) -> float:
        return self._last_sync_ts

    async def init(self) -> None:
        """Create SQLite tables if needed and warm in-memory cache from disk."""
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self._db_path) as db:
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS products (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    slug TEXT NOT NULL,
                    category TEXT NOT NULL,
                    category_id INTEGER,
                    price_uzs INTEGER NOT NULL,
                    price_usd REAL NOT NULL,
                    old_price_uzs INTEGER NOT NULL,
                    stock_count INTEGER NOT NULL,
                    brand TEXT NOT NULL,
                    specs_text TEXT NOT NULL,
                    url TEXT NOT NULL,
                    search_blob TEXT NOT NULL
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_cache (
                    query_key TEXT PRIMARY KEY,
                    response TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS search_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    query TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            await db.execute(
                "CREATE INDEX IF NOT EXISTS idx_history_user_time ON search_history (user_id, created_at DESC)"
            )
            async with db.execute(
                "SELECT value FROM metadata WHERE key = 'ai_cache_version'"
            ) as cursor:
                ver_row = await cursor.fetchone()
            if not ver_row or ver_row[0] != AI_CACHE_VERSION:
                await db.execute("DELETE FROM ai_cache")
                await db.execute(
                    "INSERT OR REPLACE INTO metadata (key, value) VALUES ('ai_cache_version', ?)",
                    (AI_CACHE_VERSION,),
                )
            await db.commit()
        await self._load_from_db()

    async def _load_from_db(self) -> None:
        """Load cached products and metadata into memory."""
        async with aiosqlite.connect(self._db_path) as db:
            async with db.execute(
                "SELECT id, name, slug, category, category_id, price_uzs, price_usd, "
                "old_price_uzs, stock_count, brand, specs_text, url, search_blob FROM products"
            ) as cursor:
                rows = await cursor.fetchall()

            self._products = [
                Product(
                    id=r[0],
                    name=r[1],
                    slug=r[2],
                    category=r[3],
                    category_id=r[4],
                    price_uzs=r[5],
                    price_usd=r[6],
                    old_price_uzs=r[7],
                    stock_count=r[8],
                    brand=r[9],
                    specs_text=r[10],
                    url=r[11],
                    search_blob=r[12],
                )
                for r in rows
            ]

            async with db.execute("SELECT key, value FROM metadata") as cursor:
                for key, value in await cursor.fetchall():
                    if key == "usd_rate":
                        self._usd_rate = float(value)
                    elif key == "last_sync_ts":
                        self._last_sync_ts = float(value)

    async def replace_catalog(self, products: list[Product], usd_rate: float) -> None:
        """Atomically replace cached UPG catalog and update memory index."""
        now = time.time()
        async with aiosqlite.connect(self._db_path) as db:
            await db.execute("DELETE FROM products")
            await db.executemany(
                """
                INSERT INTO products (
                    id, name, slug, category, category_id, price_uzs, price_usd,
                    old_price_uzs, stock_count, brand, specs_text, url, search_blob
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        p.id,
                        p.name,
                        p.slug,
                        p.category,
                        p.category_id,
                        p.price_uzs,
                        p.price_usd,
                        p.old_price_uzs,
                        p.stock_count,
                        p.brand,
                        p.specs_text,
                        p.url,
                        p.search_blob,
                    )
                    for p in products
                ],
            )
            await db.execute(
                "INSERT OR REPLACE INTO metadata (key, value) VALUES ('usd_rate', ?)",
                (str(usd_rate),),
            )
            await db.execute(
                "INSERT OR REPLACE INTO metadata (key, value) VALUES ('last_sync_ts', ?)",
                (str(now),),
            )
            await db.commit()

        self._products = list(products)
        self._usd_rate = usd_rate
        self._last_sync_ts = now

    def get_by_category(self, category: str, limit: int = 10) -> list[Product]:
        """Return cached UPG products for a given hardware category."""
        items = [p for p in self._products if p.category == category]
        items.sort(key=lambda p: (p.stock_count > 0, -p.price_uzs), reverse=True)
        return items[:limit]

    def search(self, query: str, limit: int = 6) -> list[Product]:
        """Fast in-memory fuzzy/token search over UPG products (< 10ms)."""
        tokens, category_hint = normalize_query(query)
        if not tokens and not category_hint:
            return []

        raw_lower = query.lower().strip()
        scored: list[tuple[float, Product]] = []

        # Tokens excluding generic category words for stricter model/spec matching
        specific_tokens = [t for t in tokens if t not in _SYNONYM_CATEGORY]

        for product in self._products:
            blob = product.search_blob
            name_lower = product.name.lower()
            score = 0.0

            if raw_lower in name_lower:
                score += 10.0

            matched_specific = 0
            for tok in specific_tokens:
                if tok in name_lower:
                    score += 4.0
                    matched_specific += 1
                elif tok in blob:
                    score += 2.0
                    matched_specific += 1

            # Require at least one specific token match when user gave specific tokens
            # (e.g. "RTX 4060" must not match random cases/coolers unless "4060" matches).
            if specific_tokens and matched_specific == 0:
                continue

            if category_hint:
                if product.category == category_hint:
                    score += 5.0
                elif product.category == "pc":
                    # Prebuilt PCs are less relevant when user asked for a single part
                    score -= 1.0
                elif not specific_tokens:
                    continue

            if score <= 0:
                continue

            if product.stock_count > 0:
                score += 1.5

            scored.append((score, product))

        scored.sort(key=lambda item: (item[0], item[1].stock_count > 0, -item[1].price_uzs), reverse=True)
        if category_hint:
            exact_cat = [item[1] for item in scored if item[1].category == category_hint]
            if exact_cat:
                return exact_cat[:limit]
            # Avoid returning unrelated peripherals/PCs when user explicitly asked for a specific part
            if category_hint in {"cpu", "gpu", "ram", "storage", "motherboard", "psu", "cooler", "case", "monitor", "laptop"}:
                return []
        return [item[1] for item in scored[:limit]]

    async def get_ai_cached(self, query: str, ttl_seconds: int = 21600) -> str | None:
        """Retrieve a cached AI answer if it has not expired."""
        key = " ".join(query.lower().split())
        async with aiosqlite.connect(self._db_path) as db:
            async with db.execute(
                "SELECT response, created_at FROM ai_cache WHERE query_key = ?",
                (key,),
            ) as cursor:
                row = await cursor.fetchone()
        if not row:
            return None
        if time.time() - float(row[1]) > ttl_seconds:
            return None
        return str(row[0])

    async def set_ai_cached(self, query: str, response: str) -> None:
        """Store an AI answer in SQLite cache."""
        key = " ".join(query.lower().split())
        async with aiosqlite.connect(self._db_path) as db:
            await db.execute(
                "INSERT OR REPLACE INTO ai_cache (query_key, response, created_at) VALUES (?, ?, ?)",
                (key, response, time.time()),
            )
            await db.commit()

    async def add_history(self, user_id: int, query: str) -> None:
        """Record a user search query in history."""
        cleaned = " ".join(query.split())
        if not cleaned:
            return
        async with aiosqlite.connect(self._db_path) as db:
            await db.execute(
                "INSERT INTO search_history (user_id, query, created_at) VALUES (?, ?, ?)",
                (user_id, cleaned, time.time()),
            )
            await db.commit()

    async def get_history(self, user_id: int, limit: int = 10) -> list[tuple[str, float]]:
        """Return the user's most recent search queries (newest first)."""
        async with aiosqlite.connect(self._db_path) as db:
            async with db.execute(
                "SELECT query, created_at FROM search_history WHERE user_id = ? "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                (user_id, limit),
            ) as cursor:
                rows = await cursor.fetchall()
        return [(str(r[0]), float(r[1])) for r in rows]

    async def clear_history(self, user_id: int) -> None:
        """Delete all saved search history for a user."""
        async with aiosqlite.connect(self._db_path) as db:
            await db.execute("DELETE FROM search_history WHERE user_id = ?", (user_id,))
            await db.commit()
