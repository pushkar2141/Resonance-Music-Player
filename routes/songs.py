"""Songs REST API: list, search, sort, direct Supabase & local upload, HTTP Range stream, cover art, metadata edit, delete."""
import hashlib
import json
import uuid
from typing import Any, Dict, List, Optional
from flask import Blueprint, jsonify, redirect, request, send_from_directory
from werkzeug.utils import secure_filename
from config import Config
from database.db import execute_sql, query_all, query_one
from services.auth import get_current_user, login_required
from services.covers import extract_embedded_cover, generate_procedural_cover
from services.library import clear_entire_library, rescan_library_on_disk
from services.metadata import extract_audio_metadata
from services.supabase_storage import (
    create_signed_playback_url,
    create_signed_upload_url,
    delete_storage_object,
    download_bytes_slice,
    upload_bytes_direct,
)
from services.validation import MIME_BY_EXT, get_extension, validate_and_hash_upload

songs_bp = Blueprint("songs", __name__)


def _serialize_song(row: Dict[str, Any]) -> Dict[str, Any]:
    """Attach computed URLs, storage paths, and cached palette info to a song row dict."""
    song_id = row["id"]
    palette = None
    if row.get("art_1"):
        palette = {
            "art_1": row["art_1"],
            "art_2": row["art_2"],
            "art_3": row["art_3"],
            "is_procedural": bool(row.get("is_procedural")),
        }
    return {
        "id": song_id,
        "user_id": row.get("user_id"),
        "title": row["title"],
        "artist": row["artist"],
        "album": row["album"],
        "duration": float(row["duration"] or 0.0),
        "filename": row["filename"],
        "storage_path": row.get("storage_path"),
        "cover_filename": row.get("cover_filename"),
        "cover_storage_path": row.get("cover_storage_path"),
        "has_embedded_cover": bool(row.get("cover_filename") and not str(row.get("cover_filename")).endswith(".svg")),
        "cover_url": f"/api/songs/{song_id}/cover",
        "stream_url": f"/api/songs/{song_id}/stream",
        "file_hash": row["file_hash"],
        "file_size": int(row["file_size"] or 0),
        "mime_type": row["mime_type"],
        "mood": row["mood"] or "[]",
        "play_count": int(row["play_count"] or 0),
        "last_played_at": row["last_played_at"],
        "created_at": row["created_at"],
        "is_favorite": bool(row.get("is_favorite")),
        "palette": palette,
    }


