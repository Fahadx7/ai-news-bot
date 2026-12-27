/**
 * fahadai.news — closed.
 *
 * Every path answers with the closed page and the schedule does nothing.
 * The full site stays untouched in worker.js; wrangler.toml says how to reopen it.
 */
const PAGE = `<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="robots" content="noindex">
<title>الموقع مغلق</title>
<style>
body { margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; background: #07070f; color: #f0f0ff; font-family: system-ui, sans-serif; }
</style>
</head>
<body><h1>الموقع مغلق</h1></body>
</html>`;

export default {
  async fetch() {
    return new Response(PAGE, {
      status: 410,
      headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" },
    });
  },
  async scheduled() {},
};
