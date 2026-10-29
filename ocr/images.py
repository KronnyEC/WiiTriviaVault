# OCR pass for ad images — fills ads.ocr_text for rows that haven't been processed
# Requires the tesseract binary: brew install tesseract

import pytesseract
from PIL import Image, ImageOps
from db.connection import get_conn, release_conn


def ocr_image(path):
    image = ImageOps.grayscale(Image.open(path))
    return pytesseract.image_to_string(image).strip()


def run(batch_size=100):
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


if __name__ == "__main__":
    run()
