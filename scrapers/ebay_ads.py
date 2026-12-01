# eBay vintage print ad scraper — uses the official Browse API (not page scraping)
# Docs: https://developer.ebay.com/api-docs/buy/browse/resources/item_summary/methods/search
# Needs TV_EBAY_CLIENT_ID / TV_EBAY_CLIENT_SECRET (see config.py).
#
# Listings disappear once they end, so images are downloaded immediately rather than
# hot-linked. OCR is a separate pass: python -m ocr.images
#
# Full run (writes to Postgres):   python -m scrapers.ebay_ads
# Local sample (no database):      python -m scrapers.ebay_ads --sample 20
#   -> N listings per decade query into DATA_DIR/ads_sample/ (images + manifest.jsonl),
#      plus a per-query listing count and storage estimate for sizing the full run.

import argparse
import base64
import json
import os
import re
import time
import requests
from config import EBAY_CLIENT_ID, EBAY_CLIENT_SECRET, ADS_IMAGE_DIR, DATA_DIR

TOKEN_URL  = "https://api.ebay.com/identity/v1/oauth2/token"
SEARCH_URL = "https://api.ebay.com/buy/browse/v1/item_summary/search"
PAGE_SIZE  = 200      # API maximum
MAX_OFFSET = 10000    # API caps offset + limit at 10,000 per query

# One query per decade keeps each under the 10k result cap
QUERIES = [f"{decade}s print ad" for decade in range(1900, 2000, 10)]

SAMPLE_DIR = os.path.join(DATA_DIR, "ads_sample")

# Exact year: 1850-2009, not glued to other digits and not a decade ("1920s", "1920's")
YEAR_RE = re.compile(r"(?<!\d)(18[5-9]\d|19\d\d|200\d)(?!\d|['’]?s\b)", re.I)
# Decade: "1920s", "1920's" (straight or curly apostrophe), "c1900s", "1890s-1910s"
DECADE_RE = re.compile(r"(?<!\d)(18[5-9]0|19\d0|2000)['’]?s\b", re.I)
# Two-digit decade, assumed 1900s: "'60s", "60's", "mid 60s", "late-70s"
SHORT_DECADE_RE = re.compile(r"(?:\B['‘’]|\b(?:early|mid|late)[\s-]*)([1-9]0)['’]?s\b|\b([1-9]0)['’]s\b", re.I)

_token = None
_token_expires = 0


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
    })
    r.raise_for_status()
    body = r.json()
    _token = body["access_token"]
    _token_expires = time.time() + body["expires_in"]
    return _token


def search(query, offset=0, limit=PAGE_SIZE):
    r = requests.get(SEARCH_URL, headers={
        "Authorization": f"Bearer {get_token()}",
        "X-EBAY-C-MARKETPLACE-ID": "EBAY_US",
    }, params={"q": query, "limit": limit, "offset": offset})
    r.raise_for_status()
    return r.json()


def full_size_image(url):
    """Search results return thumbnails (s-l225 etc.); s-l1600 is the largest eBay serves."""
    return re.sub(r"s-l\d+", "s-l1600", url)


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


def download_image(url, item_id, dest_dir=ADS_IMAGE_DIR):
    os.makedirs(dest_dir, exist_ok=True)
    path = os.path.join(dest_dir, f"ebay_{item_id.replace('|', '_')}.jpg")
    if os.path.exists(path):
        return path
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    with open(path, "wb") as f:
        f.write(r.content)
    return path


def existing_ids(cur, item_ids):
    cur.execute("SELECT source_id FROM ads WHERE source = 'ebay' AND source_id = ANY(%s)", (item_ids,))
    return {row[0] for row in cur.fetchall()}


def scrape_query(query):
    from db.connection import get_conn, release_conn  # imported here so --sample works without psycopg2/DB
    conn = get_conn()
    cur = conn.cursor()
    offset, loaded = 0, 0
    while offset < MAX_OFFSET:
        page = search(query, offset)
        items = [i for i in page.get("itemSummaries", []) if i.get("image")]
        if not items:
            break

        seen = existing_ids(cur, [i["itemId"] for i in items])
        for item in items:
            if item["itemId"] in seen:
                continue
            try:
                image_path = download_image(full_size_image(item["image"]["imageUrl"]), item["itemId"])
            except requests.RequestException as e:
                print(f"Image failed for {item['itemId']}: {e}")
                continue
            cur.execute("""
                INSERT INTO ads (source, source_id, title, source_url, year, decade, image_path)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT DO NOTHING
            """, ("ebay", item["itemId"], item["title"], item.get("itemWebUrl"),
                  extract_year(item["title"]), extract_decade(item["title"]), image_path))
            loaded += 1
        conn.commit()

        if "next" not in page:
            break
        offset += PAGE_SIZE
    cur.close()
    release_conn(conn)
    print(f"Loaded {loaded} new ads for '{query}'")


def run():
    for query in QUERIES:
        scrape_query(query)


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
        for query in QUERIES:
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

    reachable = sum(min(t, MAX_OFFSET) for t in totals.values())
    print(f"\nSample: {len(seen)} ads in {SAMPLE_DIR}")
    if sizes:
        avg = sum(sizes) / len(sizes)
        print(f"Avg image {avg / 1e3:.0f} KB -> full run ~{reachable:,} ads (10k cap per query), "
              f"~{reachable * avg / 1e9:.1f} GB of images")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", type=int, metavar="N",
                        help="download N listings per query locally (no database) instead of the full run")
    args = parser.parse_args()
    if args.sample:
        run_sample(args.sample)
    else:
        run()
