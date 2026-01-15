#!/usr/bin/env python3
"""
ai_news_crawler.py

Focused AI news crawler (run-once mode):
 - Seeds: Hugging Face Blog, The Gradient, Synced Review, VentureBeat AI, Import AI (Substack), Hacker News (new)
 - Streams article pages and incrementally extracts visible text
 - Stops the run when cumulative saved words in data/ai_news/text >= TOTAL_WORD_LIMIT
 - Combines all collected text into final_output_{timestamp}.txt, removes individual .txt files, and writes final metadata JSON
 - Respects robots.txt and does polite delays

Usage:
python ai_news_crawler.py --total-words 1000
# Run once (test mode)
python3 ai_news_crawler.py --once
# Run as daemon with 2-minute interval
python3 ai_news_crawler.py --daemon --interval 2

Requirements:
  pip install requests feedparser
"""

import time
import json
import logging
import random
import re
import argparse
from pathlib import Path
from datetime import datetime
from typing import Optional, Tuple, Dict, Any, List
from urllib.parse import urlparse, urljoin
import requests
import feedparser
from html.parser import HTMLParser
import urllib.robotparser

# --------------------
# Config — use only these sources per your request
# --------------------
SEED_SITES = [
    ("Hugging Face Blog", "https://huggingface.co/blog/rss"),
    ("The Gradient", "https://thegradient.pub/feed/"),
    ("Synced Review", "https://syncedreview.com/feed/"),
    ("VentureBeat AI", "https://venturebeat.com/category/ai/feed/"),
    ("Import AI (Substack)", "https://importai.substack.com/feed"),
    ("Hacker News - new (API only)", "HN_NEW_FEED")
]

DATA_DIR = Path("data/ai_news")
META_DIR = DATA_DIR / "metadata"
TEXT_DIR = DATA_DIR / "text"
SEEN_FILE = DATA_DIR / "seen_ids.json"

LOG_FILE = Path("ai_crawler.log")

USER_AGENT = "ai-news-crawler/0.3"
REQUEST_TIMEOUT = 20

# cumulative cap across run (stop run once this many words have been collected)
TOTAL_WORD_LIMIT = 1000

# per-article hard cap (we will never extract more than this per article)
PER_ARTICLE_LIMIT = 1000

# polite rate limits
MIN_DELAY = 0.5
MAX_DELAY = 1.8

# how many items per RSS feed to consider each seed pass
RSS_MAX_ITEMS = 12

# Hacker News settings
HN_BASE = "https://hacker-news.firebaseio.com/v0"
HN_MAX_STORIES = 50  # how many 'new' HN ids to consider (we'll stop earlier if limit reached)

# --------------------
# Setup dirs + logging
# --------------------
DATA_DIR.mkdir(parents=True, exist_ok=True)
META_DIR.mkdir(parents=True, exist_ok=True)
TEXT_DIR.mkdir(parents=True, exist_ok=True)
if not SEEN_FILE.exists():
    try:
        SEEN_FILE.write_text(json.dumps({}, indent=2), encoding="utf-8")
    except Exception:
        with open(SEEN_FILE, "w", encoding="utf-8") as f:
            f.write("{}")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.FileHandler(LOG_FILE, encoding="utf-8"), logging.StreamHandler()]
)
logger = logging.getLogger("ai_crawler")