def get_song_by_id(song_id: int, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Fetch a single serialized song with favorite and palette joins scoped by user_id."""
    params = [song_id]
    user_clause = ""
    if user_id:
        user_clause = "AND s.user_id = ?"
        params.append(user_id)

    row = query_one(
        f"""
        SELECT
          s.*,
          CASE WHEN f.song_id IS NOT NULL THEN 1 ELSE 0 END AS is_favorite,
          p.art_1, p.art_2, p.art_3, p.is_procedural
        FROM songs s
        LEFT JOIN favorites f ON f.song_id = s.id AND f.user_id = s.user_id
        LEFT JOIN palettes p ON p.song_id = s.id
        WHERE s.id = ? {user_clause}
        """,
        params,
    )
    return _serialize_song(row) if row else None


@songs_bp.route("/api/songs", methods=["GET"])
def list_songs():
    """List songs scoped strictly to the authenticated user's private library."""
    user = get_current_user()
    if not user:
        return jsonify({"songs": [], "error": "Authentication required.", "code": "AUTH_REQUIRED"}), 401

    q = (request.args.get("q") or "").strip()
    sort_by = request.args.get("sort", "created_at")
    sort_dir = "ASC" if request.args.get("dir", "desc").lower() == "asc" else "DESC"
    mood = (request.args.get("mood") or "").strip()

    sort_col_map = {
        "title": "s.title COLLATE NOCASE",
        "artist": "s.artist COLLATE NOCASE",
        "duration": "s.duration",
        "play_count": "s.play_count",
        "created_at": "s.created_at",
    }
    order_clause = f"{sort_col_map.get(sort_by, 's.created_at')} {sort_dir}, s.id DESC"

    where_clauses = ["s.user_id = ?"]
    params: List[Any] = [user["id"]]

    if q:
        like_q = f"%{q}%"
        where_clauses.append("(s.title LIKE ? OR s.artist LIKE ? OR s.album LIKE ?)")
        params.extend([like_q, like_q, like_q])

    if mood:
        where_clauses.append("s.mood LIKE ?")
        params.append(f"%{mood}%")

    where_sql = f"WHERE {' AND '.join(where_clauses)}"

    rows = query_all(
        f"""
        SELECT
          s.*,
          CASE WHEN f.song_id IS NOT NULL THEN 1 ELSE 0 END AS is_favorite,
          p.art_1, p.art_2, p.art_3, p.is_procedural
        FROM songs s
        LEFT JOIN favorites f ON f.song_id = s.id AND f.user_id = s.user_id
        LEFT JOIN palettes p ON p.song_id = s.id
        {where_sql}
        ORDER BY {order_clause}
        """,
        params,
    )
    return jsonify({"songs": [_serialize_song(r) for r in rows]})


@songs_bp.route("/api/songs/upload/authorize", methods=["POST"])
@login_required
def authorize_upload():
    """
    Authorize direct client upload to Supabase Storage in user's isolated directory.
    Returns short-lived signed upload URL (PUT) if Supabase is configured.
    """
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    orig_name = (data.get("filename") or "").strip()
    file_size = int(data.get("file_size") or 0)
    mime_type = data.get("mime_type") or "audio/mpeg"

    ext = get_extension(orig_name)
    if ext not in Config.ALLOWED_AUDIO_EXTENSIONS:
        allowed_str = ", ".join(sorted(f".{e}" for e in Config.ALLOWED_AUDIO_EXTENSIONS))
        return jsonify({"error": f"Unsupported format '.{ext}'. Allowed formats: {allowed_str}", "code": "INVALID_FORMAT"}), 400

    if file_size <= 0:
        return jsonify({"error": "File size must be greater than 0 bytes.", "code": "EMPTY_FILE"}), 400

    if file_size > Config.MAX_CONTENT_LENGTH:
        max_mb = Config.MAX_CONTENT_LENGTH // (1024 * 1024)
        return jsonify({"error": f"File exceeds the {max_mb} MB upload limit.", "code": "FILE_TOO_LARGE"}), 413

    if Config.USE_SUPABASE_STORAGE:
        uuid_hex = uuid.uuid4().hex
        safe_stem = secure_filename(orig_name.rsplit(".", 1)[0])[:48] or "track"
        # User-namespaced object path
        storage_path = f"users/{user['id']}/songs/{safe_stem}_{uuid_hex[:12]}.{ext}"

        try:
            signed_info = create_signed_upload_url(storage_path, upsert=False)
            return jsonify({
                "provider": "supabase",
                "method": "PUT",
                "signed_url": signed_info["signed_url"],
                "token": signed_info["token"],
                "storage_path": storage_path,
                "headers": {
                    "Content-Type": mime_type or MIME_BY_EXT.get(ext, "audio/mpeg")
                }
            })
        except Exception as exc:
            return jsonify({"error": f"Failed to authorize cloud storage upload: {str(exc)}", "code": "STORAGE_AUTH_ERROR"}), 502

    # Fallback for local offline development without Supabase credentials
    return jsonify({
        "provider": "local",
        "method": "POST",
        "upload_url": "/api/songs/upload"
    })


@songs_bp.route("/api/songs/upload/complete", methods=["POST"])
@login_required
def complete_upload():
    """
    Finalize direct Supabase upload. Verifies ownership of storage_path,
    extracts metadata, persists record into database, and returns the newly added song.
    """
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    storage_path = (data.get("storage_path") or "").strip()
    orig_name = (data.get("filename") or "track").strip()
    file_size = int(data.get("file_size") or 0)
    duration = float(data.get("duration") or 0.0)
    title = (data.get("title") or "").strip()
    artist = (data.get("artist") or "").strip()
    album = (data.get("album") or "").strip()
    ext = get_extension(orig_name)
    mime_type = data.get("mime_type") or MIME_BY_EXT.get(ext, "audio/mpeg")

    if not storage_path:
        return jsonify({"error": "storage_path is required.", "code": "MISSING_STORAGE_PATH"}), 400

    # Strict ownership verification on storage path
    expected_prefix = f"users/{user['id']}/songs/"
    if not storage_path.startswith(expected_prefix):
        return jsonify({
            "error": "Unauthorized storage path. You cannot register objects outside your private user directory.",
            "code": "FORBIDDEN",
        }), 403

    file_hash = data.get("file_hash") or hashlib.sha256(f"{user['id']}:{storage_path}:{file_size}".encode()).hexdigest()

    existing = query_one(
        "SELECT id, title, artist FROM songs WHERE user_id = ? AND (file_hash = ? OR storage_path = ?)",
        (user["id"], file_hash, storage_path)
    )
    if existing:
        return jsonify({
            "error": f"Duplicate of '{existing['title']}' by {existing['artist']}",
            "code": "DUPLICATE_FILE",
            "song": get_song_by_id(existing["id"], user_id=user["id"])
        }), 409

    meta_title = title or orig_name.rsplit(".", 1)[0]
    meta_artist = artist or "Unknown Artist"
    meta_album = album or "Single"
    cover_filename = None
    cover_storage_path = None

    # Generate procedural cover artwork
    cover_filename, proc_colors = generate_procedural_cover(
        meta_title, meta_artist, Config.COVERS_DIR, file_hash
    )

    if Config.USE_SUPABASE_STORAGE and cover_filename:
        local_cov = Config.COVERS_DIR / cover_filename
        if local_cov.exists():
            cover_storage_path = f"users/{user['id']}/covers/{cover_filename}"
            upload_bytes_direct(cover_storage_path, local_cov.read_bytes(), "image/svg+xml")

    stored_filename = storage_path.split("/")[-1]
    mood_json = json.dumps(["Atmospheric"])

    song_id = execute_sql(
        """
        INSERT INTO songs
          (user_id, title, artist, album, duration, filename, storage_path, cover_filename,
           cover_storage_path, file_hash, file_size, mime_type, mood)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user["id"],
            meta_title,
            meta_artist,
            meta_album,
            duration,
            stored_filename,
            storage_path,
            cover_filename,
            cover_storage_path,
            file_hash,
            file_size,
            mime_type,
            mood_json,
        ),
    )

    if proc_colors:
        execute_sql(
            """
            INSERT INTO palettes (song_id, art_1, art_2, art_3, is_procedural)
            VALUES (?, ?, ?, ?, 1)
            ON CONFLICT(song_id) DO UPDATE SET
              art_1 = EXCLUDED.art_1,
              art_2 = EXCLUDED.art_2,
              art_3 = EXCLUDED.art_3,
              is_procedural = 1
            """,
            (song_id, proc_colors[0], proc_colors[1], proc_colors[2]),
        )

    new_song = get_song_by_id(song_id, user_id=user["id"])
    return jsonify({"song": new_song}), 201


@songs_bp.route("/api/songs/upload", methods=["POST"])
@login_required
def upload_songs():
    """Traditional multipart upload endpoint (scoped to current user)."""
    user = get_current_user()
    files = request.files.getlist("files")
    if not files:
        single = request.files.get("file")
        if single:
            files = [single]

    if not files:
        return jsonify({"error": "No audio files provided in upload request.", "code": "NO_FILES"}), 400

    uploaded = []
    errors = []
    duplicates = []

    for f in files:
        orig_name = f.filename or "track"
        try:
            ext, sha256_hex, size_bytes, raw_bytes = validate_and_hash_upload(f)
        except ValueError as verr:
            errors.append({"filename": orig_name, "error": str(verr)})
            continue

        existing = query_one(
            "SELECT id, title, artist FROM songs WHERE user_id = ? AND file_hash = ?",
            (user["id"], sha256_hex),
        )
        if existing:
            duplicates.append(
                {
                    "filename": orig_name,
                    "existing_song_id": existing["id"],
                    "error": f"Duplicate of '{existing['title']}' by {existing['artist']}",
                }
            )
            continue

        safe_stem = secure_filename(orig_name.rsplit(".", 1)[0])[:48] or "track"
        stored_filename = f"{safe_stem}_{sha256_hex[:12]}.{ext}"
        audio_path = Config.UPLOADS_DIR / stored_filename
        audio_path.write_bytes(raw_bytes)

        storage_path = None
        if Config.USE_SUPABASE_STORAGE:
            target_sp = f"users/{user['id']}/songs/{stored_filename}"
            if upload_bytes_direct(target_sp, raw_bytes, MIME_BY_EXT.get(ext, "audio/mpeg")):
                storage_path = target_sp

        meta = extract_audio_metadata(audio_path, orig_name)
        cover_filename = extract_embedded_cover(audio_path, Config.COVERS_DIR, sha256_hex)
        cover_storage_path = None
        is_proc = 0
        proc_colors = None
        if not cover_filename:
            cover_filename, proc_colors = generate_procedural_cover(
                meta["title"], meta["artist"], Config.COVERS_DIR, sha256_hex
            )
            is_proc = 1

        if Config.USE_SUPABASE_STORAGE and cover_filename:
            cov_p = Config.COVERS_DIR / cover_filename
            if cov_p.exists():
                c_sp = f"users/{user['id']}/covers/{cover_filename}"
                c_ext = cover_filename.rsplit(".", 1)[-1].lower()
                c_mime = "image/svg+xml" if c_ext == "svg" else "image/jpeg"
                if upload_bytes_direct(c_sp, cov_p.read_bytes(), c_mime):
                    cover_storage_path = c_sp

        mime_type = MIME_BY_EXT.get(ext, "audio/mpeg")
        song_id = execute_sql(
            """
            INSERT INTO songs
              (user_id, title, artist, album, duration, filename, storage_path, cover_filename,
               cover_storage_path, file_hash, file_size, mime_type, mood)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user["id"],
                meta["title"],
                meta["artist"],
                meta["album"],
                meta["duration"],
                stored_filename,
                storage_path,
                cover_filename,
                cover_storage_path,
                sha256_hex,
                size_bytes,
                mime_type,
                meta["mood"],
            ),
        )

        if is_proc and proc_colors:
            execute_sql(
                """
                INSERT INTO palettes (song_id, art_1, art_2, art_3, is_procedural)
                VALUES (?, ?, ?, ?, 1)
                ON CONFLICT(song_id) DO UPDATE SET
                  art_1 = EXCLUDED.art_1,
                  art_2 = EXCLUDED.art_2,
                  art_3 = EXCLUDED.art_3,
                  is_procedural = 1
                """,
                (song_id, proc_colors[0], proc_colors[1], proc_colors[2]),
            )

        uploaded.append(get_song_by_id(song_id, user_id=user["id"]))

    if not uploaded and duplicates and not errors:
        return (
            jsonify(
                {
                    "error": duplicates[0]["error"],
                    "code": "DUPLICATE_FILE",
                    "duplicates": duplicates,
                }
            ),
            409,
        )

    if not uploaded and errors:
        return (
            jsonify(
                {
                    "error": errors[0]["error"],
                    "code": "INVALID_AUDIO_FILE",
                    "errors": errors,
                }
            ),
            400,
        )

    return (
        jsonify(
            {
                "song": uploaded[0] if uploaded else None,
                "uploaded": uploaded,
                "duplicates": duplicates,
                "errors": errors,
            }
        ),
        201,
    )


