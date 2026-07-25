import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "data" / "chinook.db"


def get_readonly_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    #Opening a SQLite connection in read-only mode. 
    #Any attempt to write, alter schema, or attach another database raises sqlite3.OperationalError.
    
    if not db_path.exists():
        raise FileNotFoundError(
            f"Database not found at {db_path}. See README for setup instructions."
        )
    uri = f"file:{db_path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn
