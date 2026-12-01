import threading
import psycopg2
from psycopg2 import pool
from config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD

_pool = None
_pool_lock = threading.Lock()

def get_pool():
    global _pool
    with _pool_lock:  # without this, parallel first calls each build a pool and mix up connections
        if _pool is None:
            # Threaded: search_all queries every source at once from a thread pool
            _pool = pool.ThreadedConnectionPool(
                minconn=1,
                maxconn=20,
                host=DB_HOST,
                port=DB_PORT,
                dbname=DB_NAME,
                user=DB_USER,
                password=DB_PASSWORD,
            )
    return _pool

def get_conn():
    return get_pool().getconn()

def release_conn(conn):
    get_pool().putconn(conn)
