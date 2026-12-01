# WiiTriviaVault

A multi-source research tool for trivia contests. Scrapes and indexes data from public sources into a local PostgreSQL database, with live Wikipedia search for broad coverage.

## Architecture

```
Scrapers (data collection)
  ├── imdb.py          — IMDB public data dumps
  ├── billboard.py     — Billboard chart history
  ├── lyrics.py        — Song lyrics via Genius API
  ├── sports.py        — Sports stats (NFL, NBA, MLB)
  ├── snl.py           — SNL skit catalogue
  └── scripts.py       — Movie/TV scripts

PostgreSQL (TrueNAS)
  └── wii_wii_trivia_vault database

Search Layer
  ├── query.py         — Unified parallel search across all DB sources
  └── wikipedia.py     — Live Wikipedia search (no local storage)
```

## Setup

### 1. Install dependencies
```
pip install -r requirements.txt
```

### 2. Configure database connection
Set environment variables or edit `config.py`:
```
TV_DB_HOST      — TrueNAS IP address
TV_DB_PORT      — PostgreSQL port (default 5432)
TV_DB_NAME      — wii_trivia_vault
TV_DB_USER      — your db user
TV_DB_PASSWORD  — your db password
```

### 3. Initialize the database
```
psql -h <truenas_ip> -U trivia_user -d wii_trivia_vault -f db/schema.sql
```

### 4. Run scrapers
```
python -m scrapers.imdb
python -m scrapers.billboard
python -m scrapers.lyrics
python -m scrapers.ebay_ads   # eBay print ads; needs TV_EBAY_CLIENT_ID / TV_EBAY_CLIENT_SECRET
python -m ocr.images --workers 3   # OCRs downloaded ad images (macOS Vision on a Mac, else tesseract)
```

### 5. Daily eBay print ad job (Mac)
`deploy/install_ebay_daily.sh` schedules `jobs.ebay_daily` at 3:00 every day: it crawls eBay listings
started since the last run (the first run is the multi-day backfill of every active listing) and OCRs
them. Duplicate listings and same-seller relists are skipped. Set `TV_ADS_IMAGE_DIR` to the mounted
TrueNAS share first. Log: `data/logs/ebay-daily.log`. Remove with `deploy/install_ebay_daily.sh remove`.

### Windows PC with a GPU (OCR)
OCR can run on Windows with `--engine rapidocr` (PaddleOCR models on ONNX Runtime). With
`TV_OCR_DEVICE=dml` it uses the GPU through DirectML: any modern NVIDIA/AMD/Intel card, no CUDA install.
Image paths in the database are relative to `TV_ADS_IMAGE_DIR`, and OCR workers claim ads with row
locks, so Windows and the Mac can work through the same backlog at once.

1. Install [Python 3.12](https://www.python.org/downloads/windows/) (tick "Add python.exe to PATH") and [Git](https://git-scm.com/download/win).
2. In File Explorer open `\\192.168.4.85\wii_trivia_vault`, sign in as the TrueNAS user and tick "Remember my credentials".
3. In PowerShell:
   ```
   git clone https://github.com/KronnyEC/WiiTriviaVault.git
   cd WiiTriviaVault
   git checkout windows-gpu-ocr
   py -3.12 -m venv .venv
   .venv\Scripts\pip install -r requirements.txt -r requirements-rapidocr.txt
   ```
4. Benchmark against the Mac's results on the 200 sample ads (speed + quality):
   ```
   .venv\Scripts\python -m ocr.benchmark --device dml --sample-dir \\192.168.4.85\wii_trivia_vault\ads_sample
   ```
5. To OCR the real backlog, create `.env` with the database settings plus
   `TV_ADS_IMAGE_DIR=\\192.168.4.85\wii_trivia_vault\ads`, `TV_OCR_ENGINE=rapidocr`, `TV_OCR_DEVICE=dml`, then
   `.venv\Scripts\python -m ocr.images --workers 2`.

### 6. Search
```python
from search.query import search_all
results = search_all("michael jordan championship")
```

## Roadmap
See [trivia_roadmap.md](../trivia_roadmap.md) for full project roadmap.
