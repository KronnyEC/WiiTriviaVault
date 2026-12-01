# eBay vintage print ad collector — uses the official Browse API (not page scraping)
# Docs: https://developer.ebay.com/api-docs/buy/browse/resources/item_summary/methods/search
# Needs TV_EBAY_CLIENT_ID / TV_EBAY_CLIENT_SECRET (see config.py).
#
#   python -m scrapers.ebay_ads                       # crawl every listing-date range not yet covered
#   python -m scrapers.ebay_ads --start 2026-11-30T00:00 --end 2026-11-30T01:00   # one explicit range
#   python -m scrapers.ebay_ads --sample 20           # local sample per decade, no database
#
# The same crawl does the backfill and the daily update. The first run walks every active
# listing (several days: the Browse API allows ~5,000 calls/day, and progress is saved per
# window so the next run carries on); after that each run only covers listings started since
# the last one, plus a day of overlap for listings eBay indexes late.
#
# Coverage: q="print ad" in eBay's Advertising category. A query returns at most 10,000 results,
# so the listing-start-date range is split into windows small enough to page through completely.
# Newest windows go first: auctions end within days, while old fixed-price listings stay up.
#
# Duplicates:
#   - every listing id is stored in ebay_listings once and skipped on later crawls
#   - relists: a new listing whose seller already has an ad with a matching thumbnail fingerprint
#     (256-bit dHash within DUP_DISTANCE bits) is linked to that ad, and no new image is downloaded.
#     Titles alone aren't trusted: sellers reuse generic titles for different ads.
#
# Listings disappear once they end, so full-size images are downloaded immediately rather than
# hot-linked. OCR is a separate pass: python -m ocr.images

import argparse
import base64
import io
import json
import os
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import requests
from config import EBAY_CLIENT_ID, EBAY_CLIENT_SECRET, ADS_IMAGE_DIR, DATA_DIR, ad_image

TOKEN_URL  = "https://api.ebay.com/identity/v1/oauth2/token"
SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
PAGE_SIZE  = 200      # API maximum
MAX_OFFSET = 10000    # API caps offset + limit at 10,000 per query

QUERY       = "print ad"
CATEGORY_ID = "34"                 # Collectibles > Advertising
WINDOW_MAX  = 9500                 # split date windows with more results than this
CRAWL_START = datetime(2000, 1, 1, tzinfo=timezone.utc)   # oldest active listings start ~2009
CHUNK       = timedelta(days=30)   # progress is saved after each chunk
OVERLAP     = timedelta(days=1)    # re-check the most recent day for late-indexed listings
DUP_DISTANCE = 16                  # same ad re-saved: <= 14 bits apart; different ads from one template: >= 32
THREADS     = 8                    # parallel image downloads

# One query per decade (sample mode only)
SAMPLE_QUERIES = [f"{decade}s print ad" for decade in range(1900, 2000, 10)]
SAMPLE_DIR = os.path.join(DATA_DIR, "ads_sample")

# Exact year: 1850-2009, not glued to other digits and not a decade ("1920s", "1920's")
YEAR_RE = re.compile(r"(?<!\d)(18[5-9]\d|19\d\d|200\d)(?!\d|['’]?s\b)", re.I)
# Decade: "1920s", "1920's" (straight or curly apostrophe), "c1900s", "1890s-1910s"
DECADE_RE = re.compile(r"(?<!\d)(18[5-9]0|19\d0|2000)['’]?s\b", re.I)
# Two-digit decade, assumed 1900s: "'60s", "60's", "mid 60s", "late-70s"
SHORT_DECADE_RE = re.compile(r"(?:\B['‘’]|\b(?:early|mid|late)[\s-]*)([1-9]0)['’]?s\b|\b([1-9]0)['’]s\b", re.I)

_token = None
_token_expires = 0


class QuotaExceeded(Exception):
    pass


def get_token():
    """Application access token (client credentials grant), cached until near expiry."""
    global _token, _token_expires
    if _token and time.time() < _token_expires - 60:
        return _token
    if not EBAY_CLIENT_ID or not EBAY_CLIENT_SECRET:
        raise RuntimeError("Set TV_EBAY_CLIENT_ID and TV_EBAY_CLIENT_SECRET")
    creds = base64.b64encode(f"{EBAY_CLIENT_ID}:{EBAY_CLIENT_SECRET}".encode()).decode()
    r = requests.post(TOKEN_URL, headers={
        "Authorization": f"Basic {creds}",
        "Content-Type": "application/x-www-form-urlencoded",
    }, data={
        "grant_type": "client_credentials",
        "scope": "https://api.ebay.com/oauth/api_scope",
    }, timeout=60)
    r.raise_for_status()
    body = r.json()
    _token = body["access_token"]
    _token_expires = time.time() + body["expires_in"]
    return _token


