# SNL catalogue scraper
# Source: https://www.snlarchives.net/

import requests
from bs4 import BeautifulSoup
from db.connection import get_conn, release_conn

BASE_URL = "https://www.snlarchives.net/Episodes/"


def scrape_episode(episode_url):
    r = requests.get(episode_url)
    soup = BeautifulSoup(r.text, "html.parser")

    # TODO: parse skit titles, cast, air date, host from page structure
    skits = []
    return skits


def save_skits(skits):
    conn = get_conn()
    cur = conn.cursor()
    for skit in skits:
        cur.execute("""
            INSERT INTO snl_skits (air_date, season, episode, skit_title, cast_members, host, description, keywords)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT DO NOTHING
        """, (skit["air_date"], skit["season"], skit["episode"],
              skit["skit_title"], skit["cast"], skit["host"],
              skit.get("description"), skit.get("keywords")))
    conn.commit()
    cur.close()
    release_conn(conn)


def run():
    # TODO: scrape episode list then iterate
    pass


if __name__ == "__main__":
    run()
