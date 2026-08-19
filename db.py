"""SQLite persistence for sent PVnews articles."""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable

import pytz

import config

logger = logging.getLogger(__name__)


def _connect(db_path: str = config.DATABASE_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _now_amsterdam() -> datetime:
    return datetime.now(pytz.timezone(config.TIMEZONE))


def _normalize_title(title: str) -> str:
    return " ".join(title.lower().strip().split())


def init_db(db_path: str = config.DATABASE_PATH) -> None:
    """Create the article history table and apply retention cleanup."""
    with _connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS articles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                source TEXT NOT NULL,
                category TEXT,
                summary TEXT,
                importance INTEGER,
                date_added TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_articles_title ON articles(title)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_articles_date_added ON articles(date_added)"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS api_spending (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                cost_usd REAL NOT NULL
            )
            """
        )
    cleanup_old_articles(db_path=db_path)


def cleanup_old_articles(db_path: str = config.DATABASE_PATH) -> int:
    """Delete article rows older than the configured retention window."""
    cutoff = (_now_amsterdam() - timedelta(days=config.DB_RETENTION_DAYS)).isoformat()
    with _connect(db_path) as conn:
        cursor = conn.execute("DELETE FROM articles WHERE date_added < ?", (cutoff,))
        deleted = cursor.rowcount
    if deleted:
        logger.info("Deleted %s articles older than %s days", deleted, config.DB_RETENTION_DAYS)
    return deleted


def is_article_seen(url: str, title: str, db_path: str = config.DATABASE_PATH) -> bool:
    """Return True if an article was already sent by URL or fuzzy title match."""
    normalized_title = _normalize_title(title)
    if not url and not normalized_title:
        return False

    with _connect(db_path) as conn:
        if url:
            row = conn.execute("SELECT 1 FROM articles WHERE url = ? LIMIT 1", (url,)).fetchone()
            if row:
                return True

        rows = conn.execute("SELECT title FROM articles").fetchall()

    for row in rows:
        existing = _normalize_title(row["title"])
        if existing and SequenceMatcher(None, normalized_title, existing).ratio() >= 0.88:
            return True
    return False


def _get_attr(article: Any, name: str, default: Any = None) -> Any:
    if isinstance(article, dict):
        return article.get(name, default)
    return getattr(article, name, default)


def _source_to_dict(source: Any) -> dict[str, str]:
    if isinstance(source, dict):
        return {"name": str(source.get("name", "")), "url": str(source.get("url", ""))}
    return {"name": str(getattr(source, "name", "")), "url": str(getattr(source, "url", ""))}


def save_articles(
    articles: Iterable[Any],
    db_path: str = config.DATABASE_PATH,
    date_added: datetime | None = None,
) -> int:
    """Store processed articles that were actually sent."""
    saved_at = (date_added or _now_amsterdam()).isoformat()
    rows: list[tuple[str, str, str, str, str, int, str]] = []

    for article in articles:
        title = str(_get_attr(article, "title", "")).strip()
        category = str(_get_attr(article, "category", "")).strip()
        summary = str(_get_attr(article, "summary", "")).strip()
        importance = int(_get_attr(article, "importance", 1) or 1)
        sources = [_source_to_dict(source) for source in (_get_attr(article, "sources", []) or [])]

        for source in sources:
            url = source.get("url", "").strip()
            source_name = source.get("name", "").strip()
            if not url or not title:
                continue
            rows.append((url, title, source_name, category, summary, importance, saved_at))

    if not rows:
        return 0

    with _connect(db_path) as conn:
        cursor = conn.executemany(
            """
            INSERT OR IGNORE INTO articles
                (url, title, source, category, summary, importance, date_added)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        saved = cursor.rowcount

    logger.info("Saved %s article source records to SQLite history", saved)
    return saved


def get_week_articles(db_path: str = config.DATABASE_PATH) -> list[dict[str, Any]]:
    """Retrieve articles saved since Monday in the Amsterdam timezone."""
    now = _now_amsterdam()
    start_of_week = (now - timedelta(days=now.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT url, title, source, category, summary, importance, date_added
            FROM articles
            WHERE date_added >= ?
            ORDER BY date_added ASC, importance DESC
            """,
            (start_of_week.isoformat(),),
        ).fetchall()
    return [dict(row) for row in rows]


def articles_saved_today(db_path: str = config.DATABASE_PATH) -> bool:
    """Return True when any article history row exists for today's Amsterdam date."""
    today = _now_amsterdam().date().isoformat()
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT 1 FROM articles WHERE substr(date_added, 1, 10) = ? LIMIT 1",
            (today,),
        ).fetchone()
    return row is not None


def database_exists(db_path: str = config.DATABASE_PATH) -> bool:
    return Path(db_path).exists()


def record_spending(cost_usd: float, db_path: str = config.DATABASE_PATH) -> None:
    """Record API spending for a pipeline run."""
    today = _now_amsterdam().date().isoformat()
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO api_spending (date, cost_usd) VALUES (?, ?)",
            (today, cost_usd),
        )


def get_total_spending(db_path: str = config.DATABASE_PATH) -> float:
    """Return total cumulative API spending in USD."""
    with _connect(db_path) as conn:
        row = conn.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM api_spending").fetchone()
    return float(row[0])

