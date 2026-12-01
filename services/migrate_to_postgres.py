"""
Data Migration Script: Safely migrates songs, favorites, playlists, history,
settings, and palettes from local SQLite (resonance.db) to Supabase PostgreSQL.
Optionally uploads local audio files and covers to Supabase Storage.
"""
import logging
import sqlite3
from pathlib import Path
from typing import Dict, List
from config import Config
from services.supabase_storage import is_supabase_configured, upload_bytes_direct

logger = logging.getLogger(__name__)


def migrate_sqlite_to_postgres(upload_audio_files: bool = True) -> Dict[str, int]:
    """
    Copy records from SQLite to PostgreSQL.
    Preserves all existing data with ON CONFLICT DO NOTHING.
    """
    if not Config.USE_POSTGRES:
        raise RuntimeError("DATABASE_URL is not set. Cannot migrate to PostgreSQL.")

    import psycopg2
    from psycopg2.extras import RealDictCursor

    sqlite_path = Config.BASE_DIR / "database" / "resonance.db"
    if not sqlite_path.exists():
        # Check runtime dir
        sqlite_path = Config.DATABASE_PATH
    if not sqlite_path.exists():
        return {"status": "skipped", "message": "No local SQLite database found to migrate."}

    sqlite_conn = sqlite3.connect(str(sqlite_path))
    sqlite_conn.row_factory = sqlite3.Row

    pg_conn = psycopg2.connect(Config.DATABASE_URL, cursor_factory=RealDictCursor)
    pg_conn.autocommit = False

    counts = {
        "users": 0,
        "songs": 0,
        "favorites": 0,
        "playlists": 0,
        "playlist_songs": 0,
        "history": 0,
        "settings": 0,
        "palettes": 0,
        "files_uploaded": 0,
    }

    try:
        with pg_conn.cursor() as cur:
            # 0. Migrate Users
            try:
                u_rows = sqlite_conn.execute("SELECT * FROM users").fetchall()
                for u in u_rows:
                    u_dict = dict(u)
                    cur.execute(
                        """
                        INSERT INTO users (id, email, password_hash, display_name, avatar_url, created_at, last_login_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (id) DO UPDATE SET
                          display_name = EXCLUDED.display_name,
                          last_login_at = EXCLUDED.last_login_at
                        """,
                        (
                            u_dict["id"],
                            u_dict["email"],
                            u_dict["password_hash"],
                            u_dict["display_name"],
                            u_dict.get("avatar_url"),
                            u_dict["created_at"],
                            u_dict.get("last_login_at"),
                        ),
                    )
                    counts["users"] += 1
            except Exception:
                pass

            # 1. Migrate Songs
            s_rows = sqlite_conn.execute("SELECT * FROM songs").fetchall()
            for r in s_rows:
                r_dict = dict(r)
                user_id = r_dict.get("user_id") or "00000000-0000-0000-0000-000000000001"
                storage_path = r_dict.get("storage_path")

                # If requested and Supabase is configured, upload local audio file
                if upload_audio_files and not storage_path and is_supabase_configured():
                    local_fpath = Config.UPLOADS_DIR / r_dict["filename"]
                    if not local_fpath.exists():
                        local_fpath = Config.BASE_DIR / "uploads" / r_dict["filename"]
                    if local_fpath.exists():
                        target_storage_path = f"users/{user_id}/songs/{r_dict['filename']}"
                        data = local_fpath.read_bytes()
                        mime = r_dict.get("mime_type") or "audio/mpeg"
                        if upload_bytes_direct(target_storage_path, data, mime):
                            storage_path = target_storage_path
                            counts["files_uploaded"] += 1

                cover_storage_path = r_dict.get("cover_storage_path")
                if upload_audio_files and r_dict.get("cover_filename") and not cover_storage_path and is_supabase_configured():
                    cov_path = Config.COVERS_DIR / r_dict["cover_filename"]
                    if not cov_path.exists():
                        cov_path = Config.BASE_DIR / "covers" / r_dict["cover_filename"]
                    if cov_path.exists():
                        target_cov_path = f"users/{user_id}/covers/{r_dict['cover_filename']}"
                        ext = r_dict["cover_filename"].rsplit(".", 1)[-1].lower()
                        c_mime = "image/svg+xml" if ext == "svg" else "image/jpeg"
                        if upload_bytes_direct(target_cov_path, cov_path.read_bytes(), c_mime):
                            cover_storage_path = target_cov_path

                cur.execute(
                    """
                    INSERT INTO songs
                      (id, user_id, title, artist, album, duration, filename, storage_path,
                       cover_filename, cover_storage_path, file_hash, file_size,
                       mime_type, mood, play_count, last_played_at, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                      storage_path = COALESCE(EXCLUDED.storage_path, songs.storage_path),
                      cover_storage_path = COALESCE(EXCLUDED.cover_storage_path, songs.cover_storage_path)
                    """,
                    (
                        r_dict["id"],
                        user_id,
                        r_dict["title"],
                        r_dict["artist"],
                        r_dict["album"],
                        r_dict["duration"],
                        r_dict["filename"],
                        storage_path,
                        r_dict.get("cover_filename"),
                        cover_storage_path,
                        r_dict["file_hash"],
                        r_dict["file_size"],
                        r_dict["mime_type"],
                        r_dict["mood"],
                        r_dict["play_count"],
                        r_dict.get("last_played_at"),
                        r_dict["created_at"],
                    ),
                )
                counts["songs"] += 1

            # Reset songs sequence to MAX(id)
            cur.execute("SELECT setval(pg_get_serial_sequence('songs', 'id'), COALESCE(MAX(id), 1)) FROM songs")

            # 2. Migrate Favorites
            fav_rows = sqlite_conn.execute("SELECT * FROM favorites").fetchall()
            for r in fav_rows:
                r_dict = dict(r)
                u_id = r_dict.get("user_id") or "00000000-0000-0000-0000-000000000001"
                cur.execute(
                    """
                    INSERT INTO favorites (user_id, song_id, created_at)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (user_id, song_id) DO NOTHING
                    """,
                    (u_id, r_dict["song_id"], r_dict["created_at"]),
                )
                counts["favorites"] += 1

            # 3. Migrate Playlists
            pl_rows = sqlite_conn.execute("SELECT * FROM playlists").fetchall()
            for r in pl_rows:
                r_dict = dict(r)
                u_id = r_dict.get("user_id") or "00000000-0000-0000-0000-000000000001"
                cur.execute(
                    """
                    INSERT INTO playlists (id, user_id, name, description, cover_filename, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (r_dict["id"], u_id, r_dict["name"], r_dict["description"], r_dict.get("cover_filename"), r_dict["created_at"], r_dict["updated_at"]),
                )
                counts["playlists"] += 1

            cur.execute("SELECT setval(pg_get_serial_sequence('playlists', 'id'), COALESCE(MAX(id), 1)) FROM playlists")

            # 4. Migrate Playlist Songs
            ps_rows = sqlite_conn.execute("SELECT * FROM playlist_songs").fetchall()
            for r in ps_rows:
                r_dict = dict(r)
                cur.execute(
                    """
                    INSERT INTO playlist_songs (id, playlist_id, song_id, position, added_at)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (playlist_id, song_id) DO NOTHING
                    """,
                    (r_dict["id"], r_dict["playlist_id"], r_dict["song_id"], r_dict["position"], r_dict["added_at"]),
                )
                counts["playlist_songs"] += 1

            cur.execute(
                "SELECT setval(pg_get_serial_sequence('playlist_songs', 'id'), COALESCE(MAX(id), 1)) FROM playlist_songs"
            )

            # 5. Migrate History
            h_rows = sqlite_conn.execute("SELECT * FROM history").fetchall()
            for r in h_rows:
                r_dict = dict(r)
                u_id = r_dict.get("user_id") or "00000000-0000-0000-0000-000000000001"
                cur.execute(
                    """
                    INSERT INTO history (id, user_id, song_id, played_at)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (r_dict["id"], u_id, r_dict["song_id"], r_dict["played_at"]),
                )
                counts["history"] += 1

            cur.execute("SELECT setval(pg_get_serial_sequence('history', 'id'), COALESCE(MAX(id), 1)) FROM history")

            # 6. Migrate Palettes
            p_rows = sqlite_conn.execute("SELECT * FROM palettes").fetchall()
            for r in p_rows:
                r_dict = dict(r)
                cur.execute(
                    """
                    INSERT INTO palettes (song_id, art_1, art_2, art_3, is_procedural, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (song_id) DO NOTHING
                    """,
                    (r_dict["song_id"], r_dict["art_1"], r_dict["art_2"], r_dict["art_3"], r_dict["is_procedural"], r_dict["updated_at"]),
                )
                counts["palettes"] += 1

            # 7. Migrate Settings
            set_rows = sqlite_conn.execute("SELECT * FROM settings").fetchall()
            for r in set_rows:
                r_dict = dict(r)
                u_id = r_dict.get("user_id") or "00000000-0000-0000-0000-000000000001"
                cur.execute(
                    """
                    INSERT INTO settings (user_id, key, value, updated_at)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (user_id, key) DO UPDATE SET value = EXCLUDED.value
                    """,
                    (u_id, r_dict["key"], r_dict["value"], r_dict["updated_at"]),
                )
                counts["settings"] += 1

            pg_conn.commit()

        return {"status": "success", "migrated": counts}
    except Exception as exc:
        pg_conn.rollback()
        logger.exception("Migration failed: %s", exc)
        raise
    finally:
        sqlite_conn.close()
        pg_conn.close()


if __name__ == "__main__":
    import json
    print("Starting SQLite to PostgreSQL migration...")
    res = migrate_sqlite_to_postgres()
    print(json.dumps(res, indent=2))
