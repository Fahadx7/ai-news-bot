# CLAUDE.md — AI News Bot

This file documents the codebase for AI assistants working on this project.

## Project Overview

A bilingual (Arabic/English) AI-powered news bot with two independent subsystems:

1. **Python Telegram Bot** — fetches, curates, and publishes Arabic news to a Telegram channel on a schedule
2. **Cloudflare Worker** — serves a web UI and REST API backed by Cloudflare D1

Both systems share the same Groq LLM integration and news sources philosophy: **Saudi-first**, then regional Arabic, then global tech/AI/finance.

---

## Repository Structure

```
ai-news-bot/
├── main.py               # Entry point; scheduler + news cycle orchestration
├── config.py             # All configuration: env vars, RSS sources, keywords, schedule
├── groq_client.py        # Groq LLM wrapper: curation (select) + rewrite + health check
├── news_fetcher.py       # RSS + Google News fetching, dedup, smart_prefilter
├── telegram_bot.py       # Long-polling listener for /picks /saudi /tech /help /start
├── telegram_sender.py    # Telegram message formatting and sending
├── requirements.txt      # Python dependencies (requests, feedparser, APScheduler)
├── runtime.txt           # Python 3.11.9 (Railway)
├── Procfile              # Railway process: `worker: python main.py`
├── README.md             # User-facing feature overview
├── .env.example          # Template for required env vars
├── .gitignore
├── .github/
│   └── workflows/
│       └── deploy-worker.yml   # Auto-deploys Cloudflare Worker on push to cloudflare-worker/**
└── cloudflare-worker/
    ├── worker.js         # Full Cloudflare Worker: HTML UI + REST API + RSS pipeline
    ├── wrangler.toml     # Cloudflare config: D1 binding, rate limiter, cron trigger
    ├── schema.sql        # D1 database schema + seed data (feeds)
    └── deploy.sh         # Manual deploy helper (requires CLOUDFLARE_API_TOKEN)
```

---

## Python Bot — Architecture

### Data Flow

```
fetch_all_news()          # Parallel RSS + Google News → raw articles
    ↓
deduplicate()             # Remove URL/title duplicates
    ↓
smart_prefilter()         # Reduce to PREFILTER_MAX (80); Saudi quota = 30
    ↓
update_news_cache()       # Store in memory for /picks /saudi /tech commands
    ↓
GroqClient.curate_news()  # LLM selects top MAX_FINAL_NEWS (10) articles
    ↓
GroqClient.rewrite_news() # LLM rewrites each article: title_ar, summary_ar,
                          #   why_matters, category, emoji, hashtags, twitter_text
    ↓
send_news_digest()        # Send to Telegram: header + per-article messages + Twitter card
```

### Article Schema

Articles are plain dicts throughout the pipeline. After each stage they gain more fields:

| Field | Added by | Description |
|---|---|---|
| `id` | `fetch_rss` | MD5 hash of URL (12 chars) |
| `title` | `fetch_rss` | Original title |
| `summary` | `fetch_rss` | Stripped HTML summary |
| `url` | `fetch_rss` | Article URL |
| `source` | `fetch_rss` | Feed title |
| `category` | `fetch_rss` | `saudi`, `ar`, `tech`, `ai`, `finance` |
| `published` | `fetch_rss` | Raw publish date string |
| `fetched_at` | `fetch_rss` | UTC ISO timestamp |
| `is_saudi` | `fetch_rss` | Boolean; keyword-matched or category=`saudi` |
| `title_ar` | `rewrite_news` | LLM-rewritten Arabic title |
| `summary_ar` | `rewrite_news` | LLM-rewritten two-line Arabic summary |
| `why_matters` | `rewrite_news` | "ليه يهمك" — one-line relevance note |
| `category` | `rewrite_news` | LLM-refined category label |
| `emoji` | `rewrite_news` | Fitting emoji (🇸🇦 for Saudi) |
| `hashtags` | `rewrite_news` | List of Arabic hashtags |
| `twitter_text` | `rewrite_news` | Ready-to-tweet text ≤280 chars |