def api_search(params):
    """One Browse API search call, retrying network errors and 5xx. Raises QuotaExceeded on 429."""
    error = None
    for attempt in range(4):
        try:
            r = requests.get(SEARCH_URL, headers={
                "Authorization": f"Bearer {get_token()}",
                "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
            }, params=params, timeout=60)
        except requests.RequestException as e:
            error = e
        else:
            if r.status_code == 429:
                raise QuotaExceeded(r.text[:200])
            if r.status_code < 500:
                r.raise_for_status()
                return r.json()
            error = f"HTTP {r.status_code}"
        time.sleep(5 * 2 ** attempt)
    raise RuntimeError(f"eBay search failed after retries: {error}")


def search(query, offset=0, limit=PAGE_SIZE):
    return api_search({"q": query, "limit": limit, "offset": offset})


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def search_window(start, end, offset=0, limit=PAGE_SIZE):
    """Listings that started between start and end (inclusive)."""
    return api_search({"q": QUERY, "category_ids": CATEGORY_ID, "limit": limit, "offset": offset,
                       "filter": f"itemStartDate:[{iso(start)}..{iso(end)}]"})


def image_url(url, size):
    """Search results return thumbnails (s-l225 etc.); s-l1600 is the largest eBay serves."""
    return re.sub(r"s-l\d+", f"s-l{size}", url)


def full_size_image(url):
    return image_url(url, 1600)


def extract_year(title):
    """Exact year printed in the title, or None ("1920s" is a decade, not a year)."""
    match = YEAR_RE.search(title)
    return int(match.group(1)) if match else None


def extract_decade(title):
    """Decade start (1920 for the 1920s): from the exact year if there is one, else from a
    decade mention. None when the title spans several decades ("1890s-1910s")."""
    year = extract_year(title)
    if year:
        return year // 10 * 10
    decades = {int(d) for d in DECADE_RE.findall(title)}
    decades |= {1900 + int(a or b) for a, b in SHORT_DECADE_RE.findall(title)}
    return decades.pop() if len(decades) == 1 else None


# --- Images -----------------------------------------------------------------------------------

def download_file(url, path):
    """Download to path via a temp file, so an interrupted run never leaves a truncated image."""
    if os.path.exists(path):
        return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    with open(path + ".part", "wb") as f:
        f.write(r.content)
    os.replace(path + ".part", path)
    return path


def download_image(url, item_id, dest_dir=ADS_IMAGE_DIR):
    return download_file(url, os.path.join(dest_dir, f"ebay_{item_id.replace('|', '_')}.jpg"))


def ad_image_rel(item):
    """Image path relative to ADS_IMAGE_DIR, which is what the database stores, so the Mac
    (/Volumes/...) and Windows (\\\\server\\share\\...) can each resolve it with config.ad_image.
    Spread over 1,000 folders so no single folder holds millions of files."""
    legacy = item.get("legacyItemId") or item["itemId"].split("|")[1]
    return f"ebay/{legacy[-3:]}/{legacy}.jpg"


def dhash(image, size=16):
    """Difference hash: size*size bits comparing neighbouring pixels of a tiny grayscale copy."""
    from PIL import Image
    pixels = list(image.convert("L").resize((size + 1, size), Image.LANCZOS).getdata())
    bits = 0
    for y in range(size):
        row = pixels[y * (size + 1):(y + 1) * (size + 1)]
        for x in range(size):
            bits = bits << 1 | (row[x] > row[x + 1])
    return bits


def thumbnail_hash(item):
    """dHash of the listing's 225px thumbnail, or None if it can't be fetched."""
    from PIL import Image
    try:
        r = requests.get(image_url(item["image"]["imageUrl"], 225), timeout=30)
        r.raise_for_status()
        return dhash(Image.open(io.BytesIO(r.content)))
    except (requests.RequestException, OSError):
        return None


def distance(a, b):
    return bin(a ^ b).count("1")


class SellerHashes:
    """Thumbnail hashes of each seller's eBay ads, loaded from the database on first use.
    Entries are ad ids, or a pending item dict for ads queued earlier in the same page."""

    def __init__(self, cur):
        self.cur = cur
        self.by_seller = {}

    def entries(self, seller):
        if seller not in self.by_seller:
            self.cur.execute("""
                SELECT id, image_hash FROM ads
                WHERE source = 'ebay' AND seller = %s AND image_hash IS NOT NULL
            """, (seller,))
            self.by_seller[seller] = [(int.from_bytes(h, "big"), ad_id) for ad_id, h in self.cur.fetchall()]
        return self.by_seller[seller]

    def match(self, seller, h):
        if not seller:
            return None
        return next((ref for other, ref in self.entries(seller) if distance(h, other) <= DUP_DISTANCE), None)

    def add(self, seller, h, ref):
        if seller:
            self.entries(seller).append((h, ref))


