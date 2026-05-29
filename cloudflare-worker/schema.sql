-- schema.sql — Cloudflare D1 schema + seed data for fahadai-news
-- تشغيل: wrangler d1 execute fahadai-news --file=cloudflare-worker/schema.sql --remote

-- ─── جدول المقالات ──────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS articles (
  id                INTEGER PRIMARY KEY AUTOINCREMENT,
  guid_hash         TEXT UNIQUE NOT NULL,
  source            TEXT,
  source_url        TEXT,
  url               TEXT,
  title             TEXT,
  translated_title  TEXT,
  summary           TEXT,
  translated_summary TEXT,
  tweet_text        TEXT,
  image_url         TEXT,
  video_url         TEXT,
  media_type        TEXT DEFAULT 'article',
  category          TEXT DEFAULT 'ai',
  region            TEXT,
  company           TEXT,
  hashtags          TEXT,
  importance        INTEGER DEFAULT 5,
  published_at      INTEGER,
  created_at        INTEGER DEFAULT (unixepoch()),
  views             INTEGER DEFAULT 0,
  shares            INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_articles_published  ON articles(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_category   ON articles(category);
CREATE INDEX IF NOT EXISTS idx_articles_importance ON articles(importance DESC);
CREATE INDEX IF NOT EXISTS idx_articles_created    ON articles(created_at DESC);

-- ─── FTS5 للبحث النصي ────────────────────────────────────────────────────────
CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
  title, translated_title, summary, translated_summary,
  content=articles, content_rowid=id
);

CREATE TRIGGER IF NOT EXISTS articles_ai AFTER INSERT ON articles BEGIN
  INSERT INTO articles_fts(rowid, title, translated_title, summary, translated_summary)
  VALUES (new.id, new.title, new.translated_title, new.summary, new.translated_summary);
END;

CREATE TRIGGER IF NOT EXISTS articles_ad AFTER DELETE ON articles BEGIN
  INSERT INTO articles_fts(articles_fts, rowid, title, translated_title, summary, translated_summary)
  VALUES ('delete', old.id, old.title, old.translated_title, old.summary, old.translated_summary);
END;

CREATE TRIGGER IF NOT EXISTS articles_au AFTER UPDATE ON articles BEGIN
  INSERT INTO articles_fts(articles_fts, rowid, title, translated_title, summary, translated_summary)
  VALUES ('delete', old.id, old.title, old.translated_title, old.summary, old.translated_summary);
  INSERT INTO articles_fts(rowid, title, translated_title, summary, translated_summary)
  VALUES (new.id, new.title, new.translated_title, new.summary, new.translated_summary);
END;

-- ─── جدول المصادر (feeds) ────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS feeds (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  name           TEXT NOT NULL,
  url            TEXT NOT NULL UNIQUE,
  category       TEXT DEFAULT 'ai',
  region         TEXT DEFAULT 'Global',
  priority       INTEGER DEFAULT 5,
  etag           TEXT,
  last_modified  TEXT,
  last_fetched_at INTEGER,
  last_success_at INTEGER,
  error_count    INTEGER DEFAULT 0,
  active         INTEGER DEFAULT 1
);

-- ─── Seed: مصادر RSS النشطة ──────────────────────────────────────────────────
-- 🇸🇦 سعودية
INSERT OR IGNORE INTO feeds (name, url, category, region, priority) VALUES
  ('سبق',          'https://sabq.org/feed',                                         'saudi', 'SA', 9),
  ('SPA عام',       'https://www.spa.gov.sa/RssFeeds.php?cat=1&l=ar',               'saudi', 'SA', 9),
  ('SPA اقتصاد',    'https://www.spa.gov.sa/RssFeeds.php?cat=4&l=ar',               'saudi', 'SA', 8),
  ('الرياض',        'https://www.alriyadh.com/file/rss/saudi.xml',                   'saudi', 'SA', 7),
  ('عكاظ',          'https://www.okaz.com.sa/rss',                                   'saudi', 'SA', 7),
  ('اليوم',         'https://www.alyaum.com/rss',                                    'saudi', 'SA', 7),
  ('الجزيرة SA',    'https://www.al-jazirah.com/rss/local.xml',                      'saudi', 'SA', 7),
  ('الاقتصادية',    'https://www.aleqt.com/rss/economy.xml',                         'saudi', 'SA', 8),
  ('أرقام',         'https://www.argaam.com/ar/rss/main',                            'saudi', 'SA', 8),
  ('مكة',           'https://www.makkahnewspaper.com/rss/saudi-arabia',              'saudi', 'SA', 6),
  ('الوطن SA',      'https://www.alwatan.com.sa/rss',                                'saudi', 'SA', 6),
  ('المدينة',       'https://www.al-madina.com/rss/saudi.xml',                       'saudi', 'SA', 6),
  ('الشرق الأوسط',  'https://aawsat.com/feed',                                       'saudi', 'SA', 8),
  ('العربية SA',    'https://www.alarabiya.net/.mrss/ar/saudi-today.xml',            'saudi', 'SA', 8);

-- 🌍 عربية عامة
INSERT OR IGNORE INTO feeds (name, url, category, region, priority) VALUES
  ('الجزيرة',       'https://www.aljazeera.net/aljazeerarss/a7c186be-1baa-4bd4-9d80-a84db769f779/73d0e1b4-532f-45ef-b135-bfdff8b8cab9', 'global', 'MENA', 8),
  ('CNN عربي',      'https://arabic.cnn.com/api/v1/rss/middle_east/rss.xml',         'global', 'MENA', 7),
  ('BBC عربي',      'https://www.bbc.com/arabic/index.xml',                          'global', 'MENA', 8),
  ('العربية',       'https://www.alarabiya.net/.mrss/ar.xml',                        'global', 'MENA', 8),
  ('سكاي نيوز عربي','https://www.skynewsarabia.com/web/rss/97.xml',                 'global', 'MENA', 7),
  ('فرانس 24 عربي', 'https://www.france24.com/ar/rss',                              'global', 'MENA', 6),
  ('DW عربي',       'https://www.dw.com/ar/rss/all-rss/s-9119',                     'global', 'MENA', 6);

-- 💻 تقنية إنجليزية
INSERT OR IGNORE INTO feeds (name, url, category, region, priority) VALUES
  ('Reuters Tech',   'https://feeds.reuters.com/reuters/technologyNews',             'ai',  'Global', 8),
  ('The Verge',      'https://www.theverge.com/rss/index.xml',                       'ai',  'US',     8),
  ('TechCrunch',     'https://techcrunch.com/feed/',                                 'ai',  'US',     8),
  ('Ars Technica',   'https://feeds.arstechnica.com/arstechnica/index',              'ai',  'US',     7),
  ('Wired',          'https://www.wired.com/feed/rss',                               'ai',  'US',     7),
  ('VentureBeat',    'https://venturebeat.com/feed/',                                'ai',  'US',     7),
  ('Engadget',       'https://www.engadget.com/rss.xml',                             'ai',  'US',     6);

-- 🤖 AI متخصصة
INSERT OR IGNORE INTO feeds (name, url, category, region, priority) VALUES
  ('OpenAI Blog',    'https://openai.com/blog/rss/',                                 'ai',  'US',     9),
  ('Anthropic',      'https://www.anthropic.com/news/rss',                           'ai',  'US',     9),
  ('DeepMind',       'https://deepmind.google/blog/rss.xml',                         'ai',  'Global', 8),
  ('HuggingFace',    'https://huggingface.co/blog/feed.xml',                         'ai',  'Global', 8);

-- 📊 اقتصاد
INSERT OR IGNORE INTO feeds (name, url, category, region, priority) VALUES
  ('Reuters Business','https://feeds.reuters.com/reuters/businessNews',             'economy', 'Global', 7),
  ('FT',             'https://www.ft.com/rss/home',                                 'economy', 'Global', 7);

-- ─── جدول الأحداث التاريخية ──────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS historical_events (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  event_date    TEXT NOT NULL,
  event_year    INTEGER,
  title_ar      TEXT NOT NULL,
  description_ar TEXT,
  image_url     TEXT,
  category      TEXT DEFAULT 'historical',
  source_url    TEXT
);

CREATE INDEX IF NOT EXISTS idx_hist_date ON historical_events(event_date);