### Scheduling (Riyadh timezone — Asia/Riyadh)

| Job | Time | Function |
|---|---|---|
| News cycle | 08:00, 13:00, 18:00, 22:00 | `run_news_cycle()` |
| Daily report | 23:00 | `run_daily_report()` — double quota |

An immediate test cycle fires at startup.

### Telegram Bot Commands

The bot runs as a **long-polling** thread (no webhook, no public URL needed).

| Command | Handler | Behavior |
|---|---|---|
| `/start` | `handle_start` | Welcome message with feature overview |
| `/help` | `handle_help` | Same as `/start` |
| `/picks` | `handle_picks("all")` | Top 5 from cached articles, Twitter-ready |
| `/saudi` | `handle_picks("saudi")` | Top 5 Saudi articles from cache |
| `/tech` | `handle_picks("tech")` | Top 5 tech articles from cache |

Cache TTL is 30 minutes (`CACHE_TTL = 1800`). Commands call `GroqClient.generate_picks()` which runs curate + rewrite inline. If cache is empty or expired, the bot replies with an "no updated news" message in Arabic.

`handle_command()` also handles `@bot_mention` suffixes on command names.

### Groq LLM Details

- **Primary model**: `llama-3.3-70b-versatile` (or `GROQ_MODEL` env var)
- **Fallback chain**: `llama-3.1-8b-instant` → `mixtral-8x7b-32768`
- **Curation**: JSON response `{"selected": ["id1", "id2", ...]}`
- **Rewriting**: JSON response `{"items": [{id, title, summary, why_matters, category, emoji, twitter_text}]}`
- **Batch sizes**: Curation = 8 articles/call, Rewrite = 4 articles/call
- **Payload guard**: Summaries trimmed to 100 chars if payload > 6KB (`MAX_PAYLOAD_KB`)
- **Rate limit handling**: 429 → sleep 5s and continue; 413 → trim and continue
- `_parse_json()` strips markdown code fences before parsing, falls back to regex extraction
- `health_check()` pings all models on startup; logs a warning if none respond

---

## Cloudflare Worker — Architecture

The single `worker.js` file (734 lines) contains everything:

- **HTML UI** — dark Arabic catalog with card grid, category filters, search, sidebar trending
- **RSS pipeline** — `runPipeline()` fetches active feeds from D1 `feeds` table, translates new items via Groq, inserts to `articles` table
- **REST API** — served under `/api/*`

### HTML UI Details

- Dark theme: purple/cyan/green color scheme, RTL Arabic layout
- Header: logo, search bar, refresh button, live badge
- Category filter nav: all, 🤖 ai, 🇸🇦 saudi, 💰 economy, 🌍 global, 📜 historical
- Stats cards: total articles, last 24h count, active feeds
- Card grid: 3-column responsive (2-col @ 900px, 1-col @ 520px)
- Feature card (first item on main page) spans 2 columns
- Sidebar: trending (top 10 by importance + views), Twitter widget for copying tweet text
- Toast notifications for copy confirmation

### RSS Pipeline (`runPipeline`)

1. Load active feeds from D1 `feeds` table (limit 20)
2. Fetch all feeds in parallel (concurrency 6) using etag + `If-Modified-Since` headers
3. Update `feeds` table: `last_fetched_at`, `error_count`
4. Compute `guid_hash` per item (SHA-256 of `feedId|guid|link`)
5. Batch-query `articles` for existing hashes (100 at a time)
6. Select new items: max 3 per feed, 15 total per pipeline run
7. For each new item: translate via Groq, fetch OG image, extract YouTube ID
8. Insert with `INSERT OR IGNORE` (guid_hash is UNIQUE)
9. Returns `{fetched, new, translated, inserted, errors}`

**`categorize(title, summary, feedCategory)`** — classifies as `saudi`, `economy`, or the feed's default category using regex keyword matching.

**`translateArticle(item, feed, env)`** — calls Groq (same fallback chain as Python bot), system prompt styled as "Saudi tech blogger". Returns `{title (50-85 chars), summary (3-4 sentences), tweet (<260 chars), company, region, hashtags (array), importance (1-10)}`.

