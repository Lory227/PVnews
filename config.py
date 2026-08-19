"""Configuration for the PVnews daily digest application."""

RSS_FEEDS = [
    {
        "name": "PV Magazine Global",
        "url": "https://www.pv-magazine.com/feed",
        "focus": "Comprehensive PV coverage",
    },
    {
        "name": "PV Magazine USA",
        "url": "https://pv-magazine-usa.com/feed",
        "focus": "US market + policy",
    },
    {
        "name": "PV Tech",
        "url": "https://www.pv-tech.org/feed",
        "focus": "Technical + manufacturing",
    },
    {
        "name": "Solar Power World",
        "url": "https://solarpowerworldonline.com/feed",
        "focus": "Installation + deployment",
    },
    {
        "name": "CleanTechnica",
        "url": "https://cleantechnica.com/feed",
        "focus": "Broader cleantech + solar",
    },
    {
        "name": "Energy Storage News",
        "url": "https://www.energy-storage.news/feed",
        "focus": "Storage + grid integration",
    },
]

CATEGORIES = [
    {
        "name": "PV Materials & Cell Technology",
        "color": "#2196F3",
        "keywords": [
            "perovskite",
            "tandem",
            "cell",
            "cells",
            "module efficiency",
            "efficiency record",
            "silicon",
            "wafer",
            "heterojunction",
            "topcon",
            "hjt",
            "pv materials",
            "research",
            "r&d",
        ],
    },
    {
        "name": "Manufacturing & Supply Chain",
        "color": "#607D8B",
        "keywords": [
            "factory",
            "manufacturing",
            "supply chain",
            "production",
            "capacity",
            "tariff",
            "tariffs",
            "trade",
            "polysilicon",
            "ingot",
            "raw materials",
            "shipment",
        ],
    },
    {
        "name": "Markets & Policy",
        "color": "#4CAF50",
        "keywords": [
            "policy",
            "regulation",
            "regulations",
            "incentive",
            "market",
            "forecast",
            "auction",
            "subsidy",
            "ira",
            "government",
            "program",
            "ppa",
        ],
    },
    {
        "name": "Projects & Deployment",
        "color": "#FF9800",
        "keywords": [
            "project",
            "deployment",
            "installation",
            "utility-scale",
            "rooftop",
            "solar farm",
            "commissioned",
            "portfolio",
            "developer",
            "epc",
        ],
    },
    {
        "name": "Modelling, Software & Tools",
        "color": "#9C27B0",
        "keywords": [
            "software",
            "tool",
            "tools",
            "model",
            "modelling",
            "simulation",
            "ai",
            "monitoring",
            "digital twin",
            "forecasting",
            "design software",
        ],
    },
    {
        "name": "Energy Storage & Grid Integration",
        "color": "#00BCD4",
        "keywords": [
            "storage",
            "battery",
            "batteries",
            "grid",
            "hybrid",
            "inverter",
            "interconnection",
            "smart grid",
            "stability",
            "bess",
            "virtual power plant",
        ],
    },
]

MAX_ARTICLES_PER_SOURCE = 4
MAX_TOTAL_ARTICLES = 15
MAX_ARTICLES_PER_CATEGORY = 2
TOP_STORIES_COUNT = 3
TIMEZONE = "Europe/Amsterdam"
SCHEDULE_HOUR = 8

DATABASE_PATH = "pvnews.db"
LOG_FILE = "pvnews.log"
REPORTS_DIR = "reports"

MAX_DAILY_COST_USD = 0.10
LOW_CREDIT_THRESHOLD_USD = 1.00
COST_PER_MILLION_INPUT_TOKENS_USD = 0.80
COST_PER_MILLION_OUTPUT_TOKENS_USD = 4.00
MAX_INPUT_TOKENS = 50_000
MAX_OUTPUT_TOKENS = 8_192
ARTICLE_CONTENT_CHAR_LIMIT = 3_000

MAX_RAW_ARTICLES_PER_RUN = 30
RSS_FEED_TIMEOUT_SECONDS = 15
AI_API_TIMEOUT_SECONDS = 60
AI_MAX_RETRIES = 1
AI_RETRY_BACKOFF_SECONDS = 5
MIN_CONTENT_CHARS = 200

DB_RETENTION_DAYS = 30
LOG_RETENTION_DAYS = 7
REPORT_RETENTION_COUNT = 14

ANTHROPIC_MODEL = "claude-haiku-4-5-20251001"

