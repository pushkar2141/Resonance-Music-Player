"""Playlists REST API: CRUD, add/remove tracks, reorder tracks, and 2x2 mosaic covers scoped to user."""
from typing import Any, Dict, List
from flask import Blueprint, jsonify, request
from database.db import execute_sql, get_db, query_all, query_one
from routes.songs import _serialize_song
from services.auth import get_current_user, login_required

playlists_bp = Blueprint("playlists", __name__)


def _serialize_playlist_summary(pl_row: Dict[str, Any]) -> Dict[str, Any]:
    """Attach track count and first 4 cover URLs for 2x2 mosaic artwork."""
    pid = pl_row["id"]
    song_rows = query_all(
        """
        SELECT s.id
        FROM playlist_songs ps
        JOIN songs s ON s.id = ps.song_id
        WHERE ps.playlist_id = ?
        ORDER BY ps.position ASC, ps.id ASC
        """,
        (pid,),
    )
    covers = [f"/api/songs/{r['id']}/cover" for r in song_rows[:4]]
    return {
        "id": pid,
        "user_id": pl_row.get("user_id"),
        "name": pl_row["name"],
        "description": pl_row["description"] or "",
        "song_count": len(song_rows),
        "mosaic_covers": covers,
        "created_at": pl_row["created_at"],
        "updated_at": pl_row["updated_at"],
    }