# --- Crawl ------------------------------------------------------------------------------------

def save_listing(cur, item, ad_id):
    cur.execute("""
        INSERT INTO ebay_listings (item_id, ad_id, seller, title, listed_at)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT DO NOTHING
    """, (item["itemId"], ad_id, item.get("seller", {}).get("username"), item["title"],
          item.get("itemCreationDate")))


def save_ad(cur, item, h, path):
    title = item["title"]
    cur.execute("""
        INSERT INTO ads (source, source_id, title, source_url, year, decade, image_path,
                         seller, image_hash, listed_at)
        VALUES ('ebay', %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (source, source_id) DO NOTHING
        RETURNING id
    """, (item["itemId"], title, item.get("itemWebUrl"), extract_year(title), extract_decade(title),
          path, item.get("seller", {}).get("username"), h.to_bytes(32, "big"), item.get("itemCreationDate")))
    row = cur.fetchone()
    if row:
        return row[0]
    cur.execute("SELECT id FROM ads WHERE source = 'ebay' AND source_id = %s", (item["itemId"],))
    return cur.fetchone()[0]


def process_items(conn, items, sellers, stats):
    """Store one page of search results: skip known listings, link relists, download new ads."""
    cur = conn.cursor()
    items = [i for i in items if i.get("image")]
    cur.execute("SELECT item_id FROM ebay_listings WHERE item_id = ANY(%s)", ([i["itemId"] for i in items],))
    known = {row[0] for row in cur.fetchall()}
    new = [i for i in items if i["itemId"] not in known]
    stats["already seen"] += len(items) - len(new)

    with ThreadPoolExecutor(THREADS) as pool:
        hashes = list(pool.map(thumbnail_hash, new))

    downloads, links = [], []          # links: (item, ad id or pending item)
    for item, h in zip(new, hashes):
        if h is None:
            stats["failed"] += 1       # not recorded, so a later crawl of this window retries it
            continue
        seller = item.get("seller", {}).get("username")
        ref = sellers.match(seller, h)
        if ref is not None:
            links.append((item, ref))
            stats["relists linked"] += 1
        else:
            item["_hash"] = h
            downloads.append(item)
            sellers.add(seller, h, item)

    def fetch(item):
        rel = ad_image_rel(item)
        try:
            download_file(full_size_image(item["image"]["imageUrl"]), ad_image(rel))
            return rel
        except (requests.RequestException, OSError):
            return None

    with ThreadPoolExecutor(THREADS) as pool:
        paths = list(pool.map(fetch, downloads))

    for item, path in zip(downloads, paths):
        if path is None:
            stats["failed"] += 1
            continue
        item["_ad_id"] = save_ad(cur, item, item["_hash"], path)
        save_listing(cur, item, item["_ad_id"])
        stats["new ads"] += 1
    for item, ref in links:
        ad_id = ref.get("_ad_id") if isinstance(ref, dict) else ref
        if ad_id is not None:          # None: the ad it duplicates failed to download
            save_listing(cur, item, ad_id)
    conn.commit()
    cur.close()


def leaf_windows(start, end):
    """Split [start, end] until each piece has few enough results to page through. Newest first."""
    total = search_window(start, end, limit=1).get("total", 0)
    if total > WINDOW_MAX and end - start > timedelta(seconds=2):
        mid = (start + (end - start) / 2).replace(microsecond=0)
        yield from leaf_windows(mid, end)
        yield from leaf_windows(start, mid)
    else:
        yield start, end, total


def crawl_range(conn, start, end, stats):
    sellers = SellerHashes(conn.cursor())
    for a, b, total in leaf_windows(start, end):
        offset = 0
        while offset < min(total, MAX_OFFSET):
            page = search_window(a, b, offset)
            items = page.get("itemSummaries", [])
            if not items:
                break
            process_items(conn, items, sellers, stats)
            if "next" not in page:
                break
            offset += PAGE_SIZE


def gaps(done, start, end):
    """Parts of [start, end) not covered by the (start, end) intervals in done."""
    out, pos = [], start
    for a, b in sorted(done):
        if b <= pos:
            continue
        if a > pos:
            out.append((pos, min(a, end)))
        pos = max(pos, b)
        if pos >= end:
            break
    if pos < end:
        out.append((pos, end))
    return [(a, b) for a, b in out if b > a]


def plan(cur, now):
    """Uncovered listing-date ranges as CHUNK-sized windows, newest first."""
    cur.execute("SELECT start_at, end_at FROM ebay_crawl_windows")
    ranges = gaps(cur.fetchall(), CRAWL_START, now)
    if ranges and ranges[-1][1] == now:
        a, b = ranges[-1]
        ranges[-1] = (max(CRAWL_START, a - OVERLAP), b)
    for a, b in reversed(ranges):
        while b > a:
            c = max(a, b - CHUNK)
            yield c, b
            b = c


