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
├── .env.example          # Template for required env vars
├── .gitignore
├── .github/
│   └── workflows/
│       └── deploy-worker.yml   # Auto-deploys Cloudflare Worker on push
└── cloudflare-worker/
    ├── worker.js         # Full Cloudflare Worker: HTML UI + REST API + RSS pipeline
    ├── wrangler.toml     # Cloudflare config: D1 binding, rate limiter, cron trigger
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
                          #   why_matters, category, emoji, twitter_text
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

Cache TTL is 30 minutes (`CACHE_TTL = 1800`). Commands call `GroqClient.generate_picks()` which runs curate + rewrite inline.

### Groq LLM Details

- **Primary model**: `openai/gpt-oss-120b` (or `GROQ_MODEL` env var)
- **Fallback chain**: `openai/gpt-oss-20b` (Groq shut down the llama-3.x models on 2026-08-16)
- **Curation**: JSON response `{"selected": ["id1", "id2", ...]}`
- **Rewriting**: JSON response `{"items": [{id, title, summary, why_matters, category, emoji, twitter_text}]}`
- **Batch sizes**: Curation = 8 articles/call, Rewrite = 4 articles/call
- **Payload guard**: Summaries trimmed to 100 chars if payload > 6KB (MAX_PAYLOAD_KB)
- **Rate limit handling**: 429 → sleep 5s and continue; 413 → trim and continue
- `_parse_json()` strips markdown code fences before parsing, falls back to regex extraction

---

## Cloudflare Worker — Architecture

The single `worker.js` file contains everything:

- **HTML UI** — dark Arabic catalog with card grid, category filters, search, sidebar trending
- **RSS pipeline** — `runPipeline()` fetches active feeds from D1 `feeds` table, translates new items via Groq, inserts to `articles` table
- **REST API** — served under `/api/*`

### API Endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/api/news` | Paginated articles; params: `cat`, `region`, `q`, `page`, `limit` |
| GET | `/api/news/:id` | Single article (increments `views`) |
| POST | `/api/share/:id` | Returns Twitter intent URL (increments `shares`) |
| GET | `/api/trending` | Top 10 by `importance DESC, views DESC` (last 24h) |
| GET | `/api/categories` | Per-category counts (last 7 days) |
| GET | `/api/stats` | Total articles, last 24h, active feeds |
| GET | `/api/historical/today` | Historical events for today's date (MM-DD) |
| POST | `/api/pipeline/run` | Manually trigger feed pipeline |
| POST | `/api/backfill-images` | Fetch OG images for articles missing `image_url` |

### D1 Database Schema (inferred from queries)

**`articles`**
- `id` INTEGER PRIMARY KEY
- `guid_hash` TEXT UNIQUE — SHA-256 of `feedId|guid|link`
- `source`, `source_url` TEXT
- `url` TEXT — resolved redirect URL
- `title` TEXT — original
- `translated_title` TEXT — Arabic LLM output
- `summary` TEXT — original (max 500 chars)
- `translated_summary` TEXT
- `tweet_text` TEXT — ready-to-tweet Arabic (≤280 chars)
- `image_url` TEXT
- `video_url` TEXT
- `media_type` TEXT — `"article"` or `"video"`
- `category` TEXT — `ai`, `saudi`, `economy`, `global`, `historical`
- `region` TEXT — `US`, `EU`, `China`, `SA`, `MENA`, `Global`
- `company` TEXT
- `hashtags` TEXT — JSON array
- `importance` INTEGER 1-10
- `published_at` INTEGER — Unix timestamp
- `created_at` INTEGER — Unix timestamp
- `views` INTEGER
- `shares` INTEGER

**`feeds`**
- `id`, `name`, `url`, `category`, `region`, `priority`, `etag`, `last_modified`, `last_fetched_at`, `last_success_at`, `error_count`, `active`

**`historical_events`**
- `id`, `event_date` (MM-DD), `event_year`, `title_ar`, `description_ar`, `image_url`, `category`, `source_url`

**`articles_fts`** — FTS5 virtual table joined to `articles` for full-text search

### Cron Trigger

`wrangler.toml` sets `crons = ["*/15 * * * *"]` — pipeline runs every 15 minutes via `scheduled()` handler.

