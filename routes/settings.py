"""Settings REST API: persist Appearance, Playback, Visualizer, Equalizer, and Motion settings per user."""
from flask import Blueprint, jsonify, request
from database.db import DEFAULT_DEMO_USER_ID, execute_sql, get_db, query_all
from services.auth import get_current_user

settings_bp = Blueprint("settings", __name__)


@settings_bp.route("/api/settings", methods=["GET"])
def get_settings():
    """Return key-value settings for the authenticated user (or default demo user)."""
    user = get_current_user()
    user_id = user["id"] if user else DEFAULT_DEMO_USER_ID

    rows = query_all("SELECT key, value FROM settings WHERE user_id = ?", (user_id,))
    settings_dict = {r["key"]: r["value"] for r in rows}

    # Ensure baseline defaults exist
    defaults = {
        "palette": "ice",
        "theme_mode": "light",
        "theme": "light",
        "glass_preset": "rich",
        "glass_blur": "34",
        "glass_opacity": "0.52",
        "reduced_effects": "false",
        "adaptive_color_intensity": "full",
        "default_volume": "0.8",
        "resume_last_track": "true",
        "remember_queue": "true",
        "visualizer_style": "bars",
        "eq_enabled": "true",
        "eq_preset": "flat",
        "eq_preamp": "0",
        "eq_bands": "[0,0,0,0,0,0,0,0,0,0]",
        "motion_mode": "full",
    }
    for k, v in defaults.items():
        if k not in settings_dict:
            settings_dict[k] = v

    return jsonify({"settings": settings_dict})


@settings_bp.route("/api/settings", methods=["PUT", "POST", "PATCH"])
def update_settings():
    """Update settings for the authenticated user (or local SQLite demo user)."""
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    if "settings" in data and isinstance(data["settings"], dict):
        payload = data["settings"]
    else:
        payload = data

    if not user:
        # Guest preferences are persisted client-side in localStorage;
        # only write to DB if the fallback demo user exists in users.
        from database.db import query_one
        demo_exists = query_one("SELECT id FROM users WHERE id = ?", (DEFAULT_DEMO_USER_ID,))
        if not demo_exists:
            clean_payload = {
                k: (v if isinstance(v, str) else str(v))
                for k, v in payload.items()
                if isinstance(k, str)
            }
            return jsonify({"settings": clean_payload})
        user_id = DEFAULT_DEMO_USER_ID
    else:
        user_id = user["id"]

    for k, v in payload.items():
        if not isinstance(k, str):
            continue
        val_str = v if isinstance(v, str) else str(v)
        execute_sql(
            """
            INSERT INTO settings (user_id, key, value, updated_at)
            VALUES (?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
            ON CONFLICT(user_id, key) DO UPDATE SET
              value = excluded.value,
              updated_at = excluded.updated_at
            """,
            (user_id, k, val_str),
            commit=False,
        )
    db = get_db()
    if hasattr(db, "commit"):
        db.commit()

    rows = query_all("SELECT key, value FROM settings WHERE user_id = ?", (user_id,))
    return jsonify({"settings": {r["key"]: r["value"] for r in rows}})
