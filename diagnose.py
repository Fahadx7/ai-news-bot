#!/usr/bin/env python3
"""
diagnose.py — سكربت تشخيص شامل لـ AI News Bot
يفحص: Python Bot + Cloudflare Worker + RSS + Groq + إعدادات

تشغيل:
    python diagnose.py              # فحص كامل (يحتاج شبكة)
    python diagnose.py --static     # فحص ثابت بدون شبكة
"""

import argparse
import ast
import hashlib
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

RESET  = "\033[0m"
RED    = "\033[91m"
GREEN  = "\033[92m"
YELLOW = "\033[93m"
CYAN   = "\033[96m"
BOLD   = "\033[1m"

def ok(msg):    print(f"  {GREEN}✅ {msg}{RESET}")
def fail(msg):  print(f"  {RED}❌ {msg}{RESET}")
def warn(msg):  print(f"  {YELLOW}⚠️  {msg}{RESET}")
def info(msg):  print(f"  {CYAN}ℹ️  {msg}{RESET}")
def header(msg):print(f"\n{BOLD}{'━'*55}\n  {msg}\n{'━'*55}{RESET}")

issues = []    # (severity, description)
def record(severity, msg):
    issues.append((severity, msg))

# ═══════════════════════════════════════════
# 1. فحص المتغيرات البيئية
# ═══════════════════════════════════════════
def check_env():
    header("1. المتغيرات البيئية")
    groq  = os.getenv("GROQ_API_KEY", "").strip()
    tbot  = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    tchat = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    if groq:
        if groq.startswith("gsk_") and len(groq) > 20:
            ok(f"GROQ_API_KEY  ({groq[:10]}…)")
        else:
            warn(f"GROQ_API_KEY موجود لكن شكله غريب: {groq[:12]}…")
            record("warn", "GROQ_API_KEY: صيغة غير متوقعة")
    else:
        fail("GROQ_API_KEY  مفقود")
        record("critical", "GROQ_API_KEY مطلوب للـ Python Bot و Cloudflare Worker")

    if tbot:
        ok(f"TELEGRAM_BOT_TOKEN  ({tbot[:10]}…)")
    else:
        fail("TELEGRAM_BOT_TOKEN  مفقود")
        record("critical", "TELEGRAM_BOT_TOKEN مطلوب لإرسال الأخبار")

    if tchat:
        ok(f"TELEGRAM_CHAT_ID  ({tchat})")
    else:
        fail("TELEGRAM_CHAT_ID  مفقود")
        record("critical", "TELEGRAM_CHAT_ID مطلوب لتحديد القناة")

# ═══════════════════════════════════════════
# 2. فحص التبعيات Python
# ═══════════════════════════════════════════
def check_deps():
    header("2. تبعيات Python")
    deps = {
        "requests":     "HTTP client",
        "feedparser":   "RSS parser — حاسم",
        "apscheduler":  "Job scheduler",
    }
    for pkg, desc in deps.items():
        try:
            mod = __import__(pkg)
            ver = getattr(mod, "__version__", "?")
            ok(f"{pkg}=={ver}  ({desc})")
        except ImportError:
            fail(f"{pkg} غير مثبت  ({desc})")
            record("critical", f"pip install {pkg}")

# ═══════════════════════════════════════════
# 3. فحص feedparser — تحليل XML محلي
# ═══════════════════════════════════════════
def check_feedparser_local():
    header("3. feedparser — تحليل XML محلي")
    try:
        import feedparser
        sample_rss = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Test Feed</title>
    <item>
      <title>خبر اختبار سعودي — رؤية 2030</title>
      <link>https://example.com/article/1</link>
      <description>هذا ملخص تجريبي للخبر.</description>
      <pubDate>Thu, 29 May 2026 10:00:00 +0300</pubDate>
    </item>
    <item>
      <title>AI Breakthrough: GPT-5 Released</title>
      <link>https://example.com/article/2</link>
      <description>OpenAI releases GPT-5 model.</description>
    </item>
  </channel>