# --------------------
# HTML incremental visible text extractor
# --------------------
class StreamTextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self._skip_stack = []
        self.parts: List[str] = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in ("script", "style", "noscript"):
            self._skip_stack.append(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("script", "style", "noscript"):
            if self._skip_stack:
                self._skip_stack.pop()

    def handle_data(self, data):
        if not self._skip_stack and data and data.strip():
            self.parts.append(data.strip())

    def get_text(self) -> str:
        text = " ".join(self.parts)
        text = re.sub(r'\s+', ' ', text)
        return text.strip()

def stream_and_extract_text(url: str, dest_txt: Path, word_limit: int,
                            headers: Optional[Dict[str,str]] = None, timeout: int = REQUEST_TIMEOUT) -> Optional[Tuple[str,int]]:
    """
    Stream the given URL and incrementally extract visible text.
    Stop when word_limit words are collected. Save truncated text to dest_txt.
    Returns (text,word_count) or None.
    """
    headers = headers or {"User-Agent": USER_AGENT}
    try:
        resp = requests.get(url, headers=headers, stream=True, timeout=timeout)
        resp.raise_for_status()
    except Exception as e:
        logger.debug("Network error fetching %s: %s", url, e)
        return None

    extractor = StreamTextExtractor()
    try:
        for chunk in resp.iter_content(chunk_size=4096, decode_unicode=True):
            if not chunk:
                continue
            if not isinstance(chunk, str):
                try:
                    chunk = chunk.decode("utf-8", errors="ignore")
                except Exception:
                    chunk = str(chunk)
            try:
                extractor.feed(chunk)
            except Exception:
                # fallback: crude strip
                extractor.parts.append(re.sub(r'<[^>]+>', ' ', chunk))
            current = extractor.get_text()
            words = current.split()
            if len(words) >= word_limit:
                truncated = " ".join(words[:word_limit])
                try:
                    dest_txt.write_text(truncated, encoding="utf-8")
                except Exception as e:
                    logger.debug("Failed to write %s: %s", dest_txt, e)
                try:
                    resp.close()
                except Exception:
                    pass
                return (truncated, word_limit)
        # finished but didn't reach limit
        final = extractor.get_text()
        words = final.split()
        truncated = " ".join(words[:word_limit])
        try:
            dest_txt.write_text(truncated, encoding="utf-8")
        except Exception:
            pass
        try:
            resp.close()
        except Exception:
            pass
        return (truncated, min(len(words), word_limit))
    except Exception as e:
        try:
            resp.close()
        except Exception:
            pass
        logger.debug("Extractor error for %s: %s", url, e)
        return None

# --------------------
# robots.txt check (cached)
# --------------------
_robot_parsers: Dict[str, urllib.robotparser.RobotFileParser] = {}
def allowed_by_robots(url: str, user_agent: str = USER_AGENT) -> bool:
    parsed = urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    rp = _robot_parsers.get(base)
    if rp is None:
        rp = urllib.robotparser.RobotFileParser()
        robots_url = urljoin(base, "/robots.txt")
        try:
            rp.set_url(robots_url)
            rp.read()
        except Exception:
            rp = None
        _robot_parsers[base] = rp
    if rp is None:
        return True
    try:
        return rp.can_fetch(user_agent, url)
    except Exception:
        return True

# --------------------
# RSS + homepage helpers (limited items)
# --------------------
def fetch_rss_items(rss_url: str, max_items: int = RSS_MAX_ITEMS) -> List[Dict[str,Any]]:
    items = []
    try:
        resp = requests.get(rss_url, headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        feed = feedparser.parse(resp.content)
        for e in (feed.entries or [])[:max_items]:
            link = getattr(e, "link", None) or getattr(e, "id", None)
            title = getattr(e, "title", "")
            pub = getattr(e, "published", "") or getattr(e, "updated", "")
            items.append({"url": link, "title": title, "published": pub, "seed": rss_url})
    except Exception as e:
        logger.debug("RSS fetch error %s: %s", rss_url, e)
    return items

def scrape_links_from_homepage(home_url: str, max_links: int = 30) -> List[str]:
    links = []
    try:
        r = requests.get(home_url, headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT)
        r.raise_for_status()
        html = r.text
        found = re.findall(r'href=["\']([^"\']+)["\']', html)
        seen = set()
        base = home_url
        for href in found:
            if href.startswith("#") or href.startswith("mailto:") or href.lower().startswith("javascript:"):
                continue
            if not href.startswith("http"):
                href = urljoin(base, href)
            p = urlparse(href)
            if p.netloc and urlparse(home_url).netloc in p.netloc:
                # heuristics for article-like links
                if (re.search(r'/20\d{2}/', href) or '/article' in href or re.search(r'-[a-z0-9\-]{6,}', href)):
                    if href not in seen:
                        seen.add(href)
                        links.append(href)
            if len(links) >= max_links:
                break
    except Exception as e:
        logger.debug("Homepage scrape error %s: %s", home_url, e)
    return links

# --------------------
# Hacker News helper (new stories)
# --------------------
def fetch_hn_new_urls(limit: int = HN_MAX_STORIES) -> List[Dict[str,Any]]:
    try:
        url = f"{HN_BASE}/newstories.json"
        r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT)
        r.raise_for_status()
        ids = r.json()
        results = []
        for sid in (ids or [])[:limit]:
            it_url = f"{HN_BASE}/item/{sid}.json"
            ir = requests.get(it_url, headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT)
            if ir.status_code != 200:
                continue
            item = ir.json()
            link = item.get("url") or ""
            title = item.get("title") or ""
            if link:
                results.append({"url": link, "title": title, "seed": "hackernews"})
            else:
                # if no external link, we can include the HN 'text' if desired; skip for now
                continue
        return results
    except Exception as e:
        logger.debug("HN fetch error: %s", e)
        return []

# --------------------
# persistence helpers
# --------------------
def load_seen() -> Dict[str,Any]:
    try:
        return json.loads(SEEN_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}

def save_seen(seen: Dict[str,Any]):
    try:
        SEEN_FILE.write_text(json.dumps(seen, indent=2), encoding="utf-8")
    except Exception:
        try:
            with open(SEEN_FILE, "w", encoding="utf-8") as f:
                json.dump(seen, f, indent=2)
        except Exception:
            pass

def save_article_metadata(meta: Dict[str,Any]):
    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    slug = re.sub(r'[^A-Za-z0-9_\-]', '_', meta.get("id","noid"))[:80]
    out = META_DIR / f"article_{ts}_{slug}.json"
    try:
        out.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        logger.info("Saved metadata %s", out.name)
    except Exception as e:
        logger.debug("Failed to save metadata: %s", e)

def combine_and_finalize(target_total: int) -> Dict[str,Any]:
    """
    Combine text files in TEXT_DIR into a single final output until reaching target_total words (or all files).
    Remove the per-article txt files after combining.
    Returns metadata about final output.
    """
    txt_files = sorted(TEXT_DIR.glob("*.txt"), key=lambda p: p.stat().st_mtime)
    combined_parts: List[str] = []
    cumulative = 0
    used_files = []
    for p in txt_files:
        try:
            text = p.read_text(encoding="utf-8', errors='ignore'")
        except Exception:
            try:
                text = p.read_text(encoding="latin-1", errors='ignore')
            except Exception:
                text = ""
        words = text.split()
        if not words:
            # remove empty file
            try:
                p.unlink()
            except Exception:
                pass
            continue
        remaining = target_total - cumulative
        if remaining <= 0:
            break
        if len(words) <= remaining:
            combined_parts.append(" ".join(words))
            cumulative += len(words)
            used_files.append(str(p))
        else:
            combined_parts.append(" ".join(words[:remaining]))
            cumulative += remaining
            used_files.append(str(p))
            break

    final_text = "\n\n".join(combined_parts).strip()
    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    final_name = DATA_DIR / f"final_output_{ts}.txt"
    try:
        final_name.write_text(final_text, encoding="utf-8")
    except Exception as e:
        logger.warning("Failed to write final output: %s", e)

    # remove used files
    removed = []
    for f in used_files:
        try:
            Path(f).unlink()
            removed.append(f)
        except Exception:
            pass

    # final metadata
    meta = {
        "final_file": str(final_name),
        "created_at": datetime.utcnow().isoformat(),
        "total_words": cumulative,
        "used_files": used_files,
        "removed_files": removed
    }
    final_meta_path = DATA_DIR / f"final_output_{ts}.json"
    try:
        final_meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    except Exception:
        pass

    logger.info("Created final output %s (words=%d), removed %d files", final_name.name, cumulative, len(removed))
    return meta

# --------------------
# Crawl run (single-run behavior)
# --------------------
def crawl_once(total_word_limit: int = TOTAL_WORD_LIMIT):
    seen = load_seen()
    cumulative = 0

    # NOTE: We do NOT count existing files in text folder because:
    # 1. Those are leftovers waiting to be processed by the pipeline
    # 2. Each crawler run should fetch fresh content up to total_word_limit
    # 3. The pipeline will move processed files to archive
    
    logger.info("Starting crawl. Target: %d words", total_word_limit)

    # Build candidates iteratively from feeds & HN until we hit the limit
    # We'll loop over the seed sites repeatedly until total reached or seeds exhausted once.
    # Simpler: gather candidates once from RSS + HN and process them in order.
    candidates: List[Dict[str,Any]] = []

    for name, url in SEED_SITES:
        if url == "HN_NEW_FEED":
            hn_items = fetch_hn_new_urls(limit=HN_MAX_STORIES)
            for it in hn_items:
                candidates.append({"source_name": name, "seed": "hackernews", "url": it.get("url"), "title": it.get("title")})
            time.sleep(random.uniform(MIN_DELAY, MAX_DELAY))
            continue

        # treat as RSS feed
        items = fetch_rss_items(url, max_items=RSS_MAX_ITEMS)
        if items:
            for it in items:
                candidates.append({"source_name": name, "seed": url, "url": it.get("url"), "title": it.get("title")})
        else:
            # fallback: try scraping homepage for article-like links
            home_links = []
            try:
                home_links = scrape_links_from_homepage(url, max_links=20)
            except Exception:
                home_links = []
            for l in home_links:
                candidates.append({"source_name": name, "seed": url, "url": l, "title": ""})
        time.sleep(random.uniform(MIN_DELAY, MAX_DELAY))

    logger.info("Collected %d candidate URLs", len(candidates))

    # Process candidates in order until reaching total_word_limit
    for cand in candidates:
        if cumulative >= total_word_limit:
            logger.info("Reached total_word_limit (%d). Stopping main loop.", cumulative)
            break

        url = cand.get("url")
        if not url:
            continue
        uid = url
        if uid in seen:
            continue

        # robots check
        if not allowed_by_robots(url):
            logger.info("Blocked by robots.txt: %s", url)
            seen[uid] = {"skipped": "robots", "first_seen": datetime.utcnow().isoformat()}
            continue

        remaining = total_word_limit - cumulative
        if remaining <= 0:
            break
        per_item_limit = min(PER_ARTICLE_LIMIT, remaining)

        logger.info("Crawling: %s", url)

        safe_name = re.sub(r'[^A-Za-z0-9\-_\.]', '_', (cand.get("title") or url))[:80]
        txt_path = TEXT_DIR / f"{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}_{safe_name[:80]}.txt"

        result = stream_and_extract_text(url, txt_path, word_limit=per_item_limit, headers={"User-Agent": USER_AGENT})
        if result:
            text, wcount = result
            # If extraction returned 0 words, remove file
            if wcount == 0:
                try:
                    txt_path.unlink()
                except Exception:
                    pass
                seen[uid] = {"first_seen": datetime.utcnow().isoformat(), "word_count": 0, "failed": True}
                time.sleep(random.uniform(MIN_DELAY, MAX_DELAY))
                continue

            # save per-article metadata
            article_meta = {
                "id": uid,
                "url": url,
                "title": cand.get("title") or "",
                "seed": cand.get("seed"),
                "source_name": cand.get("source_name"),
                "fetched_at": datetime.utcnow().isoformat(),
                "word_count": wcount,
                "text_path": str(txt_path)
            }
            save_article_metadata(article_meta)
            cumulative += wcount
            seen[uid] = {"first_seen": datetime.utcnow().isoformat(), "word_count": wcount}
        else:
            logger.info("Failed to extract %s", url)
            seen[uid] = {"first_seen": datetime.utcnow().isoformat(), "failed": True}

        save_seen(seen)
        time.sleep(random.uniform(MIN_DELAY, MAX_DELAY))

    # when done (either exhausted candidates or reached total), combine and finalize
    final_meta = combine_and_finalize(target_total=total_word_limit)
    save_seen(seen)
    logger.info("Crawl complete. cumulative_words=%d. Final meta saved.", final_meta.get("total_words", 0))

def run_daemon(interval_min: int = 60, total_word_limit: int = TOTAL_WORD_LIMIT):
    """
    Run crawl_once repeatedly every `interval_min` minutes until stopped.
    Uses the same total_word_limit per run (stop condition inside crawl_once).
    """
    logger.info("Starting daemon mode: interval=%d minutes, per-run total_words=%s", interval_min, total_word_limit)
    try:
        while True:
            try:
                crawl_once(total_word_limit=total_word_limit)
            except Exception as e:
                logger.exception("Crawl run failed: %s", e)
            # sleep between runs
            time.sleep(interval_min * 60)
    except KeyboardInterrupt:
        logger.info("Daemon stopped by user (KeyboardInterrupt).")


# --------------------
# CLI
# --------------------
if __name__ == "__main__":
    p = argparse.ArgumentParser(description="AI News focused crawler - single-run or daemon mode")
    p.add_argument("--once", action="store_true", help="Run once (default behavior if no --daemon)")
    p.add_argument("--daemon", action="store_true", help="Run continuously as a daemon")
    p.add_argument("--interval", type=int, default=60, help="Minutes between daemon runs (default: 60)")
    p.add_argument("--total-words", type=int, default=TOTAL_WORD_LIMIT, help="Total words cap for each run (cumulative)")
    args = p.parse_args()

    # set the per-run total-word cap if provided
    if args.total_words and args.total_words > 0:
        TOTAL_WORD_LIMIT = args.total_words

    if args.daemon:
        # run continuously, sleeping `--interval` minutes between runs
        run_daemon(interval_min=args.interval, total_word_limit=TOTAL_WORD_LIMIT)
    else:
        # default: run once (explicit --once or no args)
        crawl_once(total_word_limit=TOTAL_WORD_LIMIT)