@songs_bp.route("/api/songs/<int:song_id>/stream", methods=["GET"])
def stream_song(song_id: int):
    """Stream audio with ownership verification, HTTP 206 Range support, or 307 signed cloud redirect."""
    user = get_current_user()
    if not user:
        return jsonify({"error": "Authentication required to stream audio.", "code": "AUTH_REQUIRED"}), 401

    # Verify song exists and belongs to the authenticated user
    row = query_one(
        "SELECT filename, mime_type, storage_path, user_id FROM songs WHERE id = ? AND user_id = ?",
        (song_id, user["id"]),
    )
    if not row:
        return jsonify({"error": "Song not found in your private library.", "code": "NOT_FOUND"}), 404

    storage_path = row.get("storage_path")
    if storage_path and Config.USE_SUPABASE_STORAGE:
        signed_url = create_signed_playback_url(storage_path, expires_in=7200)
        if signed_url:
            return redirect(signed_url, code=307)

    target_dir = Config.UPLOADS_DIR
    if not (target_dir / row["filename"]).exists():
        fallback_dir = Config.BASE_DIR / "uploads"
        if (fallback_dir / row["filename"]).exists():
            target_dir = fallback_dir
        else:
            return jsonify({"error": "Audio file is missing from disk or storage.", "code": "FILE_MISSING"}), 404

    response = send_from_directory(
        target_dir,
        row["filename"],
        mimetype=row["mime_type"] or "audio/mpeg",
        conditional=True,
    )
    response.headers["Accept-Ranges"] = "bytes"
    return response


