"""
Authentication routes for multi-user registration, login, logout, and session check.
"""
import logging
from flask import Blueprint, jsonify, request, session
from database.db import DEFAULT_DEMO_USER_ID, query_one
from services.auth import (
    authenticate_user,
    generate_auth_token,
    get_current_user,
    login_required,
    register_user,
)

logger = logging.getLogger(__name__)

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/api/auth/register", methods=["POST"])
def register():
    """Register a new user account and log in."""
    data = request.get_json(silent=True) or {}
    email = data.get("email", "")
    password = data.get("password", "")
    display_name = data.get("display_name", "")

    try:
        user = register_user(email=email, password=password, display_name=display_name)
    except ValueError as exc:
        return jsonify({"error": str(exc), "code": "VALIDATION_ERROR"}), 400
    except Exception as exc:
        logger.exception("Failed to register user: %s", exc)
        return jsonify({"error": "Failed to create account. Please try again.", "code": "SERVER_ERROR"}), 500

    session["user_id"] = user["id"]
    session.permanent = True
    token = generate_auth_token(user["id"])

    return jsonify({
        "status": "success",
        "message": f"Welcome to Resonance, {user['display_name']}!",
        "user": user,
        "token": token,
    }), 201


@auth_bp.route("/api/auth/login", methods=["POST"])
def login():
    """Authenticate with email and password."""
    data = request.get_json(silent=True) or {}
    email = data.get("email", "")
    password = data.get("password", "")

    if not email or not password:
        return jsonify({"error": "Email and password are required.", "code": "MISSING_CREDENTIALS"}), 400

    user = authenticate_user(email=email, password=password)
    if not user:
        return jsonify({"error": "Invalid email or password.", "code": "INVALID_CREDENTIALS"}), 401

    session["user_id"] = user["id"]
    session.permanent = True
    token = generate_auth_token(user["id"])

    return jsonify({
        "status": "success",
        "message": f"Welcome back, {user['display_name']}!",
        "user": user,
        "token": token,
    })


@auth_bp.route("/api/auth/demo", methods=["POST"])
def demo_login():
    """Fast login as the seeded demo user for local exploration or quick testing."""
    user = query_one(
        "SELECT id, email, display_name, avatar_url, created_at FROM users WHERE id = ?",
        (DEFAULT_DEMO_USER_ID,),
    )
    if not user:
        return jsonify({"error": "Demo account is not available.", "code": "DEMO_UNAVAILABLE"}), 404

    session["user_id"] = user["id"]
    session.permanent = True
    token = generate_auth_token(user["id"])

    return jsonify({
        "status": "success",
        "message": "Signed in as Demo Listener.",
        "user": user,
        "token": token,
    })


@auth_bp.route("/api/auth/logout", methods=["POST"])
def logout():
    """Clear session and log user out."""
    session.pop("user_id", None)
    session.clear()
    return jsonify({"status": "success", "message": "Successfully signed out."})


@auth_bp.route("/api/auth/me", methods=["GET"])
def me():
    """Get currently logged-in user profile."""
    user = get_current_user()
    if not user:
        return jsonify({"user": None, "authenticated": False}), 200

    return jsonify({
        "user": {
            "id": user["id"],
            "email": user["email"],
            "display_name": user["display_name"],
            "avatar_url": user.get("avatar_url"),
            "created_at": user.get("created_at"),
        },
        "authenticated": True,
    })