Each run takes 20 active feeds in fair rotation: `ORDER BY COALESCE(last_fetched_at,0) - priority*1800` (the longest-waiting feed first, priority = 30 min head start per point). A failed fetch still sets `last_fetched_at`, and a feed is switched off (`active = 0`) after `FEED_MAX_ERRORS` (96) failures in a row. `FEED_FIXES` holds one-time, idempotent feed repairs applied at the start of each run.

`categorize()` decides the article category: whole-word Saudi terms (`SAUDI_RE`), or the LLM's `region === "SA"` on a feed filed as `saudi`, → `saudi`; economy terms → `economy`; a non-Saudi story from a feed filed as `saudi` → `global`; otherwise the feed's category. URLs are removed before matching, and `stripHtml()` decodes `&lt;…&gt;` before removing tags, so image URLs never reach the summary.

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
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Primary Groq model (env override) |
| `PARALLEL_WORKERS` | 18 | Concurrent RSS fetch threads |
| `FETCH_TIMEOUT` | 25s | Per-source HTTP timeout |
| `SOURCE_RETRIES` | 1 | Retries per failed source |
| `BATCH_SIZE` | 8 | Articles per curation LLM call |
| `MAX_FINAL_NEWS` | 10 | Articles per news cycle |
| `PREFILTER_MAX` | 80 | Max articles sent to Groq |
| `SCHEDULE_HOURS` | `[8, 13, 18, 22]` | Daily news cycle hours (Riyadh TZ) |
| `DAILY_REPORT_HOUR` | 23 | Daily comprehensive report hour |

### News Source Categories

- `SAUDI_SOURCES` — 14 Saudi RSS feeds (sabq, spa, alriyadh, okaz, etc.)
- `ARABIC_SOURCES` — 7 general Arabic feeds (aljazeera, bbc arabic, cnn arabic, etc.)
- `TECH_SOURCES` — 7 tech feeds (reuters, theverge, techcrunch, wired, etc.)
- `AI_SOURCES` — 4 AI-focused feeds (openai, anthropic, deepmind, huggingface)
- `FINANCE_SOURCES` — 2 finance feeds (reuters business, ft)

Google News queries target Saudi economy/tech terms and general AI/tech topics.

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

# Local dev (needs wrangler.toml with valid database_id)
wrangler dev

# Deploy manually
CLOUDFLARE_API_TOKEN=xxx bash deploy.sh
```

### Deploying

**Python Bot**: Push to GitHub → Railway auto-deploys. No build step; Railway reads `Procfile` and `runtime.txt`.

**Cloudflare Worker**: Push changes to `cloudflare-worker/**` on `main` → GitHub Actions (`deploy-worker.yml`) deploys via `cloudflare/wrangler-action@v3`.

Required GitHub Secrets for Worker deploy:
- `CLOUDFLARE_API_TOKEN`
- `CLOUDFLARE_ACCOUNT_ID`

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

### Telegram Message Format

Each article is sent as two separate messages:
1. Full article: `format_full_article()` — HTML parse mode, `disable_web_page_preview=True`
2. Twitter card: `format_twitter_card()` + inline keyboard with Twitter intent URL

Messages are HTML-escaped via `escape_html()` before sending. Telegram HTML parse mode supports: `<b>`, `<i>`, `<a>`, `<code>`, `<pre>`.

Messages longer than 4000 chars are truncated with a note.

### Adding New RSS Sources

Edit `config.py`. Add the URL to the appropriate list (`SAUDI_SOURCES`, `TECH_SOURCES`, etc.) under the `RSS_SOURCES` dict. No code changes needed elsewhere.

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
| Cloudflare D1 | Worker database | Bound as `env.DB` |
| Cloudflare Rate Limiter | API rate limiting | Bound as `env.API_LIMITER` |
| Live worker URL | Web UI | `https://fahadai-news.aboamran2013.workers.dev/` |
| Custom domain | Web UI | `https://fahadai.news` |

---

## Known Constraints

- **No webhook**: Telegram bot uses long polling. Requires a persistent process (Railway worker dyno), not a serverless function.
- **No feedparser in Worker**: `worker.js` has its own XML parser (`parseXml`) because feedparser is Python-only.
- **Worker has no external state**: All Python bot state (news cache, scheduler) is in-process memory. Restarts clear the cache.
- **Google News redirect resolution**: Worker resolves `news.google.com` redirects via `HEAD` request in `resolveRedirect()`. Python bot does not resolve these.
- **iOS Twitter deep-link limitation**: The Twitter intent URL opens web Twitter on iOS rather than the app. Document this if reported as a bug — it's a known platform limitation.