@playlists_bp.route("/api/playlists", methods=["GET"])
def list_playlists():
    """Return all playlists belonging to the authenticated user in a single query."""
    user = get_current_user()
    if not user:
        return jsonify({"playlists": [], "error": "Authentication required.", "code": "AUTH_REQUIRED"}), 401

    rows = query_all(
        """
        SELECT
          p.id,
          p.user_id,
          p.name,
          p.description,
          p.created_at,
          p.updated_at,
          s.id AS track_song_id
        FROM playlists p
        LEFT JOIN playlist_songs ps ON ps.playlist_id = p.id
        LEFT JOIN songs s ON s.id = ps.song_id AND s.user_id = p.user_id
        WHERE p.user_id = ?
        ORDER BY p.updated_at DESC, p.id DESC, ps.position ASC, ps.id ASC
        """,
        (user["id"],),
    )

    playlists_map: Dict[int, Dict[str, Any]] = {}
    ordered_playlists: List[Dict[str, Any]] = []
    for r in rows:
        pid = r["id"]
        if pid not in playlists_map:
            item = {
                "id": pid,
                "user_id": r.get("user_id"),
                "name": r["name"],
                "description": r["description"] or "",
                "song_count": 0,
                "mosaic_covers": [],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            playlists_map[pid] = item
            ordered_playlists.append(item)
        sid = r.get("track_song_id")
        if sid is not None:
            item = playlists_map[pid]
            item["song_count"] += 1
            if len(item["mosaic_covers"]) < 4:
                item["mosaic_covers"].append(f"/api/songs/{sid}/cover")

    return jsonify({"playlists": ordered_playlists})


@playlists_bp.route("/api/playlists", methods=["POST"])
@login_required
def create_playlist():
    """Create a new playlist for the authenticated user."""
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    description = (data.get("description") or "").strip()
    if not name:
        return jsonify({"error": "Playlist name is required.", "code": "INVALID_NAME"}), 400

    pid = execute_sql(
        "INSERT INTO playlists (user_id, name, description) VALUES (?, ?, ?)",
        (user["id"], name[:80], description[:240]),
    )
    row = query_one("SELECT * FROM playlists WHERE id = ? AND user_id = ?", (pid, user["id"]))
    return jsonify({"playlist": _serialize_playlist_summary(row)}), 201


@playlists_bp.route("/api/playlists/<int:playlist_id>", methods=["GET"])
def get_playlist_detail(playlist_id: int):
    """Return a playlist along with its ordered songs for the authenticated user."""
    user = get_current_user()
    if not user:
        return jsonify({"error": "Authentication required.", "code": "AUTH_REQUIRED"}), 401

    row = query_one("SELECT * FROM playlists WHERE id = ? AND user_id = ?", (playlist_id, user["id"]))
    if not row:
        return jsonify({"error": "Playlist not found in your private library.", "code": "NOT_FOUND"}), 404

    song_rows = query_all(
        """
        SELECT
          s.*,
          ps.position,
          CASE WHEN f.song_id IS NOT NULL THEN 1 ELSE 0 END AS is_favorite,
          p.art_1, p.art_2, p.art_3, p.is_procedural
        FROM playlist_songs ps
        JOIN songs s ON s.id = ps.song_id AND s.user_id = ?
        LEFT JOIN favorites f ON f.song_id = s.id AND f.user_id = ?
        LEFT JOIN palettes p ON p.song_id = s.id
        WHERE ps.playlist_id = ?
        ORDER BY ps.position ASC, ps.id ASC
        """,
        (user["id"], user["id"], playlist_id),
    )
    songs_serialized = [_serialize_song(r) for r in song_rows]
    summary = {
        "id": row["id"],
        "user_id": row.get("user_id"),
        "name": row["name"],
        "description": row["description"] or "",
        "song_count": len(songs_serialized),
        "mosaic_covers": [f"/api/songs/{s['id']}/cover" for s in songs_serialized[:4]],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "songs": songs_serialized,
    }
    return jsonify({"playlist": summary})


@playlists_bp.route("/api/playlists/<int:playlist_id>", methods=["PATCH", "PUT"])
@login_required
def update_playlist(playlist_id: int):
    """Rename or update description of a playlist belonging to user."""
    user = get_current_user()
    row = query_one("SELECT * FROM playlists WHERE id = ? AND user_id = ?", (playlist_id, user["id"]))
    if not row:
        return jsonify({"error": "Playlist not found in your private library.", "code": "NOT_FOUND"}), 404

    data = request.get_json(silent=True) or {}
    name = (data.get("name") or row["name"]).strip()
    description = (data.get("description") if "description" in data else row["description"] or "").strip()

    execute_sql(
        """
        UPDATE playlists
        SET name = ?, description = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
        WHERE id = ? AND user_id = ?
        """,
        (name[:80], description[:240], playlist_id, user["id"]),
    )
    updated = query_one("SELECT * FROM playlists WHERE id = ? AND user_id = ?", (playlist_id, user["id"]))
    return jsonify({"playlist": _serialize_playlist_summary(updated)})


@playlists_bp.route("/api/playlists/<int:playlist_id>", methods=["DELETE"])
@login_required
def delete_playlist(playlist_id: int):
    """Delete a playlist belonging to the authenticated user."""
    user = get_current_user()
    row = query_one("SELECT id FROM playlists WHERE id = ? AND user_id = ?", (playlist_id, user["id"]))
    if not row:
        return jsonify({"error": "Playlist not found in your private library.", "code": "NOT_FOUND"}), 404

    execute_sql("DELETE FROM playlists WHERE id = ? AND user_id = ?", (playlist_id, user["id"]))
    return jsonify({"deleted": True, "id": playlist_id})


@playlists_bp.route("/api/playlists/<int:playlist_id>/tracks", methods=["POST"])
@playlists_bp.route("/api/playlists/<int:playlist_id>/songs", methods=["POST"])
@login_required
def add_track_to_playlist(playlist_id: int):
    """Add one or more songs to a playlist, verifying song ownership."""
    user = get_current_user()
    pl = query_one("SELECT id FROM playlists WHERE id = ? AND user_id = ?", (playlist_id, user["id"]))
    if not pl:
        return jsonify({"error": "Playlist not found in your private library.", "code": "NOT_FOUND"}), 404

    data = request.get_json(silent=True) or {}
    song_ids: List[int] = []
    if "song_id" in data:
        song_ids.append(int(data["song_id"]))
    if "song_ids" in data and isinstance(data["song_ids"], list):
        song_ids.extend(int(x) for x in data["song_ids"])

    if not song_ids:
        return jsonify({"error": "No song_id provided.", "code": "MISSING_SONG_ID"}), 400

    max_pos_row = query_one(
        "SELECT COALESCE(MAX(position), -1) AS max_pos FROM playlist_songs WHERE playlist_id = ?",
        (playlist_id,),
    )
    next_pos = (max_pos_row["max_pos"] if max_pos_row else -1) + 1

    added = 0
    for sid in song_ids:
        # Verify that song belongs to user
        s_check = query_one("SELECT id FROM songs WHERE id = ? AND user_id = ?", (sid, user["id"]))
        if not s_check:
            continue

        existing = query_one(
            "SELECT id FROM playlist_songs WHERE playlist_id = ? AND song_id = ?",
            (playlist_id, sid),
        )
        if not existing:
            execute_sql(
                "INSERT INTO playlist_songs (playlist_id, song_id, position) VALUES (?, ?, ?)",
                (playlist_id, sid, next_pos),
            )
            next_pos += 1
            added += 1

    execute_sql(
        "UPDATE playlists SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = ? AND user_id = ?",
        (playlist_id, user["id"]),
    )
    return jsonify({"added": added, "playlist_id": playlist_id})


@playlists_bp.route("/api/playlists/<int:playlist_id>/tracks/<int:song_id>", methods=["DELETE"])
@playlists_bp.route("/api/playlists/<int:playlist_id>/songs/<int:song_id>", methods=["DELETE"])
@login_required
def remove_track_from_playlist(playlist_id: int, song_id: int):
    """Remove a song from a playlist belonging to user."""
    user = get_current_user()
    pl = query_one("SELECT id FROM playlists WHERE id = ? AND user_id = ?", (playlist_id, user["id"]))
    if not pl:
        return jsonify({"error": "Playlist not found in your private library.", "code": "NOT_FOUND"}), 404

    execute_sql(
        "DELETE FROM playlist_songs WHERE playlist_id = ? AND song_id = ?",
        (playlist_id, song_id),
    )
    execute_sql(
        "UPDATE playlists SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = ? AND user_id = ?",
        (playlist_id, user["id"]),
    )
    return jsonify({"removed": True, "playlist_id": playlist_id, "song_id": song_id})


@playlists_bp.route("/api/playlists/<int:playlist_id>/reorder", methods=["PUT", "POST"])
@login_required
def reorder_playlist_tracks(playlist_id: int):
    """Update the ordered list of song_ids in a playlist belonging to user."""
    user = get_current_user()
    pl = query_one("SELECT id FROM playlists WHERE id = ? AND user_id = ?", (playlist_id, user["id"]))
    if not pl:
        return jsonify({"error": "Playlist not found in your private library.", "code": "NOT_FOUND"}), 404

    data = request.get_json(silent=True) or {}
    song_ids = data.get("song_ids") or []
    if not isinstance(song_ids, list):
        return jsonify({"error": "song_ids must be an array.", "code": "INVALID_ORDER"}), 400

    for idx, sid in enumerate(song_ids):
        execute_sql(
            "UPDATE playlist_songs SET position = ? WHERE playlist_id = ? AND song_id = ?",
            (idx, playlist_id, int(sid)),
        )
    execute_sql(
        "UPDATE playlists SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = ? AND user_id = ?",
        (playlist_id, user["id"]),
    )
    db = get_db()
    if hasattr(db, "commit"):
        try:
            db.commit()
        except Exception:
            pass
    return jsonify({"reordered": True, "playlist_id": playlist_id})
