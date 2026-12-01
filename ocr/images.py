# OCR pass for ad images
#
# Engines (TV_OCR_ENGINE or --engine):
#   vision     macOS built-in text recognition (default on a Mac): pip install pyobjc-framework-Vision
#   rapidocr   PaddleOCR models via ONNX Runtime, any OS (default elsewhere). TV_OCR_DEVICE picks the
#              processor: cpu, dml (Windows DirectML, any modern GPU, no CUDA install) or cuda.
#              pip install -r requirements-rapidocr.txt
#   tesseract  any OS: needs the tesseract binary
#
# Database rows (fills ads.ocr_text):   python -m ocr.images
# Local eBay sample manifest:           python -m ocr.images --sample

import argparse
import json
import os
import sys

DEFAULT_ENGINE = os.getenv("TV_OCR_ENGINE", "vision" if sys.platform == "darwin" else "rapidocr")
OCR_DEVICE = os.getenv("TV_OCR_DEVICE", "cpu")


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


_rapidocr = None


def ocr_rapidocr(path):
    """RapidOCR (PaddleOCR detection + recognition models on ONNX Runtime). The engine loads once
    per process; TV_OCR_DEVICE=dml or cuda runs it on the GPU."""
    global _rapidocr
    from PIL import Image
    if _rapidocr is None:
        from rapidocr import RapidOCR
        params = {"Global.log_level": "warning"}
        if OCR_DEVICE in ("dml", "cuda"):
            params[f"EngineConfig.onnxruntime.use_{OCR_DEVICE}"] = True
        _rapidocr = RapidOCR(params=params)
    try:
        with Image.open(path) as im:
            width, height = im.size
        result = _rapidocr(path)
    except Exception as e:  # unreadable or corrupt image
        raise OCRError(e)
    if result.boxes is None or result.txts is None:
        return ""
    lines = []
    for box, text in zip(result.boxes, result.txts):  # box: 4 corner points in pixels
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        lines.append((min(xs) / width, max(xs) / width, min(ys) / height, max(ys) / height, text))
    return "\n\n".join("\n".join(block) for block in reading_order(lines))


# Layout ordering for OCR lines (recursive XY-cut). Engines return lines roughly top to bottom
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


ENGINES = {"vision": ocr_vision, "rapidocr": ocr_rapidocr, "tesseract": ocr_tesseract}


def ocr_image(path, engine=DEFAULT_ENGINE):
    return ENGINES[engine](path)


def _ocr_job(job):
    """(ad id, text); text is None when the image file is missing, e.g. the share isn't mounted."""
    from config import ad_image
    ad_id, path, engine = job
    path = ad_image(path)
    if not os.path.exists(path):
        return ad_id, None
    try:
        return ad_id, ocr_image(path, engine)
    except OCRError as e:
        print(f"OCR failed for ad {ad_id}: {e}")
        return ad_id, ""  # store empty so a broken image isn't retried forever


def run(batch_size=100, engine=DEFAULT_ENGINE, workers=1):
    """OCR every ad that has an image but no text yet. Returns the number of ads done."""
    import multiprocessing
    from db.connection import get_conn, release_conn  # imported here so --sample works without a DB
    conn = get_conn()
    cur = conn.cursor()
    pool = multiprocessing.get_context("spawn").Pool(workers) if workers > 1 else None
    done, missing = 0, []
    try:
        while True:
            # SKIP LOCKED: rows another machine is OCRing right now (locked until its commit) are
            # passed over, so the Mac and Windows can share the backlog without doing an ad twice
            cur.execute("""
                SELECT id, image_path FROM ads
                WHERE ocr_text IS NULL AND image_path IS NOT NULL AND id <> ALL(%s)
                ORDER BY id
                LIMIT %s
                FOR UPDATE SKIP LOCKED
            """, (missing, batch_size))
            jobs = [(ad_id, path, engine) for ad_id, path in cur.fetchall()]
            if not jobs:
                conn.rollback()
                break
            for ad_id, text in (pool.map(_ocr_job, jobs) if pool else map(_ocr_job, jobs)):
                if text is None:
                    missing.append(ad_id)  # left for a later run rather than stored as empty
                    continue
                cur.execute("UPDATE ads SET ocr_text = %s WHERE id = %s", (text, ad_id))
                done += 1
            conn.commit()
            print(f"OCR'd {done} ads", flush=True)
    finally:
        if pool:
            pool.close()
        cur.close()
        release_conn(conn)
    if missing:
        print(f"{len(missing)} image files not found (is the TrueNAS share mounted?); left for the next run")
    return done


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
    parser.add_argument("--workers", type=int, default=1, help="parallel OCR processes (database mode)")
    args = parser.parse_args()
    if args.sample:
        run_sample(args.engine, args.redo)
    else:
        run(engine=args.engine, workers=args.workers)
