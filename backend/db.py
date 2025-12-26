import sqlite3
from pathlib import Path


DB_PATH = Path(__file__).parent / "31-10.db"

def get_db():
    conn = sqlite3.connect(
        DB_PATH,
        timeout=30,
        check_same_thread=False
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000;")
    return conn
