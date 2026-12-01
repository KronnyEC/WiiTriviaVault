import os

# Load KEY=value lines from a local, gitignored .env (real environment variables win)
_env = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.exists(_env):
    with open(_env) as f:
        for line in f:
            key, sep, value = line.strip().partition("=")
            value = value.strip().strip("\"'")
            if sep and key and value and not key.startswith("#"):  # blank values fall back to defaults
                os.environ.setdefault(key.strip(), value)

DB_HOST     = os.getenv("TV_DB_HOST", "your_truenas_ip")
DB_PORT     = int(os.getenv("TV_DB_PORT", 5432))
DB_NAME     = os.getenv("TV_DB_NAME", "wii_trivia_vault")
DB_USER     = os.getenv("TV_DB_USER", "trivia_user")
DB_PASSWORD = os.getenv("TV_DB_PASSWORD", "your_password")

# eBay Browse API — create a production keyset at https://developer.ebay.com/my/keys
EBAY_CLIENT_ID     = os.getenv("TV_EBAY_CLIENT_ID", "")
EBAY_CLIENT_SECRET = os.getenv("TV_EBAY_CLIENT_SECRET", "")

# Where bulk dumps are downloaded — needs ~50 GB free for Discogs + OpenSubtitles
DATA_DIR = os.getenv("TV_DATA_DIR", "data")

# Where downloaded ad images are stored (point at a TrueNAS share for the full run)
ADS_IMAGE_DIR = os.getenv("TV_ADS_IMAGE_DIR", "data/ads")


def ad_image(path):
    """Full path of an ad image. The database stores paths relative to ADS_IMAGE_DIR
    ("ebay/784/198833352784.jpg") so each machine resolves them against its own mount."""
    return path if os.path.isabs(path) else os.path.join(ADS_IMAGE_DIR, *path.split("/"))
