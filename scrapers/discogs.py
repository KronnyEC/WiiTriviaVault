# Discogs loader — monthly CC0 data dump of releases (~10.5 GB gz)
# Source: https://data.discogs.com/
#
# Loads release metadata, tracklists and credits (producers, session players, studios...).
# By default only the main release of each master is kept (plus releases with no master),
# which skips the dozens of regional pressings/reissues most albums have.

import gzip
import re
import xml.etree.ElementTree as ET
from datetime import date
from psycopg2.extras import execute_values
from db.connection import get_conn, release_conn
from scrapers.downloads import download

DUMP_URL = "https://data.discogs.com/?download=data%2F{year}%2Fdiscogs_{stamp}_releases.xml.gz"
MAIN_RELEASES_ONLY = True
BATCH_SIZE = 1000

DISAMBIG_RE = re.compile(r" \(\d+\)$")  # Discogs suffixes duplicate names: "Nirvana (2)"


def name_of(artist):
    return DISAMBIG_RE.sub("", artist.findtext("name") or "")


def join_artists(parent):
    """Joins <artists> using Discogs' own join words ("&", "feat.", ",")."""
    if parent is None:
        return None
    out = ""
    for artist in parent.findall("artist"):
        out += name_of(artist)
        join = (artist.findtext("join") or "").strip()
        out += f" {join} " if join and join != "," else ", "
    return out.rstrip(", ").strip() or None


def credits_of(parent, track_position=None):
    if parent is None:
        return []
    return [(name_of(a), a.findtext("role"), track_position) for a in parent.findall("artist")]


def parse_release(elem):
    """Returns (release_row, track_rows, credit_rows), or None if filtered out."""
    master = elem.find("master_id")
    if MAIN_RELEASES_ONLY and master is not None and master.get("is_main_release") != "true":
        return None

    release_id = int(elem.get("id"))
    released = elem.findtext("released")
    year = int(released[:4]) if released and released[:4].isdigit() and released[:4] != "0000" else None
    labels = "; ".join(f"{l.get('name')} {l.get('catno')}".strip()
                       for l in elem.findall("labels/label"))
    formats = "; ".join(
        " ".join([f.get("name")] + [d.text for d in f.findall("descriptions/description") if d.text])
        for f in elem.findall("formats/format"))

    release = (
        release_id,
        int(master.text) if master is not None else None,
        elem.findtext("title"),
        join_artists(elem.find("artists")),
        year,
        released,
        elem.findtext("country"),
        ", ".join(g.text for g in elem.findall("genres/genre")) or None,
        ", ".join(s.text for s in elem.findall("styles/style")) or None,
        labels or None,
        formats or None,
        elem.findtext("notes"),
    )

    tracks, credits = [], credits_of(elem.find("extraartists"))
    for seq, track in enumerate(elem.findall("tracklist/track")):
        position = track.findtext("position")
        tracks.append((release_id, seq, position, track.findtext("title"),
                       track.findtext("duration") or None, join_artists(track.find("artists"))))
        credits += credits_of(track.find("extraartists"), position or None)
    for company in elem.findall("companies/company"):  # "Recorded At", "Pressed By", ...
        credits.append((name_of(company), company.findtext("entity_type_name"), None))

    return release, tracks, [(release_id,) + c for c in credits]


def iter_releases(dump_path):
    with gzip.open(dump_path, "rb") as f:
        context = ET.iterparse(f, events=("start", "end"))
        _, root = next(context)
        for event, elem in context:
            if event == "end" and elem.tag == "release":
                parsed = parse_release(elem)
                if parsed:
                    yield parsed
                root.clear()


def save_batch(cur, batch):
    """Replaces these releases wholesale, so loading a newer dump picks up edits."""
    ids = [release[0] for release, _, _ in batch]
    cur.execute("DELETE FROM discogs_tracks WHERE release_id = ANY(%s)", (ids,))
    cur.execute("DELETE FROM discogs_credits WHERE release_id = ANY(%s)", (ids,))
    execute_values(cur, """
        INSERT INTO discogs_releases (release_id, master_id, title, artists, year, released,
                                      country, genres, styles, labels, formats, notes)
        VALUES %s
        ON CONFLICT (release_id) DO UPDATE SET
            master_id = EXCLUDED.master_id, title = EXCLUDED.title, artists = EXCLUDED.artists,
            year = EXCLUDED.year, released = EXCLUDED.released, country = EXCLUDED.country,
            genres = EXCLUDED.genres, styles = EXCLUDED.styles, labels = EXCLUDED.labels,
            formats = EXCLUDED.formats, notes = EXCLUDED.notes
    """, [release for release, _, _ in batch])
    tracks = [t for _, ts, _ in batch for t in ts]
    credits = [c for _, _, cs in batch for c in cs]
    if tracks:
        execute_values(cur, """
            INSERT INTO discogs_tracks (release_id, seq, position, title, duration, artists) VALUES %s
        """, tracks)
    if credits:
        execute_values(cur, """
            INSERT INTO discogs_credits (release_id, name, role, track_position) VALUES %s
        """, credits)


def load(dump_path):
    conn = get_conn()
    cur = conn.cursor()
    batch, done = [], 0
    for parsed in iter_releases(dump_path):
        batch.append(parsed)
        if len(batch) >= BATCH_SIZE:
            save_batch(cur, batch)
            conn.commit()
            done += len(batch)
            batch = []
            if done % 100_000 == 0:
                print(f"  {done} releases loaded")
    if batch:
        save_batch(cur, batch)
        conn.commit()
        done += len(batch)
    cur.close()
    release_conn(conn)
    print(f"Loaded {done} releases")


def run(stamp=None):
    """stamp is the dump date, e.g. "20261001"; defaults to the 1st of this month."""
    stamp = stamp or date.today().replace(day=1).strftime("%Y%m%d")
    url = DUMP_URL.format(year=stamp[:4], stamp=stamp)
    load(download(url, f"discogs_{stamp}_releases.xml.gz"))


if __name__ == "__main__":
    run()
