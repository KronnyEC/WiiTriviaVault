# OCR pass for ad images
#
# Engines (TV_OCR_ENGINE or --engine):
#   vision     macOS built-in text recognition (default on a Mac): pip install pyobjc-framework-Vision
#   tesseract  any OS, e.g. on TrueNAS: needs the tesseract binary
#
# Database rows (fills ads.ocr_text):   python -m ocr.images
# Local eBay sample manifest:           python -m ocr.images --sample

import argparse
import json
import os
import sys

DEFAULT_ENGINE = os.getenv("TV_OCR_ENGINE", "vision" if sys.platform == "darwin" else "tesseract")


class OCRError(Exception):
    pass


def ocr_tesseract(path):
    import pytesseract
    from PIL import Image, ImageOps
    try:
        return pytesseract.image_to_string(ImageOps.grayscale(Image.open(path))).strip()
    except (OSError, pytesseract.TesseractError) as e:
        raise OCRError(e)


def ocr_vision(path):
    """Apple Vision text recognition (same engine as Live Text), accurate mode."""
    import objc
    import Vision
    from Foundation import NSURL
    with objc.autorelease_pool():
        handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(NSURL.fileURLWithPath_(path), None)
        request = Vision.VNRecognizeTextRequest.alloc().init()
        request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        request.setUsesLanguageCorrection_(True)
        ok, error = handler.performRequests_error_([request], None)
        if not ok:
            raise OCRError(error)
        lines = [obs.topCandidates_(1)[0].string() for obs in (request.results() or []) if obs.topCandidates_(1)]
        return "\n".join(lines)


ENGINES = {"vision": ocr_vision, "tesseract": ocr_tesseract}


def ocr_image(path, engine=DEFAULT_ENGINE):
    return ENGINES[engine](path)


def run(batch_size=100, engine=DEFAULT_ENGINE):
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
                text = ocr_image(image_path, engine)
            except OCRError as e:
                print(f"OCR failed for ad {ad_id}: {e}")
                text = ""  # store empty so the row isn't retried forever
            cur.execute("UPDATE ads SET ocr_text = %s WHERE id = %s", (text, ad_id))
        conn.commit()
        done += len(rows)
        print(f"OCR'd {done} ads")
    cur.close()
    release_conn(conn)


def run_sample(engine=DEFAULT_ENGINE, redo=False):
    """Adds ocr_text to each entry of the eBay sample manifest that doesn't have it yet."""
    from scrapers.ebay_ads import SAMPLE_DIR
    manifest = os.path.join(SAMPLE_DIR, "manifest.jsonl")
    with open(manifest) as f:
        entries = [json.loads(line) for line in f if line.strip()]
    done = 0
    for entry in entries:
        if "ocr_text" in entry and not redo:
            continue
        try:
            entry["ocr_text"] = ocr_image(entry["image_path"], engine)
            entry["ocr_engine"] = engine
        except OCRError as e:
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
    parser.add_argument("--engine", choices=ENGINES, default=DEFAULT_ENGINE)
    parser.add_argument("--redo", action="store_true", help="with --sample: re-OCR entries that already have text")
    args = parser.parse_args()
    if args.sample:
        run_sample(args.engine, args.redo)
    else:
        run(engine=args.engine)
