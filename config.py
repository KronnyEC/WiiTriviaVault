import os

DB_HOST     = os.getenv("TV_DB_HOST", "your_truenas_ip")
DB_PORT     = int(os.getenv("TV_DB_PORT", 5432))
DB_NAME     = os.getenv("TV_DB_NAME", "wii_trivia_vault")
DB_USER     = os.getenv("TV_DB_USER", "trivia_user")
DB_PASSWORD = os.getenv("TV_DB_PASSWORD", "your_password")
