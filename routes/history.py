"""Play history & Personal Discover smart aggregation REST API scoped to authenticated user."""
from flask import Blueprint, jsonify, request
from database.db import execute_sql, query_all, query_one
from routes.songs import _serialize_song
from services.auth import get_current_user, login_required

history_bp = Blueprint("history", __name__)


@history_bp.route("/api/history", methods=["GET"])
def get_history():
    """Return chronological list of recently played songs for the user."""
    user = get_current_user()
    if not user:
        return jsonify({"history": [], "error": "Authentication required.", "code": "AUTH_REQUIRED"}), 401

    rows = query_all(
        """
        SELECT
          s.*,
          lh.played_at,
          CASE WHEN f.song_id IS NOT NULL THEN 1 ELSE 0 END AS is_favorite,
          p.art_1, p.art_2, p.art_3, p.is_procedural
        FROM (
          SELECT song_id, MAX(played_at) AS played_at
          FROM history
          WHERE user_id = ?
          GROUP BY song_id
        ) lh
        JOIN songs s ON s.id = lh.song_id AND s.user_id = ?
        LEFT JOIN favorites f ON f.song_id = s.id AND f.user_id = ?
        LEFT JOIN palettes p ON p.song_id = s.id
        ORDER BY lh.played_at DESC
        LIMIT 50
        """,
        (user["id"], user["id"], user["id"]),
    )
    return jsonify({"history": [_serialize_song(r) for r in rows]})


@history_bp.route("/api/history", methods=["POST"])
@login_required
def record_play():
    """Record a track play event and increment play_count for user's track."""
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    song_id = data.get("song_id")
    if not song_id:
        return jsonify({"error": "song_id is required.", "code": "MISSING_SONG_ID"}), 400

    song = query_one("SELECT id FROM songs WHERE id = ? AND user_id = ?", (int(song_id), user["id"]))
    if not song:
        return jsonify({"error": "Song not found in your private library.", "code": "NOT_FOUND"}), 404

    execute_sql("INSERT INTO history (user_id, song_id) VALUES (?, ?)", (user["id"], int(song_id)))
    execute_sql(
        """
        UPDATE songs
        SET play_count = play_count + 1,
            last_played_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
        WHERE id = ? AND user_id = ?
        """,
        (int(song_id), user["id"]),
    )
    updated = query_one("SELECT play_count, last_played_at FROM songs WHERE id = ? AND user_id = ?", (int(song_id), user["id"]))
    return jsonify(
        {
            "recorded": True,
            "song_id": int(song_id),
            "play_count": updated["play_count"] if updated else 1,
        }
    )


@history_bp.route("/api/history", methods=["DELETE"])
@login_required
def clear_history():
    """Clear listening history for current user."""
    user = get_current_user()
    execute_sql("DELETE FROM history WHERE user_id = ?", (user["id"],))
    return jsonify({"cleared": True})


@history_bp.route("/api/discover", methods=["GET"])
def get_discover_data():
    """Build Discover smart sections strictly from the user's own uploaded library."""
    user = get_current_user()
    if not user:
        return jsonify({"error": "Authentication required.", "code": "AUTH_REQUIRED"}), 401

    most_played_rows = query_all(
        """
        SELECT
          s.*,
          CASE WHEN f.song_id IS NOT NULL THEN 1 ELSE 0 END AS is_favorite,
          p.art_1, p.art_2, p.art_3, p.is_procedural
        FROM songs s
        LEFT JOIN favorites f ON f.song_id = s.id AND f.user_id = s.user_id
        LEFT JOIN palettes p ON p.song_id = s.id
        WHERE s.user_id = ?
        ORDER BY s.play_count DESC, s.created_at DESC
        LIMIT 8
        """,
        (user["id"],),
    )

    forgotten_rows = query_all(
        """
        SELECT
          s.*,
          CASE WHEN f.song_id IS NOT NULL THEN 1 ELSE 0 END AS is_favorite,
          p.art_1, p.art_2, p.art_3, p.is_procedural
        FROM songs s
        LEFT JOIN favorites f ON f.song_id = s.id AND f.user_id = s.user_id
        LEFT JOIN palettes p ON p.song_id = s.id
        WHERE s.user_id = ?
        ORDER BY s.play_count ASC, CASE WHEN s.last_played_at IS NULL THEN 0 ELSE 1 END ASC, s.last_played_at ASC, s.created_at ASC
        LIMIT 8
        """,
        (user["id"],),
    )

    ambient_rows = query_all(
        """
        SELECT
          s.*,
          CASE WHEN f.song_id IS NOT NULL THEN 1 ELSE 0 END AS is_favorite,
          p.art_1, p.art_2, p.art_3, p.is_procedural
        FROM songs s
        LEFT JOIN favorites f ON f.song_id = s.id AND f.user_id = s.user_id
        LEFT JOIN palettes p ON p.song_id = s.id
        WHERE s.user_id = ? AND (s.mood LIKE ? OR s.mood LIKE ? OR s.mood LIKE ?)
        ORDER BY s.created_at DESC
        LIMIT 8
        """,
        (user["id"], "%Atmospheric%", "%Chill%", "%Ambient%"),
    )

    recent_rows = query_all(
        """
        SELECT
          s.*,
          CASE WHEN f.song_id IS NOT NULL THEN 1 ELSE 0 END AS is_favorite,
          p.art_1, p.art_2, p.art_3, p.is_procedural
        FROM songs s
        LEFT JOIN favorites f ON f.song_id = s.id AND f.user_id = s.user_id
        LEFT JOIN palettes p ON p.song_id = s.id
        WHERE s.user_id = ?
        ORDER BY s.created_at DESC
        LIMIT 8
        """,
        (user["id"],),
    )

    sections = [
        {
            "id": "on-repeat",
            "title": "On Heavy Rotation",
            "subtitle": "Your most frequent crystal resonance",
            "songs": [_serialize_song(r) for r in most_played_rows],
        },
        {
            "id": "rediscover",
            "title": "Time Capsule",
            "subtitle": "Gems in your library waiting to be rediscovered",
            "songs": [_serialize_song(r) for r in forgotten_rows],
        },
        {
            "id": "atmospheric",
            "title": "Atmospheric Frequencies",
            "subtitle": "Immersive tones and acoustic soundscapes",
            "songs": [_serialize_song(r) for r in (ambient_rows or recent_rows)],
        },
        {
            "id": "recent-additions",
            "title": "Recently Added",
            "subtitle": "Fresh frequencies in your crystal collection",
            "songs": [_serialize_song(r) for r in recent_rows],
        },
    ]

    return jsonify({"sections": [s for s in sections if s["songs"]]})
