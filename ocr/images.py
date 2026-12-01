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
        lines = []
        for obs in request.results() or []:
            candidates = obs.topCandidates_(1)
            if not candidates:
                continue
            box = obs.boundingBox()  # normalized 0-1, origin at bottom-left
            top = 1 - (box.origin.y + box.size.height)
            lines.append((box.origin.x, box.origin.x + box.size.width, top, top + box.size.height,
                          candidates[0].string()))
        return "\n\n".join("\n".join(block) for block in reading_order(lines))


# Layout ordering for Vision lines (recursive XY-cut). Vision returns lines roughly top to bottom
# across the whole page, which interleaves side-by-side columns line by line.
COLUMN_GAP = 0.01  # empty vertical strip, as a fraction of image width, that separates columns
BLOCK_GAP  = 0.8   # empty horizontal band, in median line heights, that separates blocks


def _split(lines, span, min_gap):
    """Group lines wherever no line covers a gap of at least min_gap along one axis."""
    lines = sorted(lines, key=lambda l: span(l)[0])
    groups, reach = [[lines[0]]], span(lines[0])[1]
    for line in lines[1:]:
        start, end = span(line)
        if start - reach >= min_gap:
            groups.append([line])
        else:
            groups[-1].append(line)
        reach = max(reach, end)
    return groups


def reading_order(lines):
    """lines: (x0, x1, top, bottom, text) in top-down normalized coordinates.
    Returns text blocks in reading order: columns left to right, blocks top to bottom."""
    if not lines:
        return []
    line_height = sorted(l[3] - l[2] for l in lines)[len(lines) // 2]

    def cut(group):
        columns = _split(group, lambda l: (l[0], l[1]), COLUMN_GAP)
        if len(columns) > 1:
            return [block for column in columns for block in cut(column)]
        bands = _split(group, lambda l: (l[2], l[3]), BLOCK_GAP * line_height)
        if len(bands) > 1:
            return [block for band in bands for block in cut(band)]
        return [[l[4] for l in sorted(group, key=lambda l: (l[2], l[0]))]]

    return cut(lines)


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
