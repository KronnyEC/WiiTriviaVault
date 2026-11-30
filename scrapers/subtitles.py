# Subtitle loader — OPUS OpenSubtitles corpus (English, untokenized)
# Source: https://opus.nlpl.eu/OpenSubtitles/  (~36 GB zip, ~445k movies/episodes)
#
# Zip layout: OpenSubtitles/raw/en/<year>/<imdb dir>/<subtitle id>.xml where <imdb dir> is
#   "133093"                    -> movie tt0133093
#   "731952_108967_1_3"         -> episode tt0731952 of series tt0108967, S1E3
# Files hold no titles, so join subtitles.imdb_id to imdb_titles.tconst (load scrapers.imdb first).
# Many titles have several subtitle files; we keep the largest one per title.

import zipfile
import xml.etree.ElementTree as ET
from psycopg2.extras import execute_values
from db.connection import get_conn, release_conn
from scrapers.downloads import download

CORPUS_URL = "https://object.pouta.csc.fi/OPUS-OpenSubtitles/v2024/raw/en.zip"
MAX_CHARS  = 500_000  # Postgres tsvectors cap at 1 MB; real subtitles are ~50-150k chars
BATCH_SIZE = 500


def tconst(num):
    return f"tt{int(num):07d}"


def parse_path(path):
    """OpenSubtitles/raw/en/1992/731952_108967_1_3/123.xml -> ids, season, episode, year"""
    parts = path.split("/")
    year, imdb_dir = int(parts[3]), parts[4]
    year = year if year >= 1880 else None  # undated titles are filed under 1000
    pieces = imdb_dir.split("_")
    if len(pieces) == 4:
        episode_id, series_id, season, episode = pieces
        return tconst(episode_id), tconst(series_id), int(season), int(episode), year
    return tconst(pieces[0]), None, None, None, year


def parse_subtitle(xml_bytes):
    """Returns (text, genres, country). Each <s> sentence becomes one line."""
    root = ET.fromstring(xml_bytes)
    lines = []
    for s in root.iter("s"):
        line = " ".join("".join(s.itertext()).split())
        if line:
            lines.append(line)
    genres = root.findtext("meta/source/genre")
    country = root.findtext("meta/source/country")
    return "\n".join(lines)[:MAX_CHARS], genres, country


def pick_files(zf):
    """Largest subtitle file per title directory."""
    best = {}
    for info in zf.infolist():
        if not info.filename.endswith(".xml"):
            continue
        title_dir = info.filename.rsplit("/", 1)[0]
        if title_dir not in best or info.file_size > best[title_dir].file_size:
            best[title_dir] = info
    return list(best.values())


def insert_batch(cur, batch):
    execute_values(cur, """
        INSERT INTO subtitles (imdb_id, series_imdb_id, season, episode, year, genres, country, content, source_file)
        VALUES %s
        ON CONFLICT (imdb_id) DO NOTHING
    """, batch)


def load(zip_path):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT imdb_id FROM subtitles")
    loaded = {row[0] for row in cur.fetchall()}

    with zipfile.ZipFile(zip_path) as zf:
        files = pick_files(zf)
        print(f"{len(files)} titles in corpus, {len(loaded)} already loaded")
        batch, done = [], 0
        for info in files:
            imdb_id, series_id, season, episode, year = parse_path(info.filename)
            if imdb_id in loaded:
                continue
            try:
                text, genres, country = parse_subtitle(zf.read(info))
            except ET.ParseError as e:
                print(f"Skipping {info.filename}: {e}")
                continue
            if not text:
                continue
            batch.append((imdb_id, series_id, season, episode, year,
                          None if genres == "N/A" else genres,
                          None if country == "N/A" else country,
                          text, info.filename))
            if len(batch) >= BATCH_SIZE:
                insert_batch(cur, batch)
                conn.commit()
                done += len(batch)
                batch = []
                print(f"  {done} subtitles loaded")
        if batch:
            insert_batch(cur, batch)
            conn.commit()
            done += len(batch)
    cur.close()
    release_conn(conn)
    print(f"Loaded {done} subtitles")


def run():
    load(download(CORPUS_URL, "opensubtitles_v2024_en.zip"))


if __name__ == "__main__":
    run()
