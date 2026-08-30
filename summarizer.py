"""Claude-powered summarization, categorization, ranking, and deduplication."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable

import anthropic
from json_repair import repair_json

import config
from scraper import RawArticle

logger = logging.getLogger(__name__)

_estimated_spend_usd = 0.0


class AIProcessingError(RuntimeError):
    """Raised when Claude processing fails and the caller should use fallback mode."""


class CostLimitExceeded(RuntimeError):
    """Raised when the configured daily API cost ceiling would be exceeded."""


@dataclass(frozen=True)
class ArticleSource:
    name: str
    url: str


@dataclass
class ProcessedArticle:
    title: str
    summary: str
    category: str
    importance: int
    sources: list[ArticleSource]
    is_top_story: bool = False


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _estimate_cost(input_tokens: int, output_tokens: int) -> float:
    input_cost = input_tokens / 1_000_000 * config.COST_PER_MILLION_INPUT_TOKENS_USD
    output_cost = output_tokens / 1_000_000 * config.COST_PER_MILLION_OUTPUT_TOKENS_USD
    return input_cost + output_cost


def _ensure_budget(input_tokens: int, output_tokens: int) -> None:
    global _estimated_spend_usd
    estimated_call_cost = _estimate_cost(input_tokens, output_tokens)
    projected = _estimated_spend_usd + estimated_call_cost
    if projected > config.MAX_DAILY_COST_USD:
        logger.warning(
            "Aborting AI call: estimated daily API cost $%.4f exceeds $%.2f ceiling",
            projected,
            config.MAX_DAILY_COST_USD,
        )
        raise CostLimitExceeded(
            f"Estimated API cost ${projected:.4f} exceeds ${config.MAX_DAILY_COST_USD:.2f}"
        )
    _estimated_spend_usd = projected


def _category_names() -> list[str]:
    return [category["name"] for category in config.CATEGORIES]


def _fallback_category(text: str) -> str:
    lowered = text.lower()
    scores: Counter[str] = Counter()
    for category in config.CATEGORIES:
        for keyword in category["keywords"]:
            if keyword.lower() in lowered:
                scores[category["name"]] += 1
    if scores:
        return scores.most_common(1)[0][0]
    return "Markets & Policy"


def _looks_pv_related(text: str) -> bool:
    lowered = text.lower()
    pv_terms = [
        "solar",
        "photovoltaic",
        "photovoltaics",
        " pv ",
        "module",
        "modules",
        "panel",
        "panels",
        "inverter",
        "rooftop",
        "utility-scale",
        "perovskite",
        "tandem",
        "bess",
        "grid",
        "battery",
    ]
    return any(term in f" {lowered} " for term in pv_terms)


def _looks_promotional(text: str) -> bool:
    lowered = text.lower()
    sponsored_terms = [
        "sponsored",
        "advertorial",
        "paid content",
        "partner content",
        "promoted by",
    ]
    return any(term in lowered for term in sponsored_terms)


def _fallback_importance(article: RawArticle) -> int:
    text = f"{article.title} {article.raw_summary} {article.content}".lower()
    high_terms = ["record", "gigawatt", "gw", "tariff", "policy", "breakthrough", "factory"]
    medium_terms = ["project", "launch", "financing", "ppa", "auction", "storage"]
    score = 1
    if any(term in text for term in medium_terms):
        score = 3
    if any(term in text for term in high_terms):
        score = 4
    return score


def _shorten(text: str, max_chars: int = 430) -> str:
    text = " ".join((text or "").split())
    if len(text) <= max_chars:
        return text
    truncated = text[: max_chars - 3].rsplit(" ", 1)[0]
    return truncated.rstrip(".,;:") + "..."


def _article_payload(article: RawArticle, index: int) -> dict[str, Any]:
    content = article.content or article.raw_summary
    if len(content) > config.ARTICLE_CONTENT_CHAR_LIMIT:
        content = content[: config.ARTICLE_CONTENT_CHAR_LIMIT - 3].rstrip() + "..."
    return {
        "id": index,
        "title": article.title,
        "source": article.source_name,
        "url": article.url,
        "published_date": article.published_date.isoformat(),
        "content": content,
    }


def _build_summary_prompt(articles: list[RawArticle]) -> str:
    payload = [_article_payload(article, index) for index, article in enumerate(articles, start=1)]
    categories = "\n".join(f"- {name}" for name in _category_names())
    return f"""
You are preparing PVnews, a concise daily briefing for photovoltaic industry professionals.

Hard content rules:
- Keep only articles directly related to solar PV / photovoltaics, including PV-linked storage or grid integration.
- Discard broader energy, EV, wind, general climate, corporate PR, sponsored, advertorial, or promotional articles unless the PV industry impact is direct and clear.
- Merge duplicate stories covered by multiple sources into one entry and list every source URL.
- Assign exactly one category from this list:
{categories}
- Use "Modelling, Software & Tools" for articles about simulation software, PV design tools, monitoring platforms, digital twins, AI/ML applications in PV, yield forecasting, or any software/tool used in the solar industry.
- Rate importance from 1 to 5, where 5 means industry-changing and 1 means minor.
- Use 3-4 complete sentences for highly important likely must-read stories and 2-3 complete sentences for the rest.
- Every summary must end with a proper full sentence. Never truncate with "..." or trail off mid-sentence.

Return only valid JSON in this exact shape:
{{
  "articles": [
    {{
      "title": "Clear editorial headline",
      "summary": "A complete 2-4 sentence summary with industry context. Each sentence ends properly.",
      "category": "One category from the provided list",
      "importance": 1,
      "sources": [
        {{"name": "Source name", "url": "https://..."}}
      ]
    }}
  ]
}}

Articles:
{json.dumps(payload, ensure_ascii=False)}
""".strip()


def _estimate_output_tokens(num_articles: int) -> int:
    """Estimate output tokens needed: ~280 tokens per article summary in JSON.

    Each article generates: title (~15), summary 2-4 sentences (~120),
    category/importance (~10), sources (~40), JSON structure (~30),
    plus ~100 for the outer JSON wrapper.
    """
    return num_articles * 280 + 100


def _trim_articles_to_token_budget(articles: list[RawArticle]) -> list[RawArticle]:
    kept = list(articles)
    while kept:
        prompt = _build_summary_prompt(kept)
        input_tokens = _estimate_tokens(prompt)
        estimated_output = _estimate_output_tokens(len(kept))
        if input_tokens <= config.MAX_INPUT_TOKENS and estimated_output <= config.MAX_OUTPUT_TOKENS:
            if len(kept) < len(articles):
                logger.warning(
                    "Dropped %s articles to fit token budget (input: ~%s, output: ~%s)",
                    len(articles) - len(kept),
                    input_tokens,
                    estimated_output,
                )
            return kept
        kept.pop()
    return []


def _extract_json(text: str) -> Any:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)

    # 1. Try strict parse first
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 2. Try extracting the JSON substring and parsing strictly
    start_candidates = [pos for pos in (text.find("{"), text.find("[")) if pos != -1]
    if start_candidates:
        start = min(start_candidates)
        end = max(text.rfind("}"), text.rfind("]"))
        if end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                pass

    # 3. Use json_repair to fix common LLM JSON errors (missing commas, etc.)
    logger.warning("Strict JSON parse failed; attempting repair on Claude response")
    try:
        repaired = repair_json(text, return_objects=True)
        if isinstance(repaired, (dict, list)):
            logger.info("json_repair successfully fixed malformed Claude response")
            return repaired
    except Exception as repair_exc:
        logger.error("json_repair also failed: %s", repair_exc)

    # 4. Log a snippet of the raw response for debugging, then raise
    snippet = text[:500] + ("..." if len(text) > 500 else "")
    logger.error("Unparseable Claude response (first 500 chars): %s", snippet)
    raise json.JSONDecodeError("Could not parse Claude response as JSON", text, 0)


def _message_to_text(message: Any) -> str:
    parts: list[str] = []
    for block in getattr(message, "content", []):
        text = getattr(block, "text", None)
        if text:
            parts.append(text)
    return "\n".join(parts).strip()


def _client() -> anthropic.Anthropic:
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise AIProcessingError("ANTHROPIC_API_KEY is not configured")
    return anthropic.Anthropic(
        api_key=api_key,
        timeout=config.AI_API_TIMEOUT_SECONDS,
        max_retries=0,
    )


_actual_spend_usd = 0.0


def get_session_spend() -> float:
    """Return actual API spend for this pipeline run."""
    return _actual_spend_usd


def _call_claude(prompt: str, max_tokens: int = config.MAX_OUTPUT_TOKENS) -> str:
    input_tokens = _estimate_tokens(prompt)
    if input_tokens > config.MAX_INPUT_TOKENS:
        raise AIProcessingError(
            f"Prompt has {input_tokens} estimated tokens, above {config.MAX_INPUT_TOKENS}"
        )
    _ensure_budget(input_tokens=input_tokens, output_tokens=max_tokens)

    client = _client()
    attempts = config.AI_MAX_RETRIES + 1
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            message = client.messages.create(
                model=os.getenv("ANTHROPIC_MODEL", config.ANTHROPIC_MODEL),
                max_tokens=max_tokens,
                system=(
                    "You are an expert photovoltaic industry editor. "
                    "Return concise, factual, non-promotional JSON only."
                ),
                messages=[{"role": "user", "content": prompt}],
            )
            # Track actual spend from response usage
            global _actual_spend_usd
            usage = getattr(message, "usage", None)
            if usage:
                actual_in = getattr(usage, "input_tokens", 0)
                actual_out = getattr(usage, "output_tokens", 0)
                _actual_spend_usd += _estimate_cost(actual_in, actual_out)
            text = _message_to_text(message)
            if not text:
                raise AIProcessingError("Claude returned an empty response")
            return text
        except CostLimitExceeded:
            raise
        except Exception as exc:
            last_error = exc
            if attempt < attempts - 1:
                logger.warning(
                    "Claude API call failed on attempt %s/%s; retrying in %ss",
                    attempt + 1,
                    attempts,
                    config.AI_RETRY_BACKOFF_SECONDS,
                )
                time.sleep(config.AI_RETRY_BACKOFF_SECONDS)
            else:
                logger.error("Claude API call failed after retry: %s", exc)
    raise AIProcessingError(str(last_error) if last_error else "Claude API call failed")


def _valid_category(category: str) -> str:
    if category in _category_names():
        return category
    return "Markets & Policy"


def _coerce_importance(value: Any) -> int:
    try:
        importance = int(value)
    except (TypeError, ValueError):
        importance = 1
    return min(5, max(1, importance))


def _coerce_source(source: Any) -> ArticleSource | None:
    if not isinstance(source, dict):
        return None
    name = str(source.get("name", "")).strip()
    url = str(source.get("url", "")).strip()
    if not name or not url:
        return None
    return ArticleSource(name=name, url=url)


def _parse_processed_articles(data: Any) -> list[ProcessedArticle]:
    raw_articles = data.get("articles", data) if isinstance(data, dict) else data
    if not isinstance(raw_articles, list):
        raise AIProcessingError("Claude JSON response did not include an articles list")

    processed: list[ProcessedArticle] = []
    for item in raw_articles:
        if not isinstance(item, dict):
            continue
        sources = [
            source
            for source in (_coerce_source(source_data) for source_data in item.get("sources", []))
            if source is not None
        ]
        title = str(item.get("title", "")).strip()
        summary = str(item.get("summary", "")).strip()
        if not title or not summary or not sources:
            continue
        processed.append(
            ProcessedArticle(
                title=title,
                summary=summary,
                category=_valid_category(str(item.get("category", "")).strip()),
                importance=_coerce_importance(item.get("importance")),
                sources=sources,
            )
        )
    return processed


def summarize_and_categorize(articles: list[RawArticle]) -> list[ProcessedArticle]:
    """Batch summarize, categorize, rank, and deduplicate articles with Claude."""
    if not articles:
        return []

    trimmed_articles = _trim_articles_to_token_budget(articles)
    if not trimmed_articles:
        raise AIProcessingError("No articles remain under the API token budget")

    prompt = _build_summary_prompt(trimmed_articles)
    response_text = _call_claude(prompt, max_tokens=config.MAX_OUTPUT_TOKENS)
    processed = _parse_processed_articles(_extract_json(response_text))
    logger.info("Claude returned %s processed PV articles", len(processed))
    return processed


def select_top_articles(articles: Iterable[ProcessedArticle]) -> list[ProcessedArticle]:
    """Sort by importance, enforce source diversity, cap final report, mark top stories."""
    sorted_articles = sorted(
        articles,
        key=lambda article: (article.importance, len(article.sources), article.title.lower()),
        reverse=True,
    )
    source_counts: Counter[str] = Counter()
    selected: list[ProcessedArticle] = []

    for article in sorted_articles:
        source_names = {source.name for source in article.sources}
        if any(source_counts[name] >= config.MAX_ARTICLES_PER_SOURCE for name in source_names):
            continue
        selected.append(article)
        for name in source_names:
            source_counts[name] += 1
        if len(selected) >= config.MAX_TOTAL_ARTICLES:
            break

    for index, article in enumerate(selected):
        article.is_top_story = index < config.TOP_STORIES_COUNT
    return selected


def fallback_process_articles(articles: Iterable[RawArticle]) -> list[ProcessedArticle]:
    """Create a raw digest when AI processing is unavailable."""
    processed: list[ProcessedArticle] = []
    for article in articles:
        text = f"{article.title} {article.raw_summary} {article.content}"
        if not _looks_pv_related(text) or _looks_promotional(text):
            continue
        processed.append(
            ProcessedArticle(
                title=article.title,
                summary=_shorten(article.content or article.raw_summary or article.title),
                category=_fallback_category(text),
                importance=_fallback_importance(article),
                sources=[ArticleSource(name=article.source_name, url=article.url)],
            )
        )
    return processed


def _week_payload(week_articles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "title": article.get("title", ""),
            "source": article.get("source", ""),
            "category": article.get("category", ""),
            "summary": article.get("summary", ""),
            "importance": article.get("importance", 1),
            "date_added": article.get("date_added", ""),
        }
        for article in week_articles
    ]


def generate_weekly_recap(week_articles: list[dict[str, Any]]) -> str:
    """Generate a 3-4 sentence Friday trend summary from the week's history."""
    if not week_articles:
        return ""

    prompt = f"""
Write the PVnews Week in Review as one compact paragraph of 3-4 sentences.
Focus on the week's key trends and themes across solar PV, manufacturing, markets,
deployment, software, and storage/grid integration. Avoid hype and avoid listing
every article.

Week articles:
{json.dumps(_week_payload(week_articles), ensure_ascii=False)}
""".strip()

    try:
        response_text = _call_claude(prompt, max_tokens=800)
        return " ".join(response_text.split())
    except CostLimitExceeded:
        raise
    except Exception as exc:
        logger.error("Weekly recap generation failed: %s", exc)
        return ""
