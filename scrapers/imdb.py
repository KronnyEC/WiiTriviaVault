# IMDB scraper — loads from IMDB public data dumps
# Dumps available at: https://datasets.imdbws.com/
# Files needed: title.basics.tsv.gz, title.ratings.tsv.gz, name.basics.tsv.gz, title.principals.tsv.gz

import gzip
import requests
import psycopg2
from db.connection import get_conn, release_conn
from scrapers.downloads import download

IMDB_DUMPS = {
    "title.basics":     "https://datasets.imdbws.com/title.basics.tsv.gz",
    "title.ratings":    "https://datasets.imdbws.com/title.ratings.tsv.gz",
    "name.basics":      "https://datasets.imdbws.com/name.basics.tsv.gz",
    "title.principals": "https://datasets.imdbws.com/title.principals.tsv.gz",
}


def download_dump(url, dest_path):
    print(f"Downloading {url}...")
    r = requests.get(url, stream=True)
    with open(dest_path, "wb") as f:
        for chunk in r.iter_content(chunk_size=8192):
            f.write(chunk)
    print(f"Saved to {dest_path}")


def load_titles(filepath):
    print("Loading title.basics...")
    conn = get_conn()
    cur = conn.cursor()
    with gzip.open(filepath, "rt", encoding="utf-8") as f:
        next(f)  # skip header
        batch = []
        for line in f:
            parts = line.strip().split("\t")
            if len(parts) < 9:
                continue
            tconst, title_type, primary_title, original_title, _, start_year, end_year, _, genres = parts[:9]
            batch.append((
                tconst, title_type, primary_title, original_title,
                None if start_year == "\\N" else int(start_year),
                None if end_year == "\\N" else int(end_year),
                None if genres == "\\N" else genres,
            ))
            if len(batch) >= 1000:
                cur.executemany("""
                    INSERT INTO imdb_titles (tconst, title_type, primary_title, original_title, start_year, end_year, genres)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (tconst) DO NOTHING
                """, batch)
                batch = []
        if batch:
            cur.executemany("""
                INSERT INTO imdb_titles (tconst, title_type, primary_title, original_title, start_year, end_year, genres)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (tconst) DO NOTHING
            """, batch)
    conn.commit()
    cur.close()
    release_conn(conn)
    print("title.basics loaded.")


def run():
    # TODO: loaders for ratings, people and principals
    path = download(IMDB_DUMPS["title.basics"], "title.basics.tsv.gz")
    load_titles(path)


if __name__ == "__main__":
    run()
