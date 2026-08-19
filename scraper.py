"""RSS fetching and article content extraction for PVnews."""

from __future__ import annotations

import logging
import re
import urllib.request
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from time import mktime
from typing import Any, Iterable

import feedparser
import trafilatura

import config
import db as history_db

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RawArticle:
    title: str
    url: str
    source_name: str
    published_date: datetime
    raw_summary: str
    content: str = ""


def _clean_text(text: str | None) -> str:
    if not text:
        return ""
    without_tags = re.sub(r"<[^>]+>", " ", text)
    return " ".join(unescape(without_tags).split())


def _entry_datetime(entry: Any) -> datetime | None:
    parsed = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
    if parsed:
        return datetime.fromtimestamp(mktime(parsed), tz=timezone.utc)

    for attr in ("published", "updated", "created"):
        value = getattr(entry, attr, None)
        if not value:
            continue
        try:
            parsed_date = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            continue
        if parsed_date.tzinfo is None:
            parsed_date = parsed_date.replace(tzinfo=timezone.utc)
        return parsed_date.astimezone(timezone.utc)
    return None


def _download_feed(url: str) -> bytes:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "PVnews/1.0 (+https://example.com/pvnews; RSS digest)",
            "Accept": "application/rss+xml, application/xml, text/xml, */*",
        },
    )
    with urllib.request.urlopen(request, timeout=config.RSS_FEED_TIMEOUT_SECONDS) as response:
        return response.read()


def fetch_all_feeds(feeds: Iterable[dict[str, str]]) -> list[RawArticle]:
    """Fetch RSS entries from all configured feeds and keep the last 24 hours."""
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=24)
    articles: list[RawArticle] = []

    for feed in feeds:
        source_name = feed["name"]
        try:
            payload = _download_feed(feed["url"])
            parsed_feed = feedparser.parse(payload)
        except Exception as exc:  # RSS failures must not stop the pipeline.
            logger.warning("Skipping RSS feed %s after fetch failure: %s", source_name, exc)
            continue

        if getattr(parsed_feed, "bozo", False):
            logger.warning("RSS feed %s parsed with warnings; continuing", source_name)

        for entry in parsed_feed.entries:
            published_date = _entry_datetime(entry)
            if published_date is None or published_date < cutoff:
                continue

            title = _clean_text(getattr(entry, "title", ""))
            url = str(getattr(entry, "link", "")).strip()
            raw_summary = _clean_text(
                getattr(entry, "summary", None)
                or getattr(entry, "description", None)
                or getattr(entry, "subtitle", None)
            )
            if not title or not url:
                continue

            articles.append(
                RawArticle(
                    title=title,
                    url=url,
                    source_name=source_name,
                    published_date=published_date,
                    raw_summary=raw_summary,
                )
            )

    articles.sort(key=lambda article: article.published_date, reverse=True)
    if len(articles) > config.MAX_RAW_ARTICLES_PER_RUN:
        logger.info(
            "Limiting raw articles from %s to %s most recent entries",
            len(articles),
            config.MAX_RAW_ARTICLES_PER_RUN,
        )
    return articles[: config.MAX_RAW_ARTICLES_PER_RUN]


def extract_content(article: RawArticle) -> str:
    """Extract full article text, falling back to the RSS summary."""
    extracted = ""
    try:
        downloaded = trafilatura.fetch_url(article.url)
        if downloaded:
            extracted = trafilatura.extract(downloaded) or ""
    except Exception as exc:
        logger.warning("Content extraction failed for %s: %s", article.url, exc)

    content = _clean_text(extracted) or article.raw_summary
    if len(content) > config.ARTICLE_CONTENT_CHAR_LIMIT:
        return content[: config.ARTICLE_CONTENT_CHAR_LIMIT - 3].rstrip() + "..."
    return content


def extract_article(article: RawArticle) -> RawArticle:
    """Return an article copy with extracted content attached."""
    return replace(article, content=extract_content(article))


def deduplicate_by_url(
    articles: Iterable[RawArticle],
    db_module: Any = history_db,
) -> list[RawArticle]:
    """Remove articles already present in SQLite history by URL or fuzzy title."""
    unique_articles: list[RawArticle] = []
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()

    for article in articles:
        normalized_title = " ".join(article.title.lower().split())
        if article.url in seen_urls or normalized_title in seen_titles:
            continue
        if db_module.is_article_seen(article.url, article.title):
            logger.info("Skipping previously sent article: %s", article.title)
            continue
        unique_articles.append(article)
        seen_urls.add(article.url)
        seen_titles.add(normalized_title)

    return unique_articles