### API Endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/api/news` | Paginated articles; params: `cat`, `region`, `q` (FTS search), `page`, `limit` |
| GET | `/api/news/:id` | Single article (increments `views`) |
| POST | `/api/share/:id` | Returns Twitter intent URL (increments `shares`) |
| GET | `/api/trending` | Top 10 by `importance DESC, views DESC` (last **7 days**) |
| GET | `/api/categories` | Per-category counts (last 7 days) |
| GET | `/api/stats` | Total articles, last 24h count, active feeds, last update timestamp |
| GET | `/api/historical/today` | Historical events for today's date (MM-DD) |
| POST | `/api/pipeline/run` | Manually trigger feed pipeline |
| POST | `/api/backfill-images` | Fetch OG images for up to 50 articles missing `image_url` |
| GET | `/api/debug` | `{article_count, active_feeds, latest_3}` — quick sanity check |
| GET | `/api/ping` | `{ok, has_db, has_groq, time}` — health check; used by CI after deploy |

Search uses an FTS5 virtual table (`articles_fts`) over `title`, `translated_title`, `summary`, `translated_summary`. It does **not** search `hashtags` or `category`.

### D1 Database Schema

Defined in `cloudflare-worker/schema.sql`. Applied once manually via `wrangler d1 execute`.

**`articles`**
- `id` INTEGER PRIMARY KEY AUTOINCREMENT
- `guid_hash` TEXT UNIQUE — SHA-256 of `feedId|guid|link`; prevents duplicates on re-run
- `source`, `source_url` TEXT
- `url` TEXT — resolved redirect URL (Google News redirects resolved via `resolveRedirect()`)
- `title` TEXT — original
- `translated_title` TEXT — Arabic LLM output (50-85 chars target)
- `summary` TEXT — original (max 500 chars)
- `translated_summary` TEXT — Arabic, 3-4 sentences
- `tweet_text` TEXT — ready-to-tweet Arabic (≤280 chars)
- `image_url`, `video_url` TEXT
- `media_type` TEXT — `"article"` or `"video"`
- `category` TEXT — `ai`, `saudi`, `economy`, `global`, `historical`
- `region` TEXT — `US`, `EU`, `China`, `SA`, `MENA`, `Global`
- `company` TEXT
- `hashtags` TEXT — JSON array
- `importance` INTEGER 1-10
- `published_at` INTEGER — Unix timestamp
- `created_at` INTEGER — Unix timestamp (auto-set on insert)
- `views` INTEGER DEFAULT 0
- `shares` INTEGER DEFAULT 0
- Indexes on: `published_at DESC`, `category`, `importance DESC`, `created_at DESC`

**`articles_fts`** — FTS5 virtual table, auto-synced to `articles` via insert/update/delete triggers. Indexed columns: `title`, `translated_title`, `summary`, `translated_summary`.

**`feeds`**
- `id`, `name`, `url` UNIQUE
- `category`, `region`, `priority` (higher = checked more frequently)
- `etag`, `last_modified` — for conditional HTTP requests (304 Not Modified optimization)
- `last_fetched_at`, `last_success_at`, `error_count` — operational tracking
- `active` INTEGER (1/0) — set to 0 to disable a feed without deleting it

`schema.sql` seeds the `feeds` table with all production sources (34 feeds total: 14 Saudi priority 6-9, 7 Arabic priority 6-8, 7 tech priority 6-8, 4 AI priority 8-9, 2 finance priority 7).

**`historical_events`**
- `id`, `event_date` (MM-DD), `event_year`
- `title_ar`, `description_ar`
- `image_url`, `category`, `source_url`

### Cron Trigger

`wrangler.toml` sets `crons = ["*/15 * * * *"]` — pipeline runs every 15 minutes via `scheduled()` handler.

### CORS

Allowed origins: `https://fahadai.news`, `https://www.fahadai.news`, `https://fahadai-news.aboamran2013.workers.dev`

### Rate Limiting