</rss>"""
        feed = feedparser.parse(sample_rss)
        if len(feed.entries) == 2:
            ok(f"feedparser يحلل RSS صحيح ({len(feed.entries)} مقالات)")
        else:
            fail(f"feedparser أعاد {len(feed.entries)} مقالة (المتوقع: 2)")
            record("error", "feedparser لا يحلل RSS بشكل صحيح")

        # اختبار CDATA
        cdata_rss = """<rss><channel>
          <item><title><![CDATA[عنوان <b>غني</b>]]></title>
          <link>https://example.com/3</link></item>
        </channel></rss>"""
        feed2 = feedparser.parse(cdata_rss)
        if feed2.entries:
            ok("feedparser يدعم CDATA")
        else:
            warn("feedparser لم يقرأ CDATA")

    except ImportError:
        fail("feedparser غير مثبت — لا يمكن فحصه")

# ═══════════════════════════════════════════
# 4. فحص منطق Python Bot (static)
# ═══════════════════════════════════════════
def check_python_bot_logic():
    header("4. منطق Python Bot — فحص ثابت")
    base = os.path.dirname(os.path.abspath(__file__))

    required_files = ["main.py","config.py","groq_client.py",
                      "news_fetcher.py","telegram_sender.py","telegram_bot.py"]
    for f in required_files:
        path = os.path.join(base, f)
        if os.path.exists(path):
            ok(f"موجود: {f}")
        else:
            fail(f"مفقود: {f}")
            record("critical", f"ملف مفقود: {f}")

    # فحص groq fallback models
    config_path = os.path.join(base, "config.py")
    if os.path.exists(config_path):
        with open(config_path) as f:
            content = f.read()
        if "openai/gpt-oss-120b" in content:
            warn("config.py: النموذج 'openai/gpt-oss-120b' غير معروف في Groq")
            info("  → النماذج الصحيحة: llama-3.3-70b-versatile, llama-3.1-8b-instant, mixtral-8x7b-32768")
            record("warn", "Groq fallback model قد يكون خاطئاً: openai/gpt-oss-120b")
        if "llama-3.3-70b-versatile" in content:
            ok("النموذج الأساسي: llama-3.3-70b-versatile")

    # فحص news_fetcher — هل feedparser=None يكسر الجلب؟
    fetcher_path = os.path.join(base, "news_fetcher.py")
    if os.path.exists(fetcher_path):
        with open(fetcher_path) as f:
            content = f.read()
        if "if feedparser is None:\n        return []" in content:
            ok("news_fetcher: fallback عند غياب feedparser موجود")
        if "except Exception:\n            if attempt >= SOURCE_RETRIES:\n                return []" in content:
            ok("news_fetcher: الأخطاء تُبتلع بدون إيقاف الـ scheduler")

    # فحص CACHE_TTL في telegram_bot
    bot_path = os.path.join(base, "telegram_bot.py")
    if os.path.exists(bot_path):
        with open(bot_path) as f:
            content = f.read()
        m = re.search(r"CACHE_TTL\s*=\s*(\d+)", content)
        if m:
            ttl = int(m.group(1))
            ok(f"CACHE_TTL = {ttl}s ({ttl//60} دقيقة)")
            if ttl < 300:
                warn("CACHE_TTL قصير جداً — قد يسبب استدعاءات Groq متكررة")

# ═══════════════════════════════════════════
# 5. فحص Cloudflare Worker — تحليل ثابت
# ═══════════════════════════════════════════
def check_worker_static():
    header("5. Cloudflare Worker — فحص ثابت")
    base = os.path.dirname(os.path.abspath(__file__))
    worker_path = os.path.join(base, "cloudflare-worker", "worker.js")
    toml_path   = os.path.join(base, "cloudflare-worker", "wrangler.toml")
    schema_path = os.path.join(base, "cloudflare-worker", "schema.sql")

    if not os.path.exists(worker_path):
        fail("worker.js مفقود!")
        record("critical", "cloudflare-worker/worker.js مفقود")
        return

    with open(worker_path) as f:
        worker = f.read()

    # ─── GROQ_MODELS في Worker ───
    m = re.search(r'const GROQ_MODELS\s*=\s*\[([^\]]+)\]', worker)
    if m:
        models_str = m.group(1)
        models = re.findall(r'"([^"]+)"', models_str)
        if models:
            ok(f"Worker GROQ_MODELS: {models}")
            if len(models) == 1:
                warn("Worker: نموذج Groq واحد فقط — لا fallback")
                info("  → اضف: 'llama-3.3-70b-versatile', 'mixtral-8x7b-32768'")
                record("warn", "Worker: GROQ_MODELS يحتوي نموذجاً واحداً بدون fallback")

    # ─── feeds table check ───
    if "SELECT" in worker and "FROM feeds" in worker:
        ok("Worker يقرأ من جدول feeds")
    if "WHERE active = 1" in worker:
        ok("Worker يفلتر على active=1")

    # ─── schema.sql ───
    if os.path.exists(schema_path):
        ok("schema.sql موجود")
        with open(schema_path) as f:
            schema = f.read()
        if "INSERT INTO feeds" in schema or "feeds" in schema.lower():
            ok("schema.sql يحتوي على بيانات feeds أولية")
        else:
            warn("schema.sql موجود لكن لا يحتوي على INSERT للـ feeds")
            record("critical", "جدول feeds فارغ — pipeline لن يجلب أي أخبار")
    else:
        fail("schema.sql مفقود — جدول feeds لا يوجد seed data!")
        record("critical", "schema.sql مفقود: D1 feeds table فارغ → pipeline لا يجلب أي شيء")
        info("  → أنشئ cloudflare-worker/schema.sql يحتوي CREATE TABLE + INSERT للـ feeds")

    # ─── cron trigger ───
    if os.path.exists(toml_path):
        with open(toml_path) as f:
            toml = f.read()
        if '*/15' in toml:
            ok("wrangler.toml: cron كل 15 دقيقة")
        if 'DB' in toml:
            ok("wrangler.toml: D1 binding 'DB' موجود")
        if 'API_LIMITER' in toml:
            ok("wrangler.toml: Rate limiter موجود")

    # ─── GROQ_API_KEY في Worker env ───
    if "env.GROQ_API_KEY" in worker:
        ok("Worker يستخدم env.GROQ_API_KEY (Worker Secret)")
        warn("تأكد أن GROQ_API_KEY مضبوط كـ Cloudflare Worker Secret:")
        info("  wrangler secret put GROQ_API_KEY --name fahadai-news")
        record("critical", "تأكد من: wrangler secret put GROQ_API_KEY")

    # ─── pipeline logic ───
    if "if (!feeds.length) return stats;" in worker:
        warn("Worker: إذا كان feeds فارغاً، pipeline يرجع بدون فعل شيء")
        info("  → السبب الرئيسي لعدم ظهور أخبار في الموقع!")
        record("critical", "runPipeline: يرجع فارغاً إذا لم تكن هناك feeds في D1")

    # ─── toTranslate limit ───
    m = re.search(r'toTranslate\.length >= (\d+)', worker)
    if m:
        limit = int(m.group(1))
        if limit <= 6:
            warn(f"Worker: يترجم أقصى {limit} مقالات لكل pipeline run (محدود)")
            info("  → قد يكون بطيئاً جداً في ملء DB")
            record("warn", f"Worker pipeline: يترجم {limit} مقالات فقط/run")

    # ─── CORS ───
    if "fahadai.news" in worker:
        ok("CORS: fahadai.news مضاف")

# ═══════════════════════════════════════════
# 6. اختبار RSS (يحتاج شبكة)
# ═══════════════════════════════════════════
def check_rss_live():
    header("6. اختبار مصادر RSS — مباشر")
    try:
        import requests
        import feedparser
    except ImportError:
        fail("requests أو feedparser غير مثبت")
        return

    from config import RSS_SOURCES

    def test_feed(url, cat):
        try:
            r = requests.get(url, timeout=15,
                             headers={"User-Agent": "Mozilla/5.0 (NewsBot)"})
            if r.status_code != 200:
                return (url, cat, False, f"HTTP {r.status_code}", 0)
            feed = feedparser.parse(r.content)
            count = len(feed.entries)
            if count == 0:
                return (url, cat, False, "0 entries", 0)
            return (url, cat, True, "OK", count)
        except Exception as e:
            return (url, cat, False, str(e)[:60], 0)

    tasks = []
    for cat, urls in RSS_SOURCES.items():
        for url in urls:
            tasks.append((url, cat))

    total = len(tasks)
    success = 0
    failed_sources = []

    print(f"  جاري فحص {total} مصدر بالتوازي...")
    with ThreadPoolExecutor(max_workers=12) as ex:
        futures = {ex.submit(test_feed, u, c): (u, c) for u, c in tasks}
        for fut in as_completed(futures):
            url, cat, ok_flag, msg, count = fut.result()
            short = url.replace("https://","").replace("http://","")[:55]
            if ok_flag:
                success += 1
                ok(f"[{cat:8}] {short} ({count} مقالة)")
            else:
                fail(f"[{cat:8}] {short} → {msg}")
                failed_sources.append((cat, url, msg))

    pct = success / total * 100 if total else 0
    print(f"\n  النتيجة: {success}/{total} ({pct:.0f}%) مصدر يعمل")
    if pct < 50:
        record("critical", f"أقل من 50% من مصادر RSS تعمل ({success}/{total})")
    elif pct < 80:
        record("warn", f"بعض مصادر RSS معطلة ({total-success}/{total})")
    else:
        ok(f"معظم مصادر RSS تعمل ✅")

    if failed_sources:
        print(f"\n  {YELLOW}المصادر المعطلة:{RESET}")
        for cat, url, msg in failed_sources[:10]:
            print(f"    [{cat}] {url[:60]} → {msg}")

# ═══════════════════════════════════════════
# 7. اختبار Groq API (يحتاج مفتاح + شبكة)
# ═══════════════════════════════════════════
def check_groq_api():
    header("7. Groq API — فحص مباشر")
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if not groq_key:
        warn("GROQ_API_KEY غير موجود — تخطي فحص Groq")
        return

    try:
        import requests
    except ImportError:
        fail("requests غير مثبت")
        return

    models = [
        "llama-3.3-70b-versatile",
        "llama-3.1-8b-instant",
        "openai/gpt-oss-120b",   # قد يكون خاطئاً
    ]
    for model in models:
        try:
            r = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {groq_key}",
                         "Content-Type": "application/json"},
                json={"model": model,
                      "messages": [{"role": "user", "content": "ping"}],
                      "max_tokens": 5},
                timeout=10
            )
            if r.status_code == 200:
                ok(f"Groq: {model} ✅")
            elif r.status_code == 404:
                fail(f"Groq: {model} — 404 النموذج غير موجود!")
                record("error", f"Groq model غير موجود: {model}")
            elif r.status_code == 401:
                fail(f"Groq: {model} — 401 مفتاح API خاطئ!")
                record("critical", "GROQ_API_KEY خاطئ")
                break
            elif r.status_code == 429:
                warn(f"Groq: {model} — 429 rate limited")
            else:
                warn(f"Groq: {model} — HTTP {r.status_code}")
        except Exception as e:
            fail(f"Groq: {model} — {e}")

# ═══════════════════════════════════════════
# 8. فحص pipeline Worker محلياً (Node.js)
# ═══════════════════════════════════════════
def check_worker_js_syntax():
    header("8. Worker JS — فحص syntax")
    import subprocess
    worker_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "cloudflare-worker", "worker.js")
    node = None
    for p in ["/opt/node22/bin/node", "node"]:
        try:
            r = subprocess.run([p, "--version"], capture_output=True, timeout=5)
            if r.returncode == 0:
                node = p
                break
        except Exception:
            pass

    if not node:
        warn("Node.js غير متاح — تخطي فحص Worker JS syntax")
        return

    ver = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
    ok(f"Node.js {ver}")

    result = subprocess.run(
        [node, "--check", worker_path],
        capture_output=True, text=True, timeout=15
    )
    if result.returncode == 0:
        ok("worker.js: لا أخطاء syntax")
    else:
        fail(f"worker.js: خطأ syntax!\n{result.stderr[:500]}")
        record("critical", f"worker.js: خطأ syntax: {result.stderr[:200]}")

# ═══════════════════════════════════════════
# 9. فحص Worker API الحي
# ═══════════════════════════════════════════
def check_worker_live():
    header("9. Cloudflare Worker — فحص مباشر")
    try:
        import requests
    except ImportError:
        fail("requests غير مثبت")
        return

    base_url = "https://fahadai-news.aboamran2013.workers.dev"
    endpoints = [
        ("/api/ping",  "GET"),
        ("/api/debug", "GET"),
        ("/api/stats", "GET"),
        ("/api/news?limit=3", "GET"),
        ("/api/trending", "GET"),
    ]

    for path, method in endpoints:
        url = base_url + path
        try:
            r = requests.request(method, url, timeout=15,
                                 headers={"User-Agent": "Mozilla/5.0 (DiagBot/1.0)"})
            if r.status_code == 200:
                data = r.json()
                if path == "/api/debug":
                    count = data.get("article_count", "?")
                    feeds = data.get("active_feeds", "?")
                    ok(f"{path} → articles={count}, feeds={feeds}")
                    if count == 0 or count == "?":
                        fail("D1 articles table فارغ! — لا أخبار في قاعدة البيانات")
                        record("critical", "D1 articles فارغ — pipeline لم يُدخل أي بيانات بعد")
                    if feeds == 0 or feeds == "?":
                        fail("D1 feeds table فارغ! — لا مصادر → لا جلب")
                        record("critical", "D1 feeds فارغ — أضف feeds في D1 ثم أعد تشغيل pipeline")
                elif path.startswith("/api/news"):
                    arts = data.get("articles", [])
                    ok(f"{path} → {len(arts)} مقالة")
                    if len(arts) == 0:
                        fail("API يرجع 0 مقالات — DB فارغة أو pipeline لم يعمل")
                        record("critical", "API /api/news يرجع 0 مقالات")
                else:
                    ok(f"{path} → {str(data)[:80]}")
            else:
                fail(f"{path} → HTTP {r.status_code}")
                if r.status_code == 429:
                    record("warn", f"Rate limited على {path}")
                elif r.status_code >= 500:
                    record("error", f"Worker error على {path}: HTTP {r.status_code}")
        except Exception as e:
            warn(f"{path} → {str(e)[:60]} (شبكة محجوبة؟)")

# ═══════════════════════════════════════════
# ملخص نهائي
# ═══════════════════════════════════════════
def print_summary():
    header("🔍 ملخص التشخيص")
    if not issues:
        ok("لا مشاكل مكتشفة!")
        return

    critical = [(s,m) for s,m in issues if s == "critical"]
    errors   = [(s,m) for s,m in issues if s == "error"]
    warnings = [(s,m) for s,m in issues if s == "warn"]

    if critical:
        print(f"\n  {RED}{BOLD}🔴 حرج ({len(critical)}):{RESET}")
        for _, m in critical:
            print(f"     • {m}")
    if errors:
        print(f"\n  {YELLOW}{BOLD}🟠 أخطاء ({len(errors)}):{RESET}")
        for _, m in errors:
            print(f"     • {m}")
    if warnings:
        print(f"\n  {CYAN}{BOLD}🟡 تحذيرات ({len(warnings)}):{RESET}")
        for _, m in warnings:
            print(f"     • {m}")

    print(f"\n  {BOLD}الإجمالي: {len(critical)} حرج | {len(errors)} خطأ | {len(warnings)} تحذير{RESET}")

# ═══════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════
def main():
    parser = argparse.ArgumentParser(description="AI News Bot Diagnostics")
    parser.add_argument("--static", action="store_true",
                        help="فحص ثابت فقط (بدون طلبات شبكة)")
    parser.add_argument("--no-groq", action="store_true", help="تخطي فحص Groq")
    args = parser.parse_args()

    print(f"\n{BOLD}{'═'*55}")
    print("  AI News Bot — سكربت التشخيص الشامل")
    print(f"{'═'*55}{RESET}")

    check_env()
    check_deps()
    check_feedparser_local()
    check_python_bot_logic()
    check_worker_static()
    check_worker_js_syntax()

    if not args.static:
        check_rss_live()
        if not args.no_groq:
            check_groq_api()
        check_worker_live()
    else:
        info("وضع --static: تخطي فحوصات الشبكة")

    print_summary()
    print()

if __name__ == "__main__":
    main()
