# OCR pass for ad images
# Requires the tesseract binary: brew install tesseract
#
# Database rows (fills ads.ocr_text):   python -m ocr.images
# Local eBay sample manifest:           python -m ocr.images --sample

import argparse
import json
import os
import pytesseract
from PIL import Image, ImageOps


def ocr_image(path):
    image = ImageOps.grayscale(Image.open(path))
    return pytesseract.image_to_string(image).strip()


def run(batch_size=100):
    from db.connection import get_conn, release_conn  # imported here so --sample works without a DB
    conn = get_conn()
    cur = conn.cursor()
    done = 0
    while True:
        cur.execute("""
            SELECT id, image_path FROM ads
            WHERE ocr_text IS NULL AND image_path IS NOT NULL
            LIMIT %s
        """, (batch_size,))
        rows = cur.fetchall()
        if not rows:
            break
        for ad_id, image_path in rows:
            try:
                text = ocr_image(image_path)
            except (OSError, pytesseract.TesseractError) as e:
                print(f"OCR failed for ad {ad_id}: {e}")
                text = ""  # store empty so the row isn't retried forever
            cur.execute("UPDATE ads SET ocr_text = %s WHERE id = %s", (text, ad_id))
        conn.commit()
        done += len(rows)
        print(f"OCR'd {done} ads")
    cur.close()
    release_conn(conn)


def run_sample():
    """Adds ocr_text to each entry of the eBay sample manifest that doesn't have it yet."""
    from scrapers.ebay_ads import SAMPLE_DIR
    manifest = os.path.join(SAMPLE_DIR, "manifest.jsonl")
    with open(manifest) as f:
        entries = [json.loads(line) for line in f if line.strip()]
    done = 0
    for entry in entries:
        if "ocr_text" in entry:
            continue
        try:
            entry["ocr_text"] = ocr_image(entry["image_path"])
        except (OSError, pytesseract.TesseractError) as e:
            print(f"OCR failed for {entry['source_id']}: {e}")
            entry["ocr_text"] = ""
        done += 1
    with open(manifest + ".tmp", "w") as f:
        f.writelines(json.dumps(e) + "\n" for e in entries)
    os.replace(manifest + ".tmp", manifest)
    with_text = sum(1 for e in entries if len(e.get("ocr_text", "")) >= 20)
    print(f"OCR'd {done} images; {with_text}/{len(entries)} have 20+ chars of text")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", action="store_true", help="OCR the local eBay sample manifest instead of the DB")
    if parser.parse_args().sample:
        run_sample()
    else:
        run()
