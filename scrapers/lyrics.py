# Lyrics scraper — uses Genius API
# Get a free API token at: https://genius.com/api-clients

import lyricsgenius
from db.connection import get_conn, release_conn

GENIUS_TOKEN = "your_genius_api_token"


def scrape_artist(artist_name, max_songs=50):
    genius = lyricsgenius.Genius(GENIUS_TOKEN, skip_non_songs=True, excluded_terms=["(Remix)", "(Live)"])
    artist = genius.search_artist(artist_name, max_songs=max_songs)
    if not artist:
        print(f"Artist not found: {artist_name}")
        return

    conn = get_conn()
    cur = conn.cursor()
    for song in artist.songs:
        cur.execute("""
            INSERT INTO lyrics (artist, album, song, lyrics, year, source)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT DO NOTHING
        """, (artist_name, song.album, song.title, song.lyrics, song.year, "genius"))
    conn.commit()
    cur.close()
    release_conn(conn)
    print(f"Loaded {len(artist.songs)} songs for {artist_name}")


def run():
    # TODO: populate with artist list
    artists = []
    for artist in artists:
        scrape_artist(artist)


if __name__ == "__main__":
    run()
