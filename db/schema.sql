-- TriviaVault Database Schema

-- IMDB
CREATE TABLE IF NOT EXISTS imdb_titles (
    tconst          TEXT PRIMARY KEY,
    title_type      TEXT,
    primary_title   TEXT,
    original_title  TEXT,
    start_year      INT,
    end_year        INT,
    genres          TEXT,
    avg_rating      NUMERIC(3,1),
    num_votes       INT
);

CREATE TABLE IF NOT EXISTS imdb_people (
    nconst          TEXT PRIMARY KEY,
    primary_name    TEXT,
    birth_year      INT,
    death_year      INT,
    primary_profession TEXT,
    known_for_titles TEXT
);

CREATE TABLE IF NOT EXISTS imdb_principals (
    tconst      TEXT,
    nconst      TEXT,
    category    TEXT,
    characters  TEXT,
    PRIMARY KEY (tconst, nconst, category)
);

-- Billboard
CREATE TABLE IF NOT EXISTS billboard_charts (
    id          SERIAL PRIMARY KEY,
    chart_date  DATE,
    rank        INT,
    song        TEXT,
    artist      TEXT,
    chart_name  TEXT
);

-- Lyrics
CREATE TABLE IF NOT EXISTS lyrics (
    id          SERIAL PRIMARY KEY,
    artist      TEXT,
    album       TEXT,
    song        TEXT,
    lyrics      TEXT,
    year        INT,
    source      TEXT
);

-- Sports Stats
CREATE TABLE IF NOT EXISTS sports_events (
    id          SERIAL PRIMARY KEY,
    sport       TEXT,
    event_date  DATE,
    team_home   TEXT,
    team_away   TEXT,
    score_home  INT,
    score_away  INT,
    season      TEXT,
    notes       TEXT
);

CREATE TABLE IF NOT EXISTS sports_players (
    id          SERIAL PRIMARY KEY,
    sport       TEXT,
    name        TEXT,
    team        TEXT,
    position    TEXT,
    season      TEXT,
    stats       JSONB
);

-- Scripts
CREATE TABLE IF NOT EXISTS scripts (
    id          SERIAL PRIMARY KEY,
    title       TEXT,
    year        INT,
    type        TEXT,
    content     TEXT,
    source      TEXT
);

-- SNL
CREATE TABLE IF NOT EXISTS snl_skits (
    id          SERIAL PRIMARY KEY,
    air_date    DATE,
    season      INT,
    episode     INT,
    skit_title  TEXT,
    cast_members TEXT[],  -- "cast" is a reserved word in Postgres
    host        TEXT,
    description TEXT,
    keywords    TEXT[]
);

-- Ads
CREATE TABLE IF NOT EXISTS ads (
    id          SERIAL PRIMARY KEY,
    source      TEXT,
    brand       TEXT,
    year        INT,
    ocr_text    TEXT,
    image_path  TEXT,
    keywords    TEXT[]
);

-- Ad provenance (ALTER so existing databases pick these up on re-run)
ALTER TABLE ads ADD COLUMN IF NOT EXISTS source_id  TEXT;
ALTER TABLE ads ADD COLUMN IF NOT EXISTS title      TEXT;
ALTER TABLE ads ADD COLUMN IF NOT EXISTS source_url TEXT;
ALTER TABLE ads ADD COLUMN IF NOT EXISTS decade     INT;    -- 1920 = the 1920s; set even when the exact year is unknown
CREATE UNIQUE INDEX IF NOT EXISTS idx_ads_source_id ON ads (source, source_id);

-- eBay ad collection (scrapers/ebay_ads.py): duplicate detection and crawl progress
ALTER TABLE ads ADD COLUMN IF NOT EXISTS seller     TEXT;
ALTER TABLE ads ADD COLUMN IF NOT EXISTS image_hash BYTEA;        -- 256-bit dHash of the eBay thumbnail
ALTER TABLE ads ADD COLUMN IF NOT EXISTS listed_at  TIMESTAMPTZ;  -- when the first listing of this ad started
ALTER TABLE ads ADD COLUMN IF NOT EXISTS added_at   TIMESTAMPTZ DEFAULT now();
CREATE INDEX IF NOT EXISTS idx_ads_seller ON ads (seller) WHERE source = 'ebay';