Cloudflare Rate Limiter binding `API_LIMITER`: 100 req/60s per IP.

---

## Configuration Reference (`config.py`)

| Variable | Default | Description |
|---|---|---|
| `GROQ_API_KEY` | env | Required. Groq API key |
| `TELEGRAM_BOT_TOKEN` | env | Required. Bot token from @BotFather |
| `TELEGRAM_CHAT_ID` | env | Required. Target channel/chat ID |
| `GROQ_MODEL` | `llama-3.3-70b-versatile` | Primary Groq model (env override) |
| `GROQ_MODELS` | see below | Full fallback chain |
| `PARALLEL_WORKERS` | 18 | Concurrent RSS fetch threads |
| `FETCH_TIMEOUT` | 25s | Per-source HTTP timeout |
| `SOURCE_RETRIES` | 1 | Retries per failed source |
| `BATCH_SIZE` | 8 | Articles per curation LLM call |
| `MAX_FINAL_NEWS` | 10 | Articles per news cycle |
| `PREFILTER_MAX` | 80 | Max articles passed to Groq after prefilter |
| `MAX_TITLE_LEN` | 120 | Title truncation limit before LLM call |
| `MAX_SUMMARY_LEN` | 200 | Summary truncation limit before LLM call |
| `MAX_PAYLOAD_KB` | 6 | Payload size threshold; triggers summary trimming to 100 chars |
| `SCHEDULE_HOURS` | `[8, 13, 18, 22]` | Daily news cycle hours (Riyadh TZ) |
| `DAILY_REPORT_HOUR` | 23 | Daily comprehensive report hour |
| `CACHE_TTL` | 1800 | Bot news cache TTL in seconds (30 min) |

**Groq model fallback chain** (`GROQ_MODELS`):
1. `llama-3.3-70b-versatile`
2. `llama-3.1-8b-instant`
3. `mixtral-8x7b-32768`

### News Source Categories

- `SAUDI_SOURCES` — 14 Saudi RSS feeds (sabq, spa, alriyadh, okaz, alyaum, al-jazirah, aleqt, argaam, makkah, alwatan, al-madina, aawsat, alarabiya)
- `ARABIC_SOURCES` — 7 general Arabic feeds (aljazeera, cnn arabic, bbc arabic, alarabiya, skynewsarabia, france24, dw)
- `TECH_SOURCES` — 7 tech feeds (reuters, theverge, techcrunch, arstechnica, wired, venturebeat, engadget)
- `AI_SOURCES` — 4 AI-focused feeds (openai, anthropic, deepmind, huggingface)
- `FINANCE_SOURCES` — 2 finance feeds (reuters business, ft)

Google News queries: 7 Saudi economy/tech terms, 5 general AI/tech terms.

`SAUDI_KEYWORDS` — 25+ Arabic keywords for auto-classification (السعودية, نيوم, أرامكو, رؤية 2030, etc.). `is_saudi_news()` does case-insensitive substring match against `title + summary`.

---

## Development Workflows

### Running Locally (Python Bot)

```bash
# 1. Set env vars
cp .env.example .env
# Edit .env with real keys

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run
python main.py
```

The bot runs an immediate test cycle on startup, then follows the schedule.

### Running Locally (Cloudflare Worker)

```bash
cd cloudflare-worker
npm install -g wrangler   # if not installed

# Login to Cloudflare
wrangler login

# Apply schema to local D1 (first time)
wrangler d1 execute fahadai-news --local --file=schema.sql

# Local dev
wrangler dev

# Deploy manually
CLOUDFLARE_API_TOKEN=xxx bash deploy.sh
```

### Deploying

**Python Bot**: Push to GitHub → Railway auto-deploys. No build step; Railway reads `Procfile` and `runtime.txt`.

**Cloudflare Worker**: Push changes to `cloudflare-worker/**` on `main` → GitHub Actions (`deploy-worker.yml`) deploys via `cloudflare/wrangler-action@v3`, then smoke-tests `/api/ping`.

