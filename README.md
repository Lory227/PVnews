# PVnews

AI-powered daily digest of photovoltaic industry news, delivered to your inbox every morning.

PVnews scrapes 6 RSS feeds, uses Claude AI to summarize, categorize, rank, and deduplicate articles, then sends a clean editorial-style email at 8 AM Amsterdam time.

## Features

- **6 curated sources** — PV Magazine, PV Tech, Solar Power World, CleanTechnica, Energy Storage News
- **AI summarization** — Claude Haiku 4.5 summarizes, categorizes, and ranks every article
- **Smart deduplication** — cross-source merging + history-based filtering via SQLite
- **Top 3 must-read stories** — highlighted at the top of each digest
- **6 categories** — Materials & Cells, Manufacturing, Markets & Policy, Projects, Software & Tools, Storage & Grid
- **Friday weekly recap** — AI-generated trend summary
- **Credit monitoring** — warns when API balance is low
- **Fallback mode** — keyword-based digest if AI is unavailable

## Quick Start (GitHub Actions)

1. **Fork** this repository
2. Go to **Settings > Secrets and variables > Actions** and add these secrets:

   | Secret | Description |
   |--------|-------------|
   | `ANTHROPIC_API_KEY` | From [console.anthropic.com](https://console.anthropic.com) |
   | `GMAIL_ADDRESS` | Your Gmail address |
   | `GMAIL_APP_PASSWORD` | Gmail app password ([create one here](https://myaccount.google.com/apppasswords)) |
   | `RECIPIENT_EMAIL` | Where to receive the digest |
   | `INITIAL_API_CREDIT_USD` | Your starting API credit balance (e.g. `5.00`) |

3. Go to **Actions**, enable workflows, and you're done. The digest runs daily at 8 AM Amsterdam time.

   To test immediately: click **Run workflow** on the PVnews Daily Digest workflow.

## Run Locally

```bash
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your credentials
python main.py --dry-run    # Generate report without sending email
python main.py              # Full run: generate + send email
python main.py --force      # Run even if already ran today
python main.py --output report.html  # Save to specific file
```

## Cost

Uses Claude Haiku 4.5 (~$0.03–0.05/day). A $5 API credit lasts ~3 months.

## Configuration

Edit `config.py` to customize:
- `RSS_FEEDS` — add or remove news sources
- `CATEGORIES` — modify categories and their colors
- `MAX_TOTAL_ARTICLES` — articles per digest (default: 15)
- `MAX_ARTICLES_PER_CATEGORY` — cap per category (default: 2)
- `TOP_STORIES_COUNT` — number of highlighted stories (default: 3)
- `MAX_DAILY_COST_USD` — daily API cost ceiling (default: $0.10)

## License

[MIT](LICENSE)

## Authors

Built by [@Lory227](https://github.com/Lory227) with [Claude](https://claude.ai).