-- Every eBay listing seen, pointing at the ad it shows (relists share an ad)
CREATE TABLE IF NOT EXISTS ebay_listings (
    item_id     TEXT PRIMARY KEY,
    ad_id       INT REFERENCES ads (id),
    seller      TEXT,
    title       TEXT,
    listed_at   TIMESTAMPTZ,
    seen_at     TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_ebay_listings_ad ON ebay_listings (ad_id);

-- Ad image paths are relative to TV_ADS_IMAGE_DIR so the Mac and Windows can share one database.
-- Converts absolute paths written by earlier versions (".../ads/ebay/784/123.jpg" -> "ebay/784/123.jpg").
UPDATE ads SET image_path = substring(image_path from '/ads/(ebay/.*)$')
WHERE source = 'ebay' AND image_path ~ '^/.*/ads/ebay/';

-- Listing-start-date ranges already crawled; the next crawl fills the gaps
CREATE TABLE IF NOT EXISTS ebay_crawl_windows (
    start_at    TIMESTAMPTZ,
    end_at      TIMESTAMPTZ,
    listings    INT,
    crawled_at  TIMESTAMPTZ DEFAULT now(),
    PRIMARY KEY (start_at, end_at)
);

-- Subtitles (OPUS OpenSubtitles corpus) — one subtitle file per movie/episode
CREATE TABLE IF NOT EXISTS subtitles (
    imdb_id         TEXT PRIMARY KEY,   -- joins imdb_titles.tconst
    series_imdb_id  TEXT,               -- set for TV episodes
    season          INT,
    episode         INT,
    year            INT,
    genres          TEXT,
    country         TEXT,
    content         TEXT,
    source_file     TEXT
);

-- Wikiquote — one row per quote or dialogue exchange
CREATE TABLE IF NOT EXISTS wikiquotes (
    id          SERIAL PRIMARY KEY,
    page_title  TEXT,
    section     TEXT,
    quote       TEXT,
    context     TEXT,       -- attribution / source lines under the quote
    speakers    TEXT[],
    categories  TEXT[]
);
CREATE INDEX IF NOT EXISTS idx_wikiquotes_page ON wikiquotes (page_title);

-- Discogs (monthly CC0 dumps)
CREATE TABLE IF NOT EXISTS discogs_releases (
    release_id  INT PRIMARY KEY,
    master_id   INT,
    title       TEXT,
    artists     TEXT,
    year        INT,
    released    TEXT,
    country     TEXT,
    genres      TEXT,
    styles      TEXT,
    labels      TEXT,       -- "Label CATNO; Label CATNO"
    formats     TEXT,
    notes       TEXT
);

CREATE TABLE IF NOT EXISTS discogs_tracks (
    release_id  INT,
    seq         INT,
    position    TEXT,
    title       TEXT,
    duration    TEXT,
    artists     TEXT,       -- only set when it differs from the release artist
    PRIMARY KEY (release_id, seq)
);

CREATE TABLE IF NOT EXISTS discogs_credits (
    release_id      INT,
    name            TEXT,
    role            TEXT,   -- e.g. "Producer", "Saxophone", "Recorded At"
    track_position  TEXT    -- NULL when the credit covers the whole release
);
CREATE INDEX IF NOT EXISTS idx_discogs_credits_release ON discogs_credits (release_id);

-- Trivia Questions Archive
CREATE TABLE IF NOT EXISTS trivia_questions (
    id          SERIAL PRIMARY KEY,
    question    TEXT,
    answer      TEXT,
    category    TEXT,
    source      TEXT,
    date_used   DATE,
    keywords    TEXT[]
);

-- Full-text search indexes
CREATE INDEX IF NOT EXISTS idx_imdb_titles_search   ON imdb_titles   USING gin(to_tsvector('english', coalesce(primary_title, '') || ' ' || coalesce(genres, '')));
CREATE INDEX IF NOT EXISTS idx_billboard_search     ON billboard_charts USING gin(to_tsvector('english', coalesce(song, '') || ' ' || coalesce(artist, '')));
CREATE INDEX IF NOT EXISTS idx_lyrics_search        ON lyrics        USING gin(to_tsvector('english', coalesce(song, '') || ' ' || coalesce(artist, '') || ' ' || coalesce(lyrics, '')));
CREATE INDEX IF NOT EXISTS idx_scripts_search       ON scripts       USING gin(to_tsvector('english', coalesce(title, '') || ' ' || coalesce(content, '')));
CREATE INDEX IF NOT EXISTS idx_snl_search           ON snl_skits     USING gin(to_tsvector('english', coalesce(skit_title, '') || ' ' || coalesce(description, '')));
DROP INDEX IF EXISTS idx_ads_search;
CREATE INDEX IF NOT EXISTS idx_ads_search_v2        ON ads           USING gin(to_tsvector('english', coalesce(title, '') || ' ' || coalesce(ocr_text, '') || ' ' || coalesce(brand, '')));
CREATE INDEX IF NOT EXISTS idx_subtitles_search     ON subtitles     USING gin(to_tsvector('english', coalesce(content, '')));
CREATE INDEX IF NOT EXISTS idx_wikiquotes_search    ON wikiquotes    USING gin(to_tsvector('english', coalesce(page_title, '') || ' ' || coalesce(quote, '') || ' ' || coalesce(context, '')));
CREATE INDEX IF NOT EXISTS idx_discogs_releases_search ON discogs_releases USING gin(to_tsvector('english', coalesce(title, '') || ' ' || coalesce(artists, '') || ' ' || coalesce(labels, '') || ' ' || coalesce(notes, '')));
CREATE INDEX IF NOT EXISTS idx_discogs_tracks_search ON discogs_tracks USING gin(to_tsvector('english', coalesce(title, '') || ' ' || coalesce(artists, '')));
CREATE INDEX IF NOT EXISTS idx_discogs_credits_search ON discogs_credits USING gin(to_tsvector('english', coalesce(name, '') || ' ' || coalesce(role, '')));
CREATE INDEX IF NOT EXISTS idx_trivia_search       ON trivia_questions USING gin(to_tsvector('english', coalesce(question, '') || ' ' || coalesce(answer, '')));