Required GitHub Secrets for Worker deploy:
- `CLOUDFLARE_API_TOKEN`
- `CLOUDFLARE_ACCOUNT_ID`

**D1 schema changes**: Must be applied manually with `wrangler d1 execute fahadai-news --file=schema.sql`. The GitHub Action does not run migrations.

---

## Key Conventions

### Language

- Code comments and docstrings are written in **Arabic** throughout the Python codebase
- Variable names and function names are in **English**
- Log messages mix Arabic and English
- Maintain this style when editing existing files

### Error Handling

- RSS fetch failures are silently swallowed — `fetch_rss` returns `[]` on any error
- Groq failures fall back to the raw `prefiltered` list capped at `MAX_FINAL_NEWS`
- The `_call()` method iterates the full model list before giving up
- Never raise exceptions out of a news cycle — the scheduler must keep running
- Worker pipeline catches per-item errors and logs them; increments `error_count` on the feed

### Telegram Message Format

Each article is sent as two separate messages:
1. Full article: `format_full_article()` — HTML parse mode, `disable_web_page_preview=True`
2. Twitter card: `format_twitter_card()` + inline keyboard with Twitter intent URL + source link button

Messages are HTML-escaped via `escape_html()` before sending. Telegram HTML parse mode supports: `<b>`, `<i>`, `<a>`, `<code>`, `<pre>`.

Messages longer than 4000 chars are truncated with a note (`[محتوى مقطوع]`).

### Adding New RSS Sources

**Python bot**: Edit `config.py`. Add the URL to the appropriate list (`SAUDI_SOURCES`, `TECH_SOURCES`, etc.) under the `RSS_SOURCES` dict. No code changes needed elsewhere.

**Cloudflare Worker**: Insert a row into the D1 `feeds` table directly (`wrangler d1 execute`), or add it to `schema.sql` and re-run the migration. The pipeline reads feeds from D1 at runtime.

### Adding Saudi Keywords

Add to `SAUDI_KEYWORDS` in `config.py`. The `is_saudi_news()` function does a case-insensitive substring match against `title + summary`.

### Changing Schedule

Edit `SCHEDULE_HOURS` in `config.py`. APScheduler picks up the list on startup.

### Worker: Adding a New API Route

In `worker.js`, add a handler function and register it in `handleApi()` using the existing pattern (path string match or regex match).

---

## External Services & URLs

| Service | Purpose | URL/Endpoint |
|---|---|---|
| Groq API | LLM curation + rewriting | `https://api.groq.com/openai/v1/chat/completions` |
| Telegram Bot API | Send messages, polling | `https://api.telegram.org/bot{TOKEN}/...` |
| Cloudflare D1 | Worker database | Bound as `env.DB`; database_id `07c43f84-9f67-4878-9c90-38f334253d8d` |
| Cloudflare Rate Limiter | API rate limiting | Bound as `env.API_LIMITER` |
| Live worker URL | Web UI | `https://fahadai-news.aboamran2013.workers.dev/` |
| Custom domain | Web UI | `https://fahadai.news` |

---

## Known Constraints

- **No webhook**: Telegram bot uses long polling. Requires a persistent process (Railway worker dyno), not a serverless function.
- **No feedparser in Worker**: `worker.js` has its own XML parser (`parseXml`) because feedparser is Python-only. Parses both `<item>` (RSS) and `<entry>` (Atom), up to 30 items per feed.
- **Worker has no external state**: All Python bot state (news cache, scheduler) is in-process memory. Restarts clear the cache.
- **Google News redirect resolution**: Worker resolves `news.google.com` redirects via `HEAD` request in `resolveRedirect()`. Python bot does not resolve these.
- **D1 schema is not auto-migrated**: Schema changes require a manual `wrangler d1 execute` command. The CI/CD pipeline deploys the worker code only.
- **iOS Twitter deep-link limitation**: The Twitter intent URL opens web Twitter on iOS rather than the app. This is a known platform limitation.
- **FTS search scope**: Full-text search covers `title`, `translated_title`, `summary`, `translated_summary` only — not `hashtags`, `category`, or `company`.