def image_dir_ready():
    """Images go to ADS_IMAGE_DIR; a /Volumes path is a network share that must already be mounted
    (creating it would silently fill the Mac's own disk instead)."""
    if ADS_IMAGE_DIR.startswith("/Volumes/"):
        share = os.path.join("/Volumes", ADS_IMAGE_DIR.split("/")[2])
        if not os.path.ismount(share):
            raise SystemExit(f"{share} isn't mounted; connect to the TrueNAS share first")
    os.makedirs(ADS_IMAGE_DIR, exist_ok=True)


def crawl(start=None, end=None):
    from db.connection import get_conn, release_conn  # imported here so --sample works without psycopg2/DB
    image_dir_ready()
    conn = get_conn()
    cur = conn.cursor()
    # Database-wide lock, held for this connection's lifetime: only one crawl runs at a time
    # across every machine (Mac, Windows) that shares the database
    cur.execute("SELECT pg_try_advisory_lock(hashtext('ebay_crawl'))")
    if not cur.fetchone()[0]:
        release_conn(conn)
        raise SystemExit("Another eBay crawl is already running (on this or another machine)")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    windows = [(start, end)] if start else list(plan(cur, now))
    print(f"{len(windows)} window(s) to crawl, newest first")
    stats = Counter()
    try:
        for a, b in windows:
            before = sum(stats.values())
            crawl_range(conn, a, b, stats)
            cur.execute("""
                INSERT INTO ebay_crawl_windows (start_at, end_at, listings) VALUES (%s, %s, %s)
                ON CONFLICT (start_at, end_at) DO UPDATE SET listings = EXCLUDED.listings, crawled_at = now()
            """, (a, b, sum(stats.values()) - before))
            conn.commit()
            print(f"{iso(a)[:16]} .. {iso(b)[:16]}  {dict(stats)}", flush=True)
    except QuotaExceeded:
        print("eBay API daily call limit reached; progress is saved and the next run continues.")
    finally:
        conn.rollback()  # clear any failed transaction; the session-level lock survives it
        cur.execute("SELECT pg_advisory_unlock(hashtext('ebay_crawl'))")
        conn.commit()
        cur.close()
        release_conn(conn)
    print(f"Done: {dict(stats)}")


# --- Local sample (no database) ---------------------------------------------------------------

def run_sample(per_query):
    """Download a small sample per query to SAMPLE_DIR with no database, and estimate full-run size."""
    os.makedirs(SAMPLE_DIR, exist_ok=True)
    manifest = os.path.join(SAMPLE_DIR, "manifest.jsonl")
    seen = set()
    if os.path.exists(manifest):
        with open(manifest) as f:
            seen = {json.loads(line)["source_id"] for line in f if line.strip()}

    totals, sizes = {}, []
    with open(manifest, "a") as out:
        for query in SAMPLE_QUERIES:
            page = search(query, limit=per_query)
            totals[query] = page.get("total", 0)
            new = 0
            for item in page.get("itemSummaries", []):
                if not item.get("image") or item["itemId"] in seen:
                    continue
                try:
                    path = download_image(full_size_image(item["image"]["imageUrl"]), item["itemId"], SAMPLE_DIR)
                except requests.RequestException as e:
                    print(f"Image failed for {item['itemId']}: {e}")
                    continue
                sizes.append(os.path.getsize(path))
                out.write(json.dumps({
                    "source": "ebay", "source_id": item["itemId"], "query": query,
                    "title": item["title"], "source_url": item.get("itemWebUrl"),
                    "year": extract_year(item["title"]), "decade": extract_decade(item["title"]),
                    "image_path": path,
                }) + "\n")
                seen.add(item["itemId"])
                new += 1
            print(f"{query:<20} {totals[query]:>8,} listings on eBay   {new:>3} new downloaded")

    print(f"\nSample: {len(seen)} ads in {SAMPLE_DIR}")
    if sizes:
        print(f"Avg image {sum(sizes) / len(sizes) / 1e3:.0f} KB")


def parse_time(value):
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", type=int, metavar="N",
                        help="download N listings per decade query locally (no database)")
    parser.add_argument("--start", type=parse_time, help="crawl only listings started after this UTC time")
    parser.add_argument("--end", type=parse_time, help="... and before this UTC time (default: now)")
    args = parser.parse_args()
    if args.sample:
        run_sample(args.sample)
    else:
        crawl(args.start, args.end or (datetime.now(timezone.utc).replace(microsecond=0) if args.start else None))
