# Billboard chart scraper
# Uses the billboard.py library: pip install billboard.py

import billboard
from db.connection import get_conn, release_conn

CHARTS = ["hot-100", "billboard-200"]


def scrape_chart(chart_name, date=None):
    """Scrape a Billboard chart for a given date (YYYY-MM-DD) or latest if None."""
    chart = billboard.ChartData(chart_name, date=date)
    conn = get_conn()
    cur = conn.cursor()
    for entry in chart:
        cur.execute("""
            INSERT INTO billboard_charts (chart_date, rank, song, artist, chart_name)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT DO NOTHING
        """, (chart.date, entry.rank, entry.title, entry.artist, chart_name))
    conn.commit()
    cur.close()
    release_conn(conn)
    print(f"Loaded {chart_name} for {chart.date}")


def run():
    # TODO: loop through historical dates to backfill
    for chart in CHARTS:
        scrape_chart(chart)


if __name__ == "__main__":
    run()
