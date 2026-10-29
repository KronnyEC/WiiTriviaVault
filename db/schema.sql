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
    cast        TEXT[],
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
CREATE UNIQUE INDEX IF NOT EXISTS idx_ads_source_id ON ads (source, source_id);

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
CREATE INDEX IF NOT EXISTS idx_trivia_search        ON trivia_questions USING gin(to_tsvector('english', coalesce(question, '') || ' ' || coalesce(answer, '')));