@songs_bp.route("/api/songs/<int:song_id>/cover", methods=["GET"])
def serve_cover(song_id: int):
    """Serve cover artwork directly or redirect to signed Supabase URL if cloud-stored (scoped to authenticated user)."""
    user = get_current_user()
    if not user:
        return jsonify({"error": "Authentication required to view cover artwork.", "code": "AUTH_REQUIRED"}), 401

    row = query_one(
        "SELECT title, artist, file_hash, cover_filename, cover_storage_path FROM songs WHERE id = ? AND user_id = ?",
        (song_id, user["id"]),
    )
    if not row:
        return jsonify({"error": "Cover not found in your private library.", "code": "NOT_FOUND"}), 404

    cover_storage_path = row.get("cover_storage_path")
    if cover_storage_path and Config.USE_SUPABASE_STORAGE:
        signed_url = create_signed_playback_url(cover_storage_path, expires_in=86400)
        if signed_url:
            return redirect(signed_url, code=307)

    cover_filename = row.get("cover_filename")
    target_dir = Config.COVERS_DIR
    if not cover_filename or not (target_dir / cover_filename).exists():
        fallback_dir = Config.BASE_DIR / "covers"
        if cover_filename and (fallback_dir / cover_filename).exists():
            target_dir = fallback_dir
        else:
            cover_filename, _ = generate_procedural_cover(
                row["title"], row["artist"], Config.COVERS_DIR, row["file_hash"]
            )
            execute_sql("UPDATE songs SET cover_filename = ? WHERE id = ?", (cover_filename, song_id))
            target_dir = Config.COVERS_DIR

    ext = cover_filename.rsplit(".", 1)[-1].lower()
    mime_map = {
        "svg": "image/svg+xml",
        "png": "image/png",
        "webp": "image/webp",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
    }
    response = send_from_directory(
        target_dir,
        cover_filename,
        mimetype=mime_map.get(ext, "image/jpeg"),
        conditional=True,
    )
    response.headers["Cache-Control"] = "public, max-age=86400"
    return response


@songs_bp.route("/api/songs/<int:song_id>", methods=["PATCH"])
@login_required
def update_song_metadata(song_id: int):
    """Update a song's title, artist, album, or mood tags."""
    user = get_current_user()
    existing = query_one("SELECT id FROM songs WHERE id = ? AND user_id = ?", (song_id, user["id"]))
    if not existing:
        return jsonify({"error": "Song not found in your private library.", "code": "NOT_FOUND"}), 404

    data = request.get_json(silent=True) or {}
    updates = []
    params = []

    for field in ("title", "artist", "album"):
        if field in data and str(data[field]).strip():
            updates.append(f"{field} = ?")
            params.append(str(data[field]).strip())

    if "mood" in data:
        mood_val = data["mood"]
        if isinstance(mood_val, list):
            mood_str = json.dumps([str(x) for x in mood_val])
        else:
            mood_str = str(mood_val)
        updates.append("mood = ?")
        params.append(mood_str)

    if updates:
        params.extend([song_id, user["id"]])
        execute_sql(f"UPDATE songs SET {', '.join(updates)} WHERE id = ? AND user_id = ?", params)

    return jsonify({"song": get_song_by_id(song_id, user_id=user["id"])})


@songs_bp.route("/api/songs/<int:song_id>", methods=["DELETE"])
@login_required
def delete_song(song_id: int):
    """Delete a song, its database associations, its audio file, and cloud storage objects."""
    user = get_current_user()
    row = query_one(
        "SELECT id, filename, cover_filename, storage_path, cover_storage_path FROM songs WHERE id = ? AND user_id = ?",
        (song_id, user["id"]),
    )
    if not row:
        return jsonify({"error": "Song not found in your private library.", "code": "NOT_FOUND"}), 404

    execute_sql("DELETE FROM songs WHERE id = ? AND user_id = ?", (song_id, user["id"]))

    # Remove from Supabase Storage if cloud-hosted
    if row.get("storage_path") and Config.USE_SUPABASE_STORAGE:
        delete_storage_object(row["storage_path"])
    if row.get("cover_storage_path") and Config.USE_SUPABASE_STORAGE:
        delete_storage_object(row["cover_storage_path"])

    # Remove local audio and cover files if present
    audio_path = Config.UPLOADS_DIR / row["filename"]
    if audio_path.exists():
        try:
            audio_path.unlink()
        except OSError:
            pass

    if row.get("cover_filename"):
        cover_path = Config.COVERS_DIR / row["cover_filename"]
        if cover_path.exists():
            try:
                cover_path.unlink()
            except OSError:
                pass

    return jsonify({"deleted": True, "id": song_id})


