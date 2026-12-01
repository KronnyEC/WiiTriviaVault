# OCR engine benchmark on the eBay sample ads (data/ads_sample: images + manifest.jsonl, whose
# ocr_text came from macOS Vision). Measures speed and compares text against Vision.
#
#   python -m ocr.benchmark --engine rapidocr --device dml --sample-dir \\192.168.4.85\wii_trivia_vault\ads_sample
#
# Scores (words of 4+ letters, case-insensitive):
#   title words found  share of each listing title's distinctive words that appear in the OCR text.
#                      Sellers write titles from what's printed on the ad, so this scores every
#                      engine independently, including Vision.
#   Vision words found share of the words Vision read that this engine also read.
#   also in Vision     share of this engine's words that Vision also read (low = junk or extra finds).

import argparse
import json
import os
import re
import statistics
import time

GENERIC = {"vintage", "print", "advertisement", "original", "magazine", "page", "antique", "ephemera",
           "color", "full", "rare", "nice", "decor", "wall", "art", "framed", "lot", "ads"}


def words(text):
    return {w for w in re.findall(r"[a-z]{4,}", (text or "").lower())}


def title_words(title):
    return {w for w in words(title) if w not in GENERIC}


def coverage(found, target):
    """Share of the target words that appear in found."""
    return len(found & target) / len(target) if target else None


def mean(values):
    values = [v for v in values if v is not None]
    return f"{statistics.mean(values):.1%}" if values else "n/a"


def main():
    import sys
    sys.stdout.reconfigure(errors="replace")  # Windows consoles can't print every character in titles
    from ocr import images
    from scrapers.ebay_ads import SAMPLE_DIR

    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", default="rapidocr", choices=images.ENGINES)
    parser.add_argument("--device", choices=["cpu", "dml", "cuda"], help="rapidocr only (default TV_OCR_DEVICE)")
    parser.add_argument("--sample-dir", default=SAMPLE_DIR, help="folder holding the sample images + manifest.jsonl")
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--save", help="write each ad's OCR text and scores to this JSON file")
    args = parser.parse_args()
    if args.device:
        images.OCR_DEVICE = args.device

    with open(os.path.join(args.sample_dir, "manifest.jsonl"), encoding="utf-8") as f:
        entries = [json.loads(line) for line in f if line.strip()][:args.limit]
    for e in entries:  # manifest paths were written on the Mac; find each image by file name
        e["local"] = os.path.join(args.sample_dir, os.path.basename(e["image_path"].replace("\\", "/")))

    if args.engine == "rapidocr":
        import onnxruntime
        print(f"ONNX Runtime {onnxruntime.__version__}, providers available: {onnxruntime.get_available_providers()}")
    print(f"Engine {args.engine}" + (f" on {images.OCR_DEVICE}" if args.engine == "rapidocr" else "")
          + f", {len(entries)} ads from {args.sample_dir}")

    t0 = time.time()
    images.ocr_image(entries[0]["local"], args.engine)  # warm-up: model loading isn't counted
    print(f"Model load + first image: {time.time() - t0:.1f}s")

    rows, times = [], []
    for i, e in enumerate(entries, 1):
        t = time.time()
        try:
            text = images.ocr_image(e["local"], args.engine)
        except images.OCRError as err:
            print(f"  failed: {os.path.basename(e['local'])}: {err}")
            text = ""
        times.append(time.time() - t)
        mine, vision, title = words(text), words(e.get("ocr_text")), title_words(e["title"])
        rows.append({
            "title": e["title"], "chars": len(text),
            "title_engine": coverage(mine, title), "title_vision": coverage(vision, title),
            "vision_found": coverage(mine, vision), "also_vision": coverage(vision, mine),
            "text": text,
        })
        if i % 25 == 0:
            print(f"  {i}/{len(entries)}  {statistics.mean(times):.2f}s per ad", flush=True)

    per_ad = statistics.mean(times)
    print(f"""
Speed:              {per_ad:.2f}s per ad -> {1 / per_ad:.1f} ads/s (one process)
                    daily ~12,500 ads: {12500 * per_ad / 3600:.1f} h | backfill ~1.9M ads: {1.9e6 * per_ad / 86400:.1f} days
Ads with text:      {sum(r['chars'] >= 20 for r in rows)}/{len(rows)} (Vision: {sum(len(e.get('ocr_text') or '') >= 20 for e in entries)}/{len(entries)})
Title words found:  {mean(r['title_engine'] for r in rows)}  (Vision: {mean(r['title_vision'] for r in rows)})
Vision words found: {mean(r['vision_found'] for r in rows)}
Also in Vision:     {mean(r['also_vision'] for r in rows)}""")
    if args.save:
        with open(args.save, "w", encoding="utf-8") as f:
            json.dump({"engine": args.engine, "device": images.OCR_DEVICE, "seconds_per_ad": per_ad, "ads": rows}, f)
        print(f"Saved per-ad results to {args.save}")
    worst = sorted((r for r in rows if r["title_engine"] is not None and r["title_vision"] is not None),
                   key=lambda r: r["title_engine"] - r["title_vision"])[:5]
    print("\nAds where this engine trails Vision most (title words found, engine vs Vision):")
    for r in worst:
        print(f"  {r['title_engine']:.0%} vs {r['title_vision']:.0%}  {r['title'][:80]}")


if __name__ == "__main__":
    main()
