"""PVnews pipeline entry point."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, timedelta
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

import config
import db
import emailer
import report
import scraper
import summarizer


def _now_amsterdam() -> datetime:
    import pytz

    return datetime.now(pytz.timezone(config.TIMEZONE))


def cleanup_old_logs() -> int:
    cutoff = datetime.now().timestamp() - (config.LOG_RETENTION_DAYS * 24 * 60 * 60)
    deleted = 0
    for log_path in Path(".").glob(f"{config.LOG_FILE}*"):
        if not log_path.is_file():
            continue
        if log_path.stat().st_mtime < cutoff:
            log_path.unlink(missing_ok=True)
            deleted += 1
    return deleted


def configure_logging() -> None:
    logger = logging.getLogger()
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    formatter = logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
    console = logging.StreamHandler()
    console.setFormatter(formatter)

    file_handler = TimedRotatingFileHandler(
        config.LOG_FILE,
        when="midnight",
        interval=1,
        backupCount=config.LOG_RETENTION_DAYS,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    logger.addHandler(console)
    logger.addHandler(file_handler)
    cleanup_old_logs()


def _filtered_content_articles(raw_articles: list[scraper.RawArticle]) -> list[scraper.RawArticle]:
    extracted_articles: list[scraper.RawArticle] = []
    for article in raw_articles:
        with_content = scraper.extract_article(article)
        content_length = len((with_content.content or "").strip())
        if content_length < config.MIN_CONTENT_CHARS:
            logging.getLogger(__name__).info(
                "Discarding article below %s character threshold: %s",
                config.MIN_CONTENT_CHARS,
                article.title,
            )
            continue
        extracted_articles.append(with_content)
    return extracted_articles


def _history_rows_for_current_articles(
    articles: list[summarizer.ProcessedArticle],
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    now = _now_amsterdam().isoformat()
    for article in articles:
        for source in article.sources:
            rows.append(
                {
                    "url": source.url,
                    "title": article.title,
                    "source": source.name,
                    "category": article.category,
                    "summary": article.summary,
                    "importance": article.importance,
                    "date_added": now,
                }
            )
    return rows


def _subject_for(articles: list[summarizer.ProcessedArticle]) -> str:
    now = _now_amsterdam()
    date_part = now.strftime("%b %d, %Y").replace(" 0", " ")
    top_title = articles[0].title if articles else "No new PV stories"
    if len(top_title) > 50:
        top_title = top_title[:47].rstrip() + "..."
    return f"PVnews Daily | {date_part} | Top: {top_title}"


def _write_outputs(html: str, output: str | None) -> str:
    if output:
        return report.save_report_to_path(html, output)
    return report.save_report_locally(html, _now_amsterdam())


def run_pipeline(dry_run: bool = False, output: str | None = None, force: bool = False) -> int:
    logger = logging.getLogger(__name__)
    logger.info("Starting PVnews pipeline%s", " in dry-run mode" if dry_run else "")

    db.init_db()
    if not dry_run and not force and db.articles_saved_today():
        logger.warning("Articles were already saved today; exiting. Use --force to override.")
        return 0

    raw_articles = scraper.fetch_all_feeds(config.RSS_FEEDS)
    logger.info("Fetched %s raw articles from RSS feeds", len(raw_articles))

    new_articles = scraper.deduplicate_by_url(raw_articles, db)
    logger.info("%s articles remain after database deduplication", len(new_articles))

    content_articles = _filtered_content_articles(new_articles)
    logger.info("%s articles remain after content extraction filtering", len(content_articles))

    if not content_articles:
        html = report.generate_report([], weekly_recap=None)
        output_path = _write_outputs(html, output)
        logger.warning("No publishable articles found; saved empty report to %s", output_path)
        return 0

    try:
        processed = summarizer.summarize_and_categorize(content_articles)
    except summarizer.CostLimitExceeded:
        logger.warning("PVnews run aborted by daily AI cost ceiling")
        return 2
    except Exception as exc:
        logger.error("AI summarization failed; using raw fallback digest: %s", exc)
        processed = summarizer.fallback_process_articles(content_articles)

    selected_articles = summarizer.select_top_articles(processed)
    logger.info("%s processed articles selected for final report", len(selected_articles))

    weekly_recap = None
    if _now_amsterdam().weekday() == 4:
        week_articles = db.get_week_articles()
        week_articles.extend(_history_rows_for_current_articles(selected_articles))
        try:
            weekly_recap = summarizer.generate_weekly_recap(week_articles)
        except summarizer.CostLimitExceeded:
            logger.warning("PVnews run aborted by daily AI cost ceiling during weekly recap")
            return 2

    # Track API credit
    session_cost = summarizer.get_session_spend()
    db.record_spending(session_cost)
    total_spent = db.get_total_spending()
    initial_credit = float(os.getenv("INITIAL_API_CREDIT_USD", "5.00"))
    remaining_credit = max(0.0, initial_credit - total_spent)
    credit_warning = None
    if remaining_credit < config.LOW_CREDIT_THRESHOLD_USD:
        credit_warning = (
            f"Your Anthropic API credit is running low: ~${remaining_credit:.2f} remaining. "
            f"Please top up at console.anthropic.com to keep PVnews running."
        )
        logger.warning("Low API credit: ~$%.2f remaining", remaining_credit)

    html = report.generate_report(
        selected_articles, weekly_recap=weekly_recap, credit_warning=credit_warning
    )
    output_path = _write_outputs(html, output)

    if dry_run:
        logger.info("Dry run complete; report saved to %s", output_path)
        return 0

    try:
        emailer.send_email(html, _subject_for(selected_articles))
    except Exception:
        fallback_path = report.save_report_locally(html, _now_amsterdam())
        logger.error("Email failed; report preserved locally at %s", fallback_path)
        return 1

    db.save_articles(selected_articles)
    report.save_report_locally(html, _now_amsterdam())
    logger.info(
        "PVnews pipeline complete: sent %s articles; backup report saved to %s",
        len(selected_articles),
        output_path,
    )
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate and send the PVnews daily digest.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate and save the report locally without sending email or saving history.",
    )
    parser.add_argument("--output", help="Save the generated report to a specific HTML file.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Run even if articles have already been saved today.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = parse_args(argv)
    return run_pipeline(dry_run=args.dry_run, output=args.output, force=args.force)


if __name__ == "__main__":
    sys.exit(main())
