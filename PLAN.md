# PVnews - Daily PV Industry News Digest App

## Context
Build a Python application that automatically scrapes the latest PV (photovoltaic/solar) industry news each morning, uses AI to summarize and categorize articles, generates a clean report, and emails it at 8 AM Amsterdam time. The app should be smart about deduplication, source diversity, and importance ranking to deliver a concise, high-value daily briefing.

## Architecture Overview

```
RSS Feeds (6 sources)
       |
  [feedparser]       ──>  Fetch articles from all sources
       |
  [SQLite]           ──>  Deduplicate against previously sent articles
       |
  [trafilatura]      ──>  Extract full article content
       |
  [Claude Haiku 4.5] ──>  Summarize + categorize + rank importance
       |                   + detect cross-source duplicates
       |
  [Jinja2 + premailer] ──>  Generate HTML report (email-friendly)
       |
  [smtplib / Gmail]  ──>  Send email
       |
  [cron]             ──>  Schedule daily at 8 AM Amsterdam time
```

## News Sources (RSS feeds - reliable, no scraping fragility)

| Source | Feed URL | Focus |
|--------|----------|-------|
| PV Magazine Global | `https://www.pv-magazine.com/feed` | Comprehensive PV coverage |
| PV Magazine USA | `https://pv-magazine-usa.com/feed` | US market + policy |
| PV Tech | `https://www.pv-tech.org/feed` | Technical + manufacturing |
| Solar Power World | `https://solarpowerworldonline.com/feed` | Installation + deployment |
| CleanTechnica | `https://cleantechnica.com/feed` | Broader cleantech + solar |
| Energy Storage News | `https://www.energy-storage.news/feed` | Storage + grid integration |

Source diversity rule: max 4 articles per source in the final report to prevent any single outlet from dominating.

## News Categories

1. **PV Materials & Cell Technology** - Perovskites, tandem cells, silicon, efficiency records, R&D breakthroughs
2. **Manufacturing & Supply Chain** - Factory expansions, production capacity, trade/tariffs, raw materials
3. **Markets & Policy** - Regulations, incentives, market trends, forecasts, government programs
4. **Projects & Deployment** - Utility-scale installations, rooftop solar, notable projects worldwide
5. **Modelling, Software & Tools** - Simulation tools, AI in PV, monitoring, design software
6. **Energy Storage & Grid Integration** - Batteries, grid stability, hybrid systems, smart grids

## Core Features

### 1. Top 3 Must-Read Stories
AI selects the 3 most impactful stories of the day and places them prominently at the top of the report with slightly longer summaries (3-4 sentences instead of 2).

### 2. Smart Deduplication
- **Cross-source merging**: When multiple sources cover the same story, AI merges them into one entry listing all sources rather than showing duplicates.
- **Cross-day tracking**: SQLite database tracks previously sent article URLs and titles to avoid resending old news.

### 3. Source Diversity
Cap of max 4 articles per source in the final report. If one source has many articles, only the highest-importance ones are kept.

### 4. Weekly Friday Recap
On Fridays, the digest includes an extra "Week in Review" section: a brief AI-generated paragraph summarizing the week's key trends and themes (pulled from the SQLite history of that week's articles).

### 5. Read-Time Estimate
The report header shows an estimated read time (e.g., "~3 min read") calculated from the total word count of all summaries.

### 6. Error Resilience
- If a single RSS feed fails, the pipeline continues with the remaining sources
- If the AI API fails, a raw (unsummarized) digest is sent as fallback
- If email sending fails, the report is saved locally as an HTML file
- All errors are logged to a log file

## Project Structure

```
PVnews/
├── main.py                  # Entry point - orchestrates the pipeline
├── config.py                # Configuration (sources, categories, limits)
├── scraper.py               # RSS fetching + article content extraction
├── summarizer.py            # Claude API: summarize + categorize + rank + dedup
├── report.py                # Jinja2 HTML report generation
├── emailer.py               # Email sending via Gmail SMTP
├── db.py                    # SQLite operations (article history, weekly recap)
├── templates/
│   └── digest.html          # Jinja2 email template
├── requirements.txt         # Python dependencies
├── .env.example             # Template for required env vars
├── .env                     # API keys, email credentials (gitignored)
└── .gitignore
```

