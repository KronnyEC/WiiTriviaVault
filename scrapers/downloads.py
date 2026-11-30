# Resumable downloads for the multi-GB bulk dumps (Discogs, OpenSubtitles, Wikiquote)

import os
import requests
from config import DATA_DIR

CHUNK = 1 << 20  # 1 MB


def download(url, filename):
    """Download url to DATA_DIR/filename, resuming a partial file. Returns the local path."""
    os.makedirs(DATA_DIR, exist_ok=True)
    dest = os.path.join(DATA_DIR, filename)
    have = os.path.getsize(dest) if os.path.exists(dest) else 0

    r = requests.get(url, headers={"Range": f"bytes={have}-"} if have else {}, stream=True, timeout=60)
    if r.status_code == 416:  # nothing left to fetch
        print(f"Already downloaded: {dest}")
        return dest
    r.raise_for_status()
    if have and r.status_code != 206:  # server ignored the range; start over
        have = 0

    print(f"Downloading {url} -> {dest}" + (f" (resuming at {have / 1e9:.1f} GB)" if have else ""))
    done = have
    with open(dest, "ab" if have else "wb") as f:
        for chunk in r.iter_content(chunk_size=CHUNK):
            f.write(chunk)
            done += len(chunk)
            if done % (1 << 30) < CHUNK:
                print(f"  {done / 1e9:.1f} GB")
    print(f"Saved {dest}")
    return dest
