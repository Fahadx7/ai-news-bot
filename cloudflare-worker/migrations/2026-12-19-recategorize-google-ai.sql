-- One-time fix for articles filed under "saudi" by the old categorize() pattern,
-- which matched "leap" inside "googleapis.com" in Google AI blog summaries.
-- Run once: wrangler d1 execute fahadai-news --remote --file=cloudflare-worker/migrations/2026-12-19-recategorize-google-ai.sql
UPDATE articles SET category = 'ai'
WHERE category = 'saudi' AND source = 'Google AI' AND summary LIKE '%googleapis%'
  -- keep any row whose own title is about Saudi Arabia (none on 2026-12-19; the stored
  -- region is not used, because the model marked plain Google posts as "SA")
  AND lower(title) NOT LIKE '%saudi%' AND lower(title) NOT LIKE '%humain%'
  AND lower(title) NOT LIKE '%aramco%' AND lower(title) NOT LIKE '%neom%'
  AND lower(title) NOT LIKE '%sdaia%' AND title NOT LIKE '%سعود%';
