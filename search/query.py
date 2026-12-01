# Unified search — queries all local DB sources + live Wikipedia in parallel

import concurrent.futures
from db.connection import get_conn, release_conn
from search.wikipedia import search as wiki_search


def search_db(table, ts_column, query, limit=10):
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(f"""
                SELECT *
                FROM {table}
                WHERE to_tsvector('english', {ts_column}) @@ plainto_tsquery('english', %s)
                LIMIT %s
            """, (query, limit))
            rows = cur.fetchall()
            cols = [desc[0] for desc in cur.description]
        return [dict(zip(cols, row)) for row in rows]
    finally:
        conn.rollback()  # end the read transaction so the pooled connection is clean either way
        release_conn(conn)


DB_SOURCES = [
    ("imdb_titles",      "coalesce(primary_title,'') || ' ' || coalesce(genres,'')"),
    ("billboard_charts", "coalesce(song,'') || ' ' || coalesce(artist,'')"),
    ("lyrics",           "coalesce(song,'') || ' ' || coalesce(artist,'') || ' ' || coalesce(lyrics,'')"),
    ("scripts",          "coalesce(title,'') || ' ' || coalesce(content,'')"),
    ("snl_skits",        "coalesce(skit_title,'') || ' ' || coalesce(description,'')"),
    ("ads",              "coalesce(title,'') || ' ' || coalesce(ocr_text,'') || ' ' || coalesce(brand,'')"),
    ("subtitles",        "coalesce(content,'')"),
    ("wikiquotes",       "coalesce(page_title,'') || ' ' || coalesce(quote,'') || ' ' || coalesce(context,'')"),
    ("discogs_releases", "coalesce(title,'') || ' ' || coalesce(artists,'') || ' ' || coalesce(labels,'') || ' ' || coalesce(notes,'')"),
    ("discogs_tracks",   "coalesce(title,'') || ' ' || coalesce(artists,'')"),
    ("discogs_credits",  "coalesce(name,'') || ' ' || coalesce(role,'')"),
    ("trivia_questions","coalesce(question,'') || ' ' || coalesce(answer,'')"),
]


def search_all(query, limit=10):
    results = {}

    with concurrent.futures.ThreadPoolExecutor() as executor:
        # Submit all DB searches in parallel
        db_futures = {
            executor.submit(search_db, table, col, query, limit): table
            for table, col in DB_SOURCES
        }
        # Submit live Wikipedia search
        wiki_future = executor.submit(wiki_search, query)

        for future, table in db_futures.items():
            try:
                rows = future.result()
                if rows:
                    results[table] = rows
            except Exception as e:
                print(f"[{table}] search error: {e}")

        try:
            wiki_result = wiki_future.result()
            if wiki_result:
                results["wikipedia"] = [wiki_result]
        except Exception as e:
            print(f"[wikipedia] search error: {e}")

    return results
