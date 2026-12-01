"""
Database abstraction layer supporting both SQLite (local development)
and hosted PostgreSQL / Supabase (production serverless deployments).
"""
import datetime
import re
import sqlite3
from typing import Any, Dict, Iterable, List, Optional
from flask import g
from config import Config

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
    HAS_POSTGRES = True
except ImportError:
    HAS_POSTGRES = False


DEFAULT_DEMO_USER_ID = "00000000-0000-0000-0000-000000000001"


def _get_sqlite_connection() -> sqlite3.Connection:
    """Return a request-scoped SQLite connection with Row factory and WAL enabled."""
    Config.ensure_directories()
    conn = sqlite3.connect(str(Config.DATABASE_PATH), detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def _get_postgres_connection():
    """Return a request-scoped PostgreSQL connection with RealDictCursor."""
    if not HAS_POSTGRES:
        raise RuntimeError("psycopg2-binary is not installed.")
    conn = psycopg2.connect(Config.DATABASE_URL, cursor_factory=RealDictCursor)
    conn.autocommit = False
    return conn


def get_db():
    """Return the active request-scoped database connection (Postgres or SQLite)."""
    if "db" not in g:
        if Config.USE_POSTGRES:
            conn = _get_postgres_connection()
            g.db = conn
            g.db_type = "postgres"
            # Unconditionally sanitize and bind context on connection checkout
            uid = getattr(g, "current_user_id", None)
            auth_ctx = getattr(g, "auth_context", False)
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT set_config('app.current_user_id', %s, false);", (str(uid or ""),))
                    cur.execute("SELECT set_config('app.auth_context', %s, false);", ("true" if auth_ctx else "false",))
            except Exception:
                pass
        else:
            g.db = _get_sqlite_connection()
            g.db_type = "sqlite"
    return g.db


def close_db(_exc: Optional[BaseException] = None) -> None:
    """Close the request-scoped database connection if open, safely cleaning up session state."""
    db = g.pop("db", None)
    if db is not None:
        try:
            if getattr(g, "db_type", None) == "postgres" and not db.closed:
                # 1. Roll back any aborted or uncommitted transaction state first
                if _exc is not None or getattr(db, "status", 0) != 0:
                    try:
                        db.rollback()
                    except Exception:
                        pass
                else:
                    try:
                        db.commit()
                    except Exception:
                        try:
                            db.rollback()
                        except Exception:
                            pass

                # 2. Reset session parameters so pooled connections are completely clean
                try:
                    with db.cursor() as cur:
                        cur.execute("SELECT set_config('app.current_user_id', '', false);")
                        cur.execute("SELECT set_config('app.auth_context', 'false', false);")
                    db.commit()
                except Exception:
                    pass

                db.close()
            else:
                db.close()
        except Exception:
            pass


def _normalize_sql_for_postgres(sql: str) -> str:
    """Convert SQLite SQL syntax to PostgreSQL-compatible syntax."""
    # 1. Parameter placeholder: ? -> %s
    pg_sql = sql.replace("?", "%s")
    # 2. Remove SQLite-specific collation
    pg_sql = pg_sql.replace("COLLATE NOCASE", "")
    # 3. Translate strftime now to NOW()
    pg_sql = pg_sql.replace("strftime('%Y-%m-%dT%H:%M:%SZ', 'now')", "NOW()")
    # 4. Handle INSERT OR IGNORE
    if "INSERT OR IGNORE INTO" in pg_sql:
        pg_sql = pg_sql.replace("INSERT OR IGNORE INTO", "INSERT INTO")
        if "ON CONFLICT" not in pg_sql:
            pg_sql = f"{pg_sql} ON CONFLICT DO NOTHING"
    return pg_sql


def _format_row_values(row_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Ensure datetime values are formatted as ISO 8601 strings for API consistency."""
    out = {}
    for k, v in row_dict.items():
        if isinstance(v, (datetime.datetime, datetime.date)):
            out[k] = v.isoformat()
        else:
            out[k] = v
    return out


def set_db_user_context(user_id: Optional[str], auth_context: bool = False) -> None:
    """
    Set the PostgreSQL user ID and auth context setting for Row Level Security enforcement.
    Uses session-scoped set_config(..., false) so the setting persists safely across commits
    within the request lifecycle without suffering from SET LOCAL transaction-expiry bugs.
    """
    g.current_user_id = user_id
    g.auth_context = auth_context

    if Config.USE_POSTGRES and HAS_POSTGRES:
        try:
            db = get_db()
            if getattr(db, "status", 0) != 0:
                try:
                    db.rollback()
                except Exception:
                    pass
            with db.cursor() as cur:
                val = str(user_id) if user_id else ""
                cur.execute("SELECT set_config('app.current_user_id', %s, false);", (val,))
                cur.execute("SELECT set_config('app.auth_context', %s, false);", ("true" if auth_context else "false",))
        except Exception:
            pass


def init_db() -> None:
    """Initialize database tables and default settings on startup."""
    if Config.USE_POSTGRES:
        if not HAS_POSTGRES:
            raise RuntimeError("psycopg2 is required for PostgreSQL.")
        schema_path = Config.POSTGRES_SCHEMA_PATH
        if not schema_path.exists():
            schema_path = Config.BASE_DIR / "database" / "postgres_schema.sql"
        schema_sql = schema_path.read_text(encoding="utf-8")

        conn = _get_postgres_connection()
        try:
            with conn.cursor() as cur:
                cur.execute(schema_sql)
            conn.commit()
        finally:
            conn.close()
    else:
        # SQLite setup + automatic migration check
        Config.ensure_directories()
        schema_path = Config.SCHEMA_PATH
        schema_sql = schema_path.read_text(encoding="utf-8")
        conn = _get_sqlite_connection()
        try:
            conn.execute("PRAGMA foreign_keys = OFF;")
            # Check and migrate columns before executing schema so new indexes succeed
            # 1. users table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    avatar_url TEXT,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
                    last_login_at TEXT
                );
            """)
            conn.execute("""
                INSERT OR IGNORE INTO users (id, email, password_hash, display_name) VALUES
                    ('00000000-0000-0000-0000-000000000001', 'demo@resonance.local', 'scrypt:32768:8:1$demo$placeholder', 'Demo Listener');
            """)

            # 2. songs columns & compound multi-user constraints
            table_check = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='songs';").fetchone()
            if table_check:
                cur = conn.execute("PRAGMA table_info(songs);")
                cols = {row["name"] for row in cur.fetchall()}
                if "user_id" not in cols:
                    conn.execute("ALTER TABLE songs ADD COLUMN user_id TEXT DEFAULT '00000000-0000-0000-0000-000000000001';")
                if "storage_path" not in cols:
                    conn.execute("ALTER TABLE songs ADD COLUMN storage_path TEXT;")
                if "cover_storage_path" not in cols:
                    conn.execute("ALTER TABLE songs ADD COLUMN cover_storage_path TEXT;")

                # Check if songs table has legacy single-user UNIQUE constraint on filename
                auto_indexes = conn.execute("PRAGMA index_list(songs);").fetchall()
                has_legacy_filename_unique = False
                for idx in auto_indexes:
                    if idx["unique"]:
                        info = conn.execute(f"PRAGMA index_info({idx['name']});").fetchall()
                        col_names = [col["name"] for col in info]
                        if col_names == ["filename"]:
                            has_legacy_filename_unique = True
                            break

                if has_legacy_filename_unique:
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS songs_new (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            user_id TEXT NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001',
                            title TEXT NOT NULL,
                            artist TEXT NOT NULL DEFAULT 'Unknown Artist',
                            album TEXT NOT NULL DEFAULT 'Unknown Album',
                            duration REAL NOT NULL DEFAULT 0.0,
                            filename TEXT NOT NULL,
                            storage_path TEXT,
                            cover_filename TEXT,
                            cover_storage_path TEXT,
                            file_hash TEXT NOT NULL,
                            file_size INTEGER NOT NULL DEFAULT 0,
                            mime_type TEXT NOT NULL DEFAULT 'audio/mpeg',
                            mood TEXT NOT NULL DEFAULT '[]',
                            play_count INTEGER NOT NULL DEFAULT 0,
                            last_played_at TEXT,
                            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
                            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                            UNIQUE(user_id, file_hash)
                        );
                    """)
                    conn.execute("""
                        INSERT OR IGNORE INTO songs_new (
                            id, user_id, title, artist, album, duration, filename, storage_path,
                            cover_filename, cover_storage_path, file_hash, file_size, mime_type,
                            mood, play_count, last_played_at, created_at
                        ) SELECT
                            id, COALESCE(user_id, '00000000-0000-0000-0000-000000000001'), title, artist, album, duration, filename, storage_path,
                            cover_filename, cover_storage_path, file_hash, file_size, mime_type,
                            mood, play_count, last_played_at, created_at
                        FROM songs;
                    """)
                    conn.execute("DROP TABLE songs;")
                    conn.execute("ALTER TABLE songs_new RENAME TO songs;")

            # 3. favorites table (ensure compound primary key: user_id, song_id)
            fav_check = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='favorites';").fetchone()
            if fav_check:
                cur = conn.execute("PRAGMA table_info(favorites);")
                rows = cur.fetchall()
                pk_cols = [r["name"] for r in rows if r["pk"] > 0]
                if pk_cols != ["user_id", "song_id"]:
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS favorites_new (
                            user_id TEXT NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001',
                            song_id INTEGER NOT NULL,
                            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
                            PRIMARY KEY (user_id, song_id)
                        );
                    """)
                    cols = {r["name"] for r in rows}
                    user_expr = "user_id" if "user_id" in cols else "'00000000-0000-0000-0000-000000000001'"
                    conn.execute(f"INSERT OR IGNORE INTO favorites_new (user_id, song_id, created_at) SELECT COALESCE({user_expr}, '00000000-0000-0000-0000-000000000001'), song_id, created_at FROM favorites;")
                    conn.execute("DROP TABLE favorites;")
                    conn.execute("ALTER TABLE favorites_new RENAME TO favorites;")

            # 4. playlists column
            pl_check = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='playlists';").fetchone()
            if pl_check:
                cur = conn.execute("PRAGMA table_info(playlists);")
                cols = {row["name"] for row in cur.fetchall()}
                if "user_id" not in cols:
                    conn.execute("ALTER TABLE playlists ADD COLUMN user_id TEXT DEFAULT '00000000-0000-0000-0000-000000000001';")

            # 5. history column
            hist_check = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='history';").fetchone()
            if hist_check:
                cur = conn.execute("PRAGMA table_info(history);")
                cols = {row["name"] for row in cur.fetchall()}
                if "user_id" not in cols:
                    conn.execute("ALTER TABLE history ADD COLUMN user_id TEXT DEFAULT '00000000-0000-0000-0000-000000000001';")

            # 6. settings table (ensure compound primary key: user_id, key)
            set_check = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='settings';").fetchone()
            if set_check:
                cur = conn.execute("PRAGMA table_info(settings);")
                rows = cur.fetchall()
                pk_cols = [r["name"] for r in rows if r["pk"] > 0]
                if pk_cols != ["user_id", "key"]:
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS settings_new (
                            user_id TEXT NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001',
                            key TEXT NOT NULL,
                            value TEXT NOT NULL,
                            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
                            PRIMARY KEY (user_id, key)
                        );
                    """)
                    cols = {r["name"] for r in rows}
                    user_expr = "user_id" if "user_id" in cols else "'00000000-0000-0000-0000-000000000001'"
                    conn.execute(f"INSERT OR IGNORE INTO settings_new (user_id, key, value, updated_at) SELECT COALESCE({user_expr}, '00000000-0000-0000-0000-000000000001'), key, value, updated_at FROM settings;")
                    conn.execute("DROP TABLE settings;")
                    conn.execute("ALTER TABLE settings_new RENAME TO settings;")

            conn.commit()
            conn.executescript(schema_sql)
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.commit()
        finally:
            conn.close()


def query_all(sql: str, params: Iterable[Any] = ()) -> List[Dict[str, Any]]:
    """Execute a parameterized SELECT query and return list of dicts."""
    db = get_db()
    if getattr(g, "db_type", None) == "postgres":
        pg_sql = _normalize_sql_for_postgres(sql)
        with db.cursor() as cur:
            cur.execute(pg_sql, tuple(params))
            rows = cur.fetchall()
            return [_format_row_values(dict(r)) for r in rows]
    else:
        cur = db.execute(sql, tuple(params))
        rows = cur.fetchall()
        return [dict(row) for row in rows]


def query_one(sql: str, params: Iterable[Any] = ()) -> Optional[Dict[str, Any]]:
    """Execute a parameterized SELECT query and return a single dict or None."""
    db = get_db()
    if getattr(g, "db_type", None) == "postgres":
        pg_sql = _normalize_sql_for_postgres(sql)
        with db.cursor() as cur:
            cur.execute(pg_sql, tuple(params))
            row = cur.fetchone()
            return _format_row_values(dict(row)) if row is not None else None
    else:
        cur = db.execute(sql, tuple(params))
        row = cur.fetchone()
        return dict(row) if row is not None else None


def execute_sql(sql: str, params: Iterable[Any] = (), commit: bool = True) -> int:
    """Execute an INSERT, UPDATE, or DELETE query and return affected ID or rowcount."""
    db = get_db()
    if getattr(g, "db_type", None) == "postgres":
        pg_sql = _normalize_sql_for_postgres(sql)
        # For INSERT statements without RETURNING, append RETURNING id if table has an id primary key
        insert_match = re.match(r"^\s*INSERT\s+INTO\s+([a-zA-Z0-9_]+)", pg_sql, re.IGNORECASE)
        wants_id = False
        if insert_match and "RETURNING" not in pg_sql.upper():
            table = insert_match.group(1).lower()
            if table in ("songs", "playlists", "playlist_songs", "history"):
                pg_sql = f"{pg_sql.rstrip(';')} RETURNING id"
                wants_id = True

        with db.cursor() as cur:
            cur.execute(pg_sql, tuple(params))
            last_id = 0
            if wants_id:
                res = cur.fetchone()
                if res and "id" in res:
                    last_id = res["id"]
            if commit:
                db.commit()
            return last_id or cur.rowcount or 0
    else:
        cur = db.execute(sql, tuple(params))
        if commit:
            db.commit()
        return cur.lastrowid or cur.rowcount or 0
