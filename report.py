"""HTML email report generation for PVnews."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable

import pytz
from jinja2 import Environment, FileSystemLoader, select_autoescape
from premailer import transform

import config

logger = logging.getLogger(__name__)


def _now_amsterdam() -> datetime:
    return datetime.now(pytz.timezone(config.TIMEZONE))


def _format_long_date(value: datetime) -> str:
    return value.strftime("%A, %B %d, %Y").replace(" 0", " ")


def calculate_read_time(articles: Iterable[object]) -> str:
    """Estimate reading time from summary word count at 200 wpm."""
    words = 0
    for article in articles:
        summary = getattr(article, "summary", "")
        words += len(str(summary).split())
    minutes = max(1, round(words / 200))
    return f"~{minutes} min read"


def _source_names(articles: Iterable[object]) -> str:
    names: list[str] = []
    seen: set[str] = set()
    for article in articles:
        for source in getattr(article, "sources", []) or []:
            name = getattr(source, "name", "")
            if name and name not in seen:
                seen.add(name)
                names.append(name)
    return ", ".join(names)


def _category_metadata() -> dict[str, dict[str, str]]:
    return {
        category["name"]: {"name": category["name"], "color": category["color"]}
        for category in config.CATEGORIES
    }


def _group_by_category(articles: Iterable[object]) -> list[dict[str, object]]:
    grouped: list[dict[str, object]] = []
    metadata = _category_metadata()
    article_list = list(articles)
    for category in config.CATEGORIES:
        items = [
            article
            for article in article_list
            if getattr(article, "category", "") == category["name"]
            and not getattr(article, "is_top_story", False)
        ]
        if items:
            grouped.append(
                {
                    "name": category["name"],
                    "color": metadata[category["name"]]["color"],
                    "articles": items[: config.MAX_ARTICLES_PER_CATEGORY],
                }
            )
    return grouped


def generate_report(
    articles: list[object],
    weekly_recap: str | None = None,
    credit_warning: str | None = None,
) -> str:
    """Render and inline the PVnews HTML email."""
    env = Environment(
        loader=FileSystemLoader("templates"),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    template = env.get_template("digest.html")
    now = _now_amsterdam()
    top_stories = [article for article in articles if getattr(article, "is_top_story", False)]
    html = template.render(
        date=_format_long_date(now),
        read_time=calculate_read_time(articles),
        top_stories=top_stories,
        categories_with_articles=_group_by_category(articles),
        weekly_recap=weekly_recap,
        credit_warning=credit_warning,
        source_names=_source_names(articles),
        total_articles=len(articles),
    )
    return transform(html)


def cleanup_old_reports(reports_dir: str = config.REPORTS_DIR) -> int:
    """Keep only the most recent configured number of local HTML report files."""
    path = Path(reports_dir)
    if not path.exists():
        return 0

    reports = sorted(
        [report for report in path.glob("*.html") if report.is_file()],
        key=lambda report: report.stat().st_mtime,
        reverse=True,
    )
    deleted = 0
    for report in reports[config.REPORT_RETENTION_COUNT :]:
        report.unlink(missing_ok=True)
        deleted += 1
    if deleted:
        logger.info("Deleted %s old local report files", deleted)
    return deleted


def save_report_locally(html: str, report_date: date | datetime | None = None) -> str:
    """Save an HTML report to reports/YYYY-MM-DD.html and return its path."""
    reports_dir = Path(config.REPORTS_DIR)
    reports_dir.mkdir(parents=True, exist_ok=True)

    if report_date is None:
        report_date = _now_amsterdam().date()
    if isinstance(report_date, datetime):
        report_date = report_date.date()

    output_path = reports_dir / f"{report_date.isoformat()}.html"
    output_path.write_text(html, encoding="utf-8")
    cleanup_old_reports(str(reports_dir))
    logger.info("Saved HTML report to %s", output_path)
    return str(output_path)


def save_report_to_path(html: str, output_path: str) -> str:
    """Save an HTML report to an explicit path from the CLI."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    logger.info("Saved HTML report to %s", path)
    return str(path)

