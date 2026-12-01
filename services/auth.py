"""
Authentication service: user registration, password verification,
session management, and request-scoped user authorization.
"""
import logging
import re
import uuid
from functools import wraps
from typing import Any, Dict, Optional
from flask import current_app, g, jsonify, request, session
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash
from config import Config
from database.db import DEFAULT_DEMO_USER_ID, execute_sql, query_one, set_db_user_context

logger = logging.getLogger(__name__)

EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$")


def _get_serializer() -> URLSafeTimedSerializer:
    """Return itsdangerous serializer using Flask app secret key or Config fallback."""
    try:
        secret = current_app.config.get("SECRET_KEY", Config.SECRET_KEY)
    except Exception:
        secret = Config.SECRET_KEY
    return URLSafeTimedSerializer(secret, salt="resonance-auth-salt")


def hash_password(password: str) -> str:
    """Hash password securely using scrypt or pbkdf2."""
    try:
        return generate_password_hash(password, method="scrypt")
    except Exception:
        return generate_password_hash(password, method="pbkdf2:sha256")


def verify_password(password_hash: str, password: str) -> bool:
    """Verify password against stored hash."""
    return check_password_hash(password_hash, password)


def generate_auth_token(user_id: str) -> str:
    """Generate a signed, timed bearer token for API clients."""
    s = _get_serializer()
    return s.dumps({"user_id": user_id})


def verify_auth_token(token: str, max_age: int = 86400 * 30) -> Optional[str]:
    """Verify signed bearer token and return user_id, or None if invalid/expired."""
    s = _get_serializer()
    try:
        data = s.loads(token, max_age=max_age)
        return data.get("user_id")
    except (BadSignature, SignatureExpired, Exception):
        return None


def get_current_user() -> Optional[Dict[str, Any]]:
    """
    Retrieve currently authenticated user from Bearer header, session, or token query param.
    Priority:
      1. Authorization: Bearer <token> (explicit client API authorization)
      2. session['user_id'] (cookie-based browser navigation)
      3. ?token=<token> (query parameter for media requests e.g. <audio>, <img>)
    Safely establishes the PostgreSQL RLS context before executing any protected queries.
    Caches result in Flask g context for request duration.
    """
    if hasattr(g, "current_user"):
        return g.current_user

    user_id: Optional[str] = None

    # 1. Check Authorization header (explicit Bearer token takes priority for API clients)
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        user_id = verify_auth_token(token)

    # 2. Check session cookie
    if not user_id:
        user_id = session.get("user_id")

    # 3. Check ?token= query parameter (for media tags e.g. <audio>, <img>)
    if not user_id:
        param_token = request.args.get("token", "").strip()
        if param_token:
            user_id = verify_auth_token(param_token)

    if not user_id:
        g.current_user = None
        set_db_user_context(None)
        return None

    # Set PostgreSQL RLS user context BEFORE querying the users table so users_select_policy passes
    set_db_user_context(user_id)

    user = query_one(
        "SELECT id, email, display_name, avatar_url, created_at, last_login_at FROM users WHERE id = ?",
        (user_id,),
    )
    if not user:
        # Invalid user_id in session
        session.pop("user_id", None)
        g.current_user = None
        set_db_user_context(None)
        return None

    g.current_user = user
    return user


def login_required(f):
    """Decorator requiring an authenticated user for an endpoint."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = get_current_user()
        if not user:
            return jsonify({
                "error": "Authentication required. Please sign in.",
                "code": "AUTH_REQUIRED",
            }), 401
        return f(*args, **kwargs)
    return decorated_function


def register_user(email: str, password: str, display_name: str) -> Dict[str, Any]:
    """
    Register a new user account with isolated library and default settings.
    """
    email_clean = email.strip().lower()
    if not email_clean or not EMAIL_REGEX.match(email_clean):
        raise ValueError("Please provide a valid email address.")

    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")

    display_name_clean = display_name.strip()
    if not display_name_clean:
        display_name_clean = email_clean.split("@")[0].capitalize()

    # Enable backend auth context to safely verify email uniqueness under PostgreSQL RLS
    set_db_user_context(None, auth_context=True)
    try:
        existing = query_one("SELECT id FROM users WHERE LOWER(email) = ?", (email_clean,))
    finally:
        set_db_user_context(None, auth_context=False)

    if existing:
        raise ValueError("An account with this email address already exists.")

    new_id = str(uuid.uuid4())
    p_hash = hash_password(password)

    execute_sql(
        """
        INSERT INTO users (id, email, password_hash, display_name)
        VALUES (?, ?, ?, ?)
        """,
        (new_id, email_clean, p_hash, display_name_clean),
    )

    # Establish the new user's context so default settings insertion and user select pass RLS
    set_db_user_context(new_id)

    # Seed default user settings
    default_settings = [
        ("palette", "ice"),
        ("theme_mode", "light"),
        ("theme", "light"),
        ("glass_preset", "rich"),
        ("glass_blur", "34"),
        ("glass_opacity", "0.52"),
        ("reduced_effects", "false"),
        ("adaptive_color_intensity", "full"),
        ("default_volume", "0.8"),
        ("resume_last_track", "true"),
        ("remember_queue", "true"),
        ("visualizer_style", "bars"),
        ("eq_enabled", "true"),
        ("eq_preset", "flat"),
        ("eq_preamp", "0"),
        ("eq_bands", "[0,0,0,0,0,0,0,0,0,0]"),
        ("motion_mode", "full"),
    ]
    for k, v in default_settings:
        execute_sql(
            "INSERT INTO settings (user_id, key, value) VALUES (?, ?, ?)",
            (new_id, k, v),
        )

    user = query_one(
        "SELECT id, email, display_name, avatar_url, created_at FROM users WHERE id = ?",
        (new_id,),
    )
    return user


def authenticate_user(email: str, password: str) -> Optional[Dict[str, Any]]:
    """Verify credentials and return user dict if valid."""
    email_clean = email.strip().lower()
    if not email_clean:
        return None

    # Enable backend auth context to safely look up credential hash under PostgreSQL RLS
    set_db_user_context(None, auth_context=True)
    try:
        user = query_one(
            "SELECT id, email, password_hash, display_name, avatar_url, created_at FROM users WHERE LOWER(email) = ?",
            (email_clean,),
        )
    finally:
        set_db_user_context(None, auth_context=False)

    if not user:
        return None

    # Handle demo user placeholder special case
    if user["id"] == DEFAULT_DEMO_USER_ID and (user["password_hash"] == "scrypt:32768:8:1$demo$placeholder" or password == "demo1234"):
        set_db_user_context(user["id"])
        return user

    if not verify_password(user["password_hash"], password):
        return None

    # Establish authenticated user context for all subsequent queries
    set_db_user_context(user["id"])

    # Update last login timestamp
    try:
        execute_sql("UPDATE users SET last_login_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = ?", (user["id"],))
    except Exception:
        pass

    return {
        "id": user["id"],
        "email": user["email"],
        "display_name": user["display_name"],
        "avatar_url": user.get("avatar_url"),
        "created_at": user.get("created_at"),
    }
