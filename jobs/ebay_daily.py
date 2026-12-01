# Daily eBay print ad job: crawl new listings and OCR them. Scheduled by deploy/install_ebay_daily.sh.
#
#   python -m jobs.ebay_daily
#
# The crawl runs in a child process while this process OCRs whatever has been downloaded so far,
# so OCR keeps pace during the multi-day backfill instead of waiting for it to finish.

import os
import subprocess
import sys
import time
from datetime import datetime
from ocr.images import run as ocr_run

OCR_WORKERS = int(os.getenv("TV_OCR_WORKERS", "3"))  # leave a core free for the crawl


def main():
    print(f"=== eBay daily job {datetime.now():%Y-%m-%d %H:%M}", flush=True)
    crawl = subprocess.Popen([sys.executable, "-m", "scrapers.ebay_ads"])
    while True:
        crawl_finished = crawl.poll() is not None
        done = ocr_run(workers=OCR_WORKERS)
        if crawl_finished:
            break  # the crawl ended before this OCR pass started, so nothing is left behind
        if done == 0:
            time.sleep(60)
    print(f"=== finished {datetime.now():%Y-%m-%d %H:%M}, crawl exit code {crawl.returncode}", flush=True)
    sys.exit(crawl.returncode)


if __name__ == "__main__":
    main()