@songs_bp.route("/api/songs/rescan", methods=["POST"])
@login_required
def rescan_library():
    """Rescan uploads directory for unindexed audio files."""
    stats = rescan_library_on_disk(Config.UPLOADS_DIR, Config.COVERS_DIR)
    return jsonify({"status": "ok", **stats})


@songs_bp.route("/api/songs/clear", methods=["POST"])
@login_required
def clear_library_route():
    """Clear all songs belonging strictly to the authenticated user."""
    user = get_current_user()
    # Find all songs for this user to remove cloud objects
    rows = query_all("SELECT id, storage_path, cover_storage_path, filename, cover_filename FROM songs WHERE user_id = ?", (user["id"],))
    for r in rows:
        if r.get("storage_path") and Config.USE_SUPABASE_STORAGE:
            delete_storage_object(r["storage_path"])
        if r.get("cover_storage_path") and Config.USE_SUPABASE_STORAGE:
            delete_storage_object(r["cover_storage_path"])
        audio_p = Config.UPLOADS_DIR / r["filename"]
        if audio_p.exists():
            try:
                audio_p.unlink()
            except OSError:
                pass

    execute_sql("DELETE FROM songs WHERE user_id = ?", (user["id"],))
    execute_sql("DELETE FROM playlists WHERE user_id = ?", (user["id"],))
    execute_sql("DELETE FROM favorites WHERE user_id = ?", (user["id"],))
    execute_sql("DELETE FROM history WHERE user_id = ?", (user["id"],))
    return jsonify({"status": "ok", "cleared": True})