## Implementation Plan

### Step 1: Project scaffolding
**Files**: `.gitignore`, `.env.example`, `requirements.txt`, `config.py`

- Create `.gitignore` (`.env`, `__pycache__/`, `*.db`, `*.log`)
- Create `.env.example` with placeholder keys:
  ```
  ANTHROPIC_API_KEY=your-key-here
  GMAIL_ADDRESS=your-email@gmail.com
  GMAIL_APP_PASSWORD=your-app-password
  RECIPIENT_EMAIL=recipient@example.com
  ```
- Create `requirements.txt`:
  ```
  feedparser
  trafilatura
  anthropic
  jinja2
  premailer
  python-dotenv
  pytz
  ```
- Create `config.py` with:
  - `RSS_FEEDS` list (url, name, focus)
  - `CATEGORIES` list with keywords for fallback classification
  - `MAX_ARTICLES_PER_SOURCE = 4`
  - `MAX_TOTAL_ARTICLES = 15`
  - `TOP_STORIES_COUNT = 3`
  - `TIMEZONE = "Europe/Amsterdam"`
  - `SCHEDULE_HOUR = 8`

### Step 2: SQLite database layer (`db.py`)
**Purpose**: Track article history for deduplication and weekly recaps.

- `init_db()`: Create `articles` table (id, url, title, source, category, summary, importance, date_added)
- `is_article_seen(url, title)`: Check if article was already sent (by URL match or fuzzy title match)
- `save_articles(articles)`: Store sent articles
- `get_week_articles()`: Retrieve this week's articles for Friday recap
- Database file: `pvnews.db` (auto-created, gitignored)

### Step 3: RSS scraper (`scraper.py`)
**Purpose**: Fetch and extract articles from all RSS sources.

- `fetch_all_feeds(feeds) -> list[RawArticle]`:
  - Iterate through RSS feeds, parse with `feedparser`
  - Filter to last 24 hours (compare `published_parsed` to now)
  - Handle feed errors gracefully (log warning, skip broken feed)
  - Return `RawArticle` dataclass: `title, url, source_name, published_date, raw_summary`
- `extract_content(article) -> str`:
  - Use `trafilatura.fetch_url()` + `trafilatura.extract()` to get full text
  - Fall back to RSS `summary` field if extraction fails
  - Truncate to ~3000 chars to stay within AI token limits
- `deduplicate_by_url(articles, db) -> list[RawArticle]`:
  - Remove articles already in the SQLite database

### Step 4: AI summarizer (`summarizer.py`)
**Purpose**: Use Claude Haiku 4.5 to process all articles in a single batch.

- `summarize_and_categorize(articles) -> list[ProcessedArticle]`:
  - Send all articles to Claude in ONE prompt (batch processing, not per-article)
  - Prompt instructs Claude to:
    1. Summarize each article in 2-3 sentences
    2. Assign exactly one category from the predefined list
    3. Rate importance 1-5 (5 = industry-changing, 1 = minor)
    4. Detect duplicate stories across sources and merge them (list all source URLs)
    5. Return structured JSON
  - Parse JSON response into `ProcessedArticle` dataclass:
    `title, summary, category, importance, sources: list[{name, url}], is_top_story`
- `select_top_articles(articles) -> list[ProcessedArticle]`:
  - Sort by importance descending
  - Apply source diversity cap (max 4 per source)
  - Take top 15 articles total
  - Mark top 3 as "must-read"
- `generate_weekly_recap(week_articles) -> str` (Friday only):
  - Send the week's article titles + summaries to Claude
  - Ask for a 3-4 sentence trend summary

### Step 5: Report generator (`report.py`)
**Purpose**: Render the HTML email from processed articles.

- `generate_report(articles, weekly_recap=None) -> str`:
  - Load Jinja2 template from `templates/digest.html`
  - Pass data: date, read_time, top_stories, categories_with_articles, weekly_recap
  - Run through `premailer.transform()` to inline all CSS
  - Return final HTML string
