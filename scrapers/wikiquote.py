# Wikiquote loader — English Wikiquote monthly dump (~220 MB bz2)
# Source: https://dumps.wikimedia.org/enwikiquote/latest/
#
# Two quote formats in the wikitext:
#   * Quote text                    <- standalone quote (people pages, film character sections)
#   ** attribution / source         <- context for the quote above
#   :'''Speaker''': line            <- dialogue; consecutive ":" lines form one exchange,
#   <hr/> or ----                      separated by rules, blank lines or headings

import bz2
import re
import xml.etree.ElementTree as ET
from psycopg2.extras import execute_values
from db.connection import get_conn, release_conn
from scrapers.downloads import download

DUMP_URL   = "https://dumps.wikimedia.org/enwikiquote/latest/enwikiquote-latest-pages-articles.xml.bz2"
BATCH_SIZE = 200  # pages per commit

SKIP_SECTIONS = {"see also", "external links", "cast", "references", "sources",
                 "further reading", "notes", "seasons", "episodes"}

HEADING_RE  = re.compile(r"^(=+)\s*(.*?)\s*\1\s*$")
SPEAKER_RE  = re.compile(r"^'''(.+?)'''\s*:")
CATEGORY_RE = re.compile(r"\[\[Category:([^|\]]+)")


def clean(text):
    """Strip wiki markup down to plain text."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>", "", text, flags=re.S)
    text = re.sub(r"<br\s*/?>", " ", text)
    text = re.sub(r"<[^>]+>", "", text)
    while True:  # templates can nest; strip innermost first
        stripped = re.sub(r"\{\{[^{}]*\}\}", "", text)
        if stripped == text:
            break
        text = stripped
    text = re.sub(r"\[\[(?:File|Image):[^\]]*\]\]", "", text)
    text = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", text)  # [[w:X|Y]] -> Y, [[X]] -> X
    text = re.sub(r"\[https?://\S+\s+([^\]]*)\]", r"\1", text)      # [url label] -> label
    text = re.sub(r"\[https?://\S+\]", "", text)
    text = text.replace("'''", "").replace("''", "")
    return " ".join(text.split())


def parse_page(wikitext):
    """Returns (quotes, categories); each quote is a dict of section, quote, context, speakers."""
    categories = [c.replace("\u200e", "").strip() for c in CATEGORY_RE.findall(wikitext)]  # drop stray LTR marks
    quotes = []
    section = None       # nothing before the first heading is a quote (intro, nav boxes)
    current = None       # standalone quote collecting ** context lines
    dialogue = []        # (speaker, line) pairs of the exchange in progress

    def flush():
        nonlocal current, dialogue
        if current and current["quote"]:
            quotes.append(current)
        if dialogue:
            quotes.append({
                "section": section,
                "quote": "\n".join(f"{s}: {l}" if s else l for s, l in dialogue),
                "context": None,
                "speakers": sorted({s for s, _ in dialogue if s}),
            })
        current, dialogue = None, []

    for raw in wikitext.splitlines():
        line = raw.strip()
        heading = HEADING_RE.match(line)
        if heading:
            flush()
            section = clean(heading.group(2)) or None
            continue
        if section is None or section.lower() in SKIP_SECTIONS:
            continue
        if not line or line.startswith("<hr") or line.startswith("----"):
            flush()
        elif line.startswith("**"):
            if current:
                extra = clean(line.lstrip("*"))
                current["context"] = f"{current['context']} {extra}" if current["context"] else extra
        elif line.startswith("*"):
            flush()
            current = {"section": section, "quote": clean(line[1:]), "context": None, "speakers": []}
        elif line.startswith(":") and not line.startswith("::"):
            if current:
                flush()
            body = line[1:].strip()
            speaker = SPEAKER_RE.match(body)
            if speaker:
                dialogue.append((clean(speaker.group(1)), clean(body[speaker.end():])))
            elif clean(body):
                dialogue.append((None, clean(body)))  # stage direction
    flush()
    return quotes, categories


def iter_pages(dump_path):
    """Yields (title, wikitext) for article pages, skipping redirects."""
    with bz2.open(dump_path, "rb") as f:
        context = ET.iterparse(f, events=("start", "end"))
        _, root = next(context)
        for event, elem in context:
            if event != "end" or not elem.tag.endswith("}page"):
                continue
            ns = elem.find("{*}ns")
            is_redirect = elem.find("{*}redirect") is not None
            if ns is not None and ns.text == "0" and not is_redirect:
                title = elem.findtext("{*}title")
                text = elem.findtext("{*}revision/{*}text") or ""
                if "{{disambig" not in text.lower():
                    yield title, text
            root.clear()


def save_pages(cur, pages):
    """Replaces all quotes for these pages, so reloading a newer dump picks up edits."""
    cur.execute("DELETE FROM wikiquotes WHERE page_title = ANY(%s)", ([t for t, _, _ in pages],))
    rows = [(title, q["section"], q["quote"], q["context"], q["speakers"], categories)
            for title, quotes, categories in pages for q in quotes]
    if rows:
        execute_values(cur, """
            INSERT INTO wikiquotes (page_title, section, quote, context, speakers, categories)
            VALUES %s
        """, rows)
    return len(rows)


def load(dump_path):
    conn = get_conn()
    cur = conn.cursor()
    pages, page_count, quote_count = [], 0, 0
    for title, text in iter_pages(dump_path):
        quotes, categories = parse_page(text)
        if quotes:
            pages.append((title, quotes, categories))
        if len(pages) >= BATCH_SIZE:
            quote_count += save_pages(cur, pages)
            conn.commit()
            page_count += len(pages)
            pages = []
            if page_count % 5000 == 0:
                print(f"  {page_count} pages, {quote_count} quotes")
    if pages:
        quote_count += save_pages(cur, pages)
        conn.commit()
        page_count += len(pages)
    cur.close()
    release_conn(conn)
    print(f"Loaded {quote_count} quotes from {page_count} pages")


def run():
    load(download(DUMP_URL, "enwikiquote-pages-articles.xml.bz2"))


if __name__ == "__main__":
    run()
