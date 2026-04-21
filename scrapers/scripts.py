# Movie/TV script scraper
# Sources: IMSDB (https://imsdb.com), Springfield! Springfield! (TV scripts)

import requests
from bs4 import BeautifulSoup
from db.connection import get_conn, release_conn

IMSDB_BASE = "https://imsdb.com"


def scrape_imsdb_script(title, script_url):
    r = requests.get(script_url)
    soup = BeautifulSoup(r.text, "html.parser")
    pre = soup.find("pre")
    if not pre:
        print(f"No script content found for {title}")
        return

    content = pre.get_text()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO scripts (title, type, content, source)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT DO NOTHING
    """, (title, "movie", content, "imsdb"))
    conn.commit()
    cur.close()
    release_conn(conn)
    print(f"Loaded script: {title}")


def run():
    # TODO: scrape full script index from IMSDB then iterate
    pass


if __name__ == "__main__":
    run()
