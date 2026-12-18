-- One-time fix for articles filed under "saudi" by the old categorize() pattern,
-- which matched "leap" inside "googleapis.com" in Google AI blog summaries.
-- Run once: wrangler d1 execute fahadai-news --remote --file=cloudflare-worker/migrations/2026-12-19-recategorize-google-ai.sql
UPDATE articles SET category = 'ai'
WHERE category = 'saudi' AND source = 'Google AI' AND summary LIKE '%googleapis%';
