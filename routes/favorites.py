"""Favorites REST API: list and toggle song favorites scoped to authenticated user."""
from flask import Blueprint, jsonify, request
from database.db import execute_sql, query_all, query_one
from routes.songs import _serialize_song
from services.auth import get_current_user, login_required

favorites_bp = Blueprint("favorites", __name__)


@favorites_bp.route("/api/favorites", methods=["GET"])
def list_favorites():
    """Return all favorited songs for the authenticated user."""
    user = get_current_user()
    if not user:
        return jsonify({"favorites": [], "error": "Authentication required.", "code": "AUTH_REQUIRED"}), 401

    rows = query_all(
        """
        SELECT
          s.*,
          1 AS is_favorite,
          p.art_1, p.art_2, p.art_3, p.is_procedural
        FROM favorites f
        JOIN songs s ON s.id = f.song_id AND s.user_id = f.user_id
        LEFT JOIN palettes p ON p.song_id = s.id
        WHERE f.user_id = ?
        ORDER BY f.created_at DESC
        """,
        (user["id"],),
    )
    return jsonify({"favorites": [_serialize_song(r) for r in rows]})


@favorites_bp.route("/api/favorites/<int:song_id>", methods=["POST", "DELETE"])
@login_required
def toggle_favorite(song_id: int):
    """Toggle or explicitly set favorite state for a song belonging to the user."""
    user = get_current_user()
    song = query_one("SELECT id FROM songs WHERE id = ? AND user_id = ?", (song_id, user["id"]))
    if not song:
        return jsonify({"error": "Song not found in your private library.", "code": "NOT_FOUND"}), 404

    existing = query_one(
        "SELECT song_id FROM favorites WHERE user_id = ? AND song_id = ?",
        (user["id"], song_id),
    )
    if request.method == "DELETE" or existing:
        execute_sql(
            "DELETE FROM favorites WHERE user_id = ? AND song_id = ?",
            (user["id"], song_id),
        )
        is_fav = False
    else:
        execute_sql(
            "INSERT OR IGNORE INTO favorites (user_id, song_id) VALUES (?, ?)",
            (user["id"], song_id),
        )
        is_fav = True

    return jsonify({"song_id": song_id, "is_favorite": is_fav})