- `calculate_read_time(articles) -> str`:
  - Count total words across all summaries, divide by 200 wpm
  - Return formatted string like "~3 min read"
- `save_report_locally(html, date) -> str`:
  - Save to `reports/YYYY-MM-DD.html` as backup / fallback

**Design Direction**: Modern magazine editorial style inspired by National Geographic.

**Design Principles**:
- **Bold visual hierarchy** — Large, confident headlines that draw the eye. Clear distinction between top stories and secondary articles.
- **Warm, solar-inspired color palette** — Primary: deep navy (#1a2332) for headers/text. Accent: solar gold/amber (#d4a017) for highlights, borders, category markers. Background: warm off-white (#faf8f5). Secondary accent: burnt orange (#c4621a) for "must-read" badges.
- **Editorial typography** — System font stack with Georgia/serif for headlines (editorial feel), clean sans-serif (system-ui) for body text. Generous line height (1.6) for readability.
- **Whitespace-forward layout** — Generous padding and margins. Let content breathe like a premium magazine spread.
- **Striking section breaks** — Thin gold accent lines between sections. Category headers with a bold left border bar (colored per category).
- **Card-based top stories** — Each top story in a visually distinct card with subtle shadow and gold left border. Numbered with large, bold numerals.
- **Category color coding** — Each category gets a subtle color accent (left border) for quick scanning:
  - Materials & Cells: `#2196F3` (blue - innovation)
  - Manufacturing: `#607D8B` (steel gray)
  - Markets & Policy: `#4CAF50` (green - growth)
  - Projects: `#FF9800` (orange - energy)
  - Software & Tools: `#9C27B0` (purple - tech)
  - Storage & Grid: `#00BCD4` (teal - connectivity)
- **"Must-Read" badge** — Small burnt orange label on top 3 stories
- **Source attribution** — Subtle, italic, smaller text below each summary with linked source names
- **Footer** — Clean, minimal, with subtle divider line

**Template layout** (`templates/digest.html`):
```
┌──────────────────────────────────────────────────┐
│                                                  │
│   [solar icon]  P V n e w s                      │
│   ─────────────────────────────                  │
│   Your Daily Solar Industry Briefing             │
│   Tuesday, August 18, 2026  ·  ~3 min read      │
│                                                  │
│ ════════════════════════════════════════════════  │
│                                                  │
│   T O P   S T O R I E S                          │
│                                                  │
│   ┌─ gold border ─────────────────────────────┐  │
│   │  MUST READ                                │  │
│   │  ① Record 34.2% Tandem Cell Efficiency    │  │
│   │     Achieved by HZB Research Team         │  │
│   │                                           │  │
│   │     3-4 sentence summary with key         │  │
│   │     details and industry impact...        │  │
│   │                                           │  │
│   │     PV Magazine · PV Tech                 │  │
│   └───────────────────────────────────────────┘  │
│                                                  │
│   ┌─ gold border ─────────────────────────────┐  │
│   │  ② [Second top story]                     │  │
│   │     ...                                   │  │
│   └───────────────────────────────────────────┘  │
│                                                  │
│   ┌─ gold border ─────────────────────────────┐  │
│   │  ③ [Third top story]                      │  │
│   │     ...                                   │  │
│   └───────────────────────────────────────────┘  │
│                                                  │
│ ──── ◆ ──────────────────────────────────────    │
│                                                  │
│   █ PV MATERIALS & CELL TECHNOLOGY               │
│   blue left bar                                  │
│                                                  │
│   ▸ Article Title Here                           │
│     2 sentence summary. Key takeaway             │
│     explained concisely.                         │
│     Source: PV Magazine                           │
│                                                  │
│   ▸ Another Article Title                        │
│     Summary text...                              │
│     Sources: PV Tech, CleanTechnica              │
│                                                  │
│ ──────────────────────────────────────────────── │
│                                                  │
│   █ MANUFACTURING & SUPPLY CHAIN                 │
│   gray left bar                                  │
│                                                  │
│   ▸ Article Title                                │
│     Summary text...                              │
│     Source: Solar Power World                    │
│                                                  │
│ ──────────────────────────────────────────────── │
│                                                  │
│   ... (remaining categories, only if they        │
│        have articles — empty ones are hidden)    │
│                                                  │
│ ════════════════════════════════════════════════  │
│                                                  │
│   W E E K   I N   R E V I E W  (Fridays only)   │
│   ┌──────────────────────────────────────────┐   │
│   │  AI-generated 3-4 sentence summary of    │   │
│   │  the week's key trends and themes.       │   │
│   └──────────────────────────────────────────┘   │
│                                                  │
│ ──────────────────────────────────────────────── │
│   PVnews · Powered by AI · Sources: PV Magazine,│
│   PV Tech, Solar Power World, CleanTechnica,     │
│   Energy Storage News                            │
│                                                  │
└──────────────────────────────────────────────────┘
```

**Email compatibility notes**:
- All CSS must be inlined via `premailer` (email clients strip `<style>` tags)
- Use table-based layout for Outlook compatibility
- System font stack: `Georgia, 'Times New Roman', serif` for headlines, `system-ui, -apple-system, 'Segoe UI', sans-serif` for body
- Max width: 640px, centered, for optimal reading on all devices
- Background colors via table cells (not divs) for email client support

### Step 6: Email sender (`emailer.py`)
**Purpose**: Send the HTML report via Gmail SMTP.

- `send_email(html_content, subject, recipient)`:
  - Build `MIMEMultipart('alternative')` message
  - Attach HTML content as `MIMEText(html, 'html')`
  - Connect via `smtplib.SMTP_SSL('smtp.gmail.com', 465)`
  - Authenticate with app-specific password from `.env`
  - Send and close connection
  - Log success/failure
- Subject line format: `"PVnews Daily | Aug 18, 2026 | Top: [top story title]"`

### Step 7: Main orchestrator (`main.py`)
**Purpose**: Wire everything together with error handling.

- `run_pipeline(dry_run=False)`:
  1. Initialize DB
  2. Fetch all RSS feeds → raw articles
  3. Deduplicate against DB history
  4. Extract full content for each article
  5. Send to AI for summarization + categorization
  6. Apply source diversity cap + select top articles
  7. If Friday → generate weekly recap
  8. Generate HTML report
  9. Calculate read time
  10. If not dry_run → send email
  11. Save articles to DB
  12. Save report locally as backup
  13. Log completion summary
- CLI arguments:
  - `--dry-run`: Generate report + save locally, don't send email
  - `--output FILE`: Save report to specific file path
- Logging: configure to both console and `pvnews.log`

### Step 8: Scheduling (deferred - user decides deployment later)
- Document cron setup for various environments:
  - Local Mac: `crontab -e` with launchd alternative
  - VPS: standard cron
  - GitHub Actions: workflow YAML
- Use `Europe/Amsterdam` timezone handling in Python regardless of system timezone

## Tech Decisions

- **Claude Haiku 4.5** for summarization (fast, cheap ~$0.01/day, strong enough for summaries)
- **Single-prompt batch** approach (send all articles in one API call, not one per article — cheaper and enables cross-article dedup)
- **RSS-first** (no HTML scraping = no breakage when sites redesign)
- **HTML email body** (renders inline, mobile-friendly, no attachment to open)
- **Gmail SMTP** for sending (free, simple, 1 email/day)
- **SQLite** for history (zero setup, file-based, perfect for single-user app)

## Verification

1. `python main.py --dry-run` — generates report, saves locally, no email sent. Inspect the HTML file in a browser.
2. `python main.py` — full run, verify email arrives in inbox with correct formatting
3. Run twice in a row — second run should show fewer/no articles due to deduplication
4. Test on a Friday — verify "Week in Review" section appears
5. Kill one RSS feed URL temporarily — verify pipeline continues with remaining sources
6. Check email renders correctly in Gmail web, Gmail mobile, Apple Mail
7. Verify timezone: run at different times and confirm the date in the report matches Amsterdam time
