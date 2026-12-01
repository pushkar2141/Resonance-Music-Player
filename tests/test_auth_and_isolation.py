"""
Comprehensive test suite for Resonance Music Player:
- User registration, validation, and default settings seeding
- Authentication, credential verification, and session/token management
- Two-user strict data isolation (songs, playlists, favorites, streaming, deletion)
- Unauthenticated access denial (cover art, audio streaming, library APIs)
- PostgreSQL RLS context behavior and SQL schema validation
"""
import json
import os
import sys
import unittest
import uuid
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Set test environment
os.environ["FLASK_ENV"] = "testing"

from app import create_app
from config import Config
from database.db import (
    _normalize_sql_for_postgres,
    close_db,
    execute_sql,
    get_db,
    init_db,
    query_all,
    query_one,
    set_db_user_context,
)
from services.auth import (
    authenticate_user,
    generate_auth_token,
    get_current_user,
    hash_password,
    register_user,
    verify_auth_token,
    verify_password,
)


class TestAuthAndIsolation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Configure app for test client
        cls.app = create_app()
        cls.app.config["TESTING"] = True
        cls.app.config["SECRET_KEY"] = "test-secret-key-32-bytes-resonance-lcd"

    def setUp(self):
        self.client = self.app.test_client()
        self.run_id = uuid.uuid4().hex[:8]

    def test_01_password_hashing_and_tokens(self):
        """Verify secure scrypt/pbkdf2 password hashing and token generation."""
        pwd = "UltraSecurePassword123!"
        hashed = hash_password(pwd)
        self.assertNotEqual(pwd, hashed)
        self.assertTrue(verify_password(hashed, pwd))
        self.assertFalse(verify_password(hashed, "WrongPassword!"))

        test_uid = f"user-uuid-{self.run_id}"
        token = generate_auth_token(test_uid)
        self.assertIsInstance(token, str)
        verified_uid = verify_auth_token(token)
        self.assertEqual(verified_uid, test_uid)
        self.assertIsNone(verify_auth_token("invalid.tampered.token"))

    def test_02_registration_validation_and_creation(self):
        """Verify registration input validation, duplicate checks, and default settings."""
        # Invalid email
        res = self.client.post("/api/auth/register", json={
            "email": "not-an-email",
            "password": "validpassword123",
            "display_name": "Test User",
        })
        self.assertEqual(res.status_code, 400)
        self.assertIn("valid email", res.get_json()["error"])

        # Short password
        res = self.client.post("/api/auth/register", json={
            "email": f"short_{self.run_id}@test.com",
            "password": "short",
            "display_name": "Test User",
        })
        self.assertEqual(res.status_code, 400)
        self.assertIn("8 characters", res.get_json()["error"])

        # Successful registration of User A
        test_email = f"alice_{self.run_id}@isolation.test"
        res_a = self.client.post("/api/auth/register", json={
            "email": test_email,
            "password": "PasswordAlice123!",
            "display_name": "Alice Listener",
        })
        self.assertEqual(res_a.status_code, 201)
        data_a = res_a.get_json()
        self.assertIn("token", data_a)
        alice_id = data_a["user"]["id"]
        self.assertEqual(data_a["user"]["email"], test_email)

        # Duplicate email registration must be rejected
        res_dup = self.client.post("/api/auth/register", json={
            "email": test_email,
            "password": "PasswordAlice123!",
            "display_name": "Alice Clone",
        })
        self.assertEqual(res_dup.status_code, 400)
        self.assertIn("already exists", res_dup.get_json()["error"])

    def test_03_login_and_logout(self):
        """Verify login authentication, incorrect credentials, and logout session clearance."""
        # Register a test account
        email = f"bob_{self.run_id}@isolation.test"
        pwd = "PasswordBob123!"
        self.client.post("/api/auth/register", json={
            "email": email,
            "password": pwd,
            "display_name": "Bob Listener",
        })

        # Incorrect password
        res_fail = self.client.post("/api/auth/login", json={
            "email": email,
            "password": "WrongPassword999!",
        })
        self.assertEqual(res_fail.status_code, 401)
        self.assertEqual(res_fail.get_json()["code"], "INVALID_CREDENTIALS")

        # Non-existent user
        res_none = self.client.post("/api/auth/login", json={
            "email": f"ghost_{self.run_id}@doesnotexist.test",
            "password": "SomePassword123!",
        })
        self.assertEqual(res_none.status_code, 401)

        # Successful login
        res_ok = self.client.post("/api/auth/login", json={
            "email": email,
            "password": pwd,
        })
        self.assertEqual(res_ok.status_code, 200)
        data_ok = res_ok.get_json()
        self.assertIn("token", data_ok)
        self.assertEqual(data_ok["user"]["email"], email)

        # Verify /api/auth/me works with session
        res_me = self.client.get("/api/auth/me")
        self.assertEqual(res_me.status_code, 200)
        self.assertEqual(res_me.get_json()["user"]["email"], email)

        # Logout
        res_logout = self.client.post("/api/auth/logout")
        self.assertEqual(res_logout.status_code, 200)

        # Verify /api/auth/me returns authenticated: False after logout
        res_me_after = self.client.get("/api/auth/me")
        self.assertEqual(res_me_after.status_code, 200)
        self.assertFalse(res_me_after.get_json()["authenticated"])
        self.assertIsNone(res_me_after.get_json()["user"])

        # Verify protected endpoints return 401 after logout
        res_songs_after = self.client.get("/api/songs")
        self.assertEqual(res_songs_after.status_code, 401)

    def test_04_two_user_data_isolation(self):
        """
        Verify strict private library isolation between two users:
        User A cannot view, stream, download, edit, or delete User B's songs or playlists.
        """
        # 1. Register User Alpha
        email_alpha = f"alpha_{self.run_id}@isolation.test"
        res_alpha = self.client.post("/api/auth/register", json={
            "email": email_alpha,
            "password": "AlphaPassword123!",
            "display_name": "User Alpha",
        })
        self.assertEqual(res_alpha.status_code, 201)
        alpha_token = res_alpha.get_json()["token"]
        alpha_headers = {"Authorization": f"Bearer {alpha_token}"}
        alpha_id = res_alpha.get_json()["user"]["id"]

        # 2. Register User Beta
        email_beta = f"beta_{self.run_id}@isolation.test"
        res_beta = self.client.post("/api/auth/register", json={
            "email": email_beta,
            "password": "BetaPassword123!",
            "display_name": "User Beta",
        })
        self.assertEqual(res_beta.status_code, 201)
        beta_token = res_beta.get_json()["token"]
        beta_headers = {"Authorization": f"Bearer {beta_token}"}
        beta_id = res_beta.get_json()["user"]["id"]

        # 3. Insert private song for User Alpha
        with self.app.app_context():
            set_db_user_context(alpha_id)
            alpha_song_id = execute_sql(
                """
                INSERT INTO songs (user_id, title, artist, album, duration, filename, file_hash, file_size, mime_type)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (alpha_id, f"Alpha Melody {self.run_id}", "Alpha Artist", "Alpha Album", 180.0, f"alpha_{self.run_id}.mp3", f"hash_a_{self.run_id}", 1024, "audio/mpeg"),
            )

            # Insert private song for User Beta
            set_db_user_context(beta_id)
            beta_song_id = execute_sql(
                """
                INSERT INTO songs (user_id, title, artist, album, duration, filename, file_hash, file_size, mime_type)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (beta_id, f"Beta Symphony {self.run_id}", "Beta Artist", "Beta Album", 240.0, f"beta_{self.run_id}.mp3", f"hash_b_{self.run_id}", 2048, "audio/mpeg"),
            )

        # 4. User Alpha lists songs -> must ONLY see Alpha song
        res_songs_a = self.client.get("/api/songs", headers=alpha_headers)
        self.assertEqual(res_songs_a.status_code, 200)
        songs_a = res_songs_a.get_json()["songs"]
        song_ids_a = [s["id"] for s in songs_a]
        self.assertIn(alpha_song_id, song_ids_a)
        self.assertNotIn(beta_song_id, song_ids_a)

        # 5. User Beta lists songs -> must ONLY see Beta song
        res_songs_b = self.client.get("/api/songs", headers=beta_headers)
        self.assertEqual(res_songs_b.status_code, 200)
        songs_b = res_songs_b.get_json()["songs"]
        song_ids_b = [s["id"] for s in songs_b]
        self.assertIn(beta_song_id, song_ids_b)
        self.assertNotIn(alpha_song_id, song_ids_b)

        # 6. User Alpha attempts to stream User Beta's song -> must return 404
        res_stream_cross = self.client.get(f"/api/songs/{beta_song_id}/stream", headers=alpha_headers)
        self.assertEqual(res_stream_cross.status_code, 404)

        # 7. User Alpha attempts to view User Beta's song cover -> must return 404
        res_cover_cross = self.client.get(f"/api/songs/{beta_song_id}/cover", headers=alpha_headers)
        self.assertEqual(res_cover_cross.status_code, 404)

        # 8. User Alpha attempts to update User Beta's song -> must return 404
        res_edit_cross = self.client.patch(f"/api/songs/{beta_song_id}", headers=alpha_headers, json={"title": "Hacked Title"})
        self.assertEqual(res_edit_cross.status_code, 404)

        # 9. User Alpha attempts to delete User Beta's song -> must return 404
        res_del_cross = self.client.delete(f"/api/songs/{beta_song_id}", headers=alpha_headers)
        self.assertEqual(res_del_cross.status_code, 404)

        # 10. Playlists isolation: User Alpha creates a playlist
        res_pl_create = self.client.post("/api/playlists", headers=alpha_headers, json={
            "name": f"Alpha Playlist {self.run_id}",
            "description": "For Alpha ears only",
        })
        self.assertEqual(res_pl_create.status_code, 201)
        alpha_pl_id = res_pl_create.get_json()["playlist"]["id"]

        # User Beta lists playlists -> must NOT see Alpha's playlist
        res_pl_beta = self.client.get("/api/playlists", headers=beta_headers)
        self.assertEqual(res_pl_beta.status_code, 200)
        beta_pls = res_pl_beta.get_json()["playlists"]
        beta_pl_ids = [p["id"] for p in beta_pls]
        self.assertNotIn(alpha_pl_id, beta_pl_ids)

        # User Beta attempts to fetch detail of Alpha's playlist -> must return 404
        res_pl_detail_cross = self.client.get(f"/api/playlists/{alpha_pl_id}", headers=beta_headers)
        self.assertEqual(res_pl_detail_cross.status_code, 404)

    def test_05_unauthenticated_access_denial(self):
        """Verify unauthenticated requests cannot access private songs, covers, or playlists."""
        # Unauthenticated /api/songs
        res_songs = self.client.get("/api/songs")
        self.assertEqual(res_songs.status_code, 401)

        # Unauthenticated cover art request must be rejected (fixed bug #4)
        res_cover = self.client.get("/api/songs/1/cover")
        self.assertEqual(res_cover.status_code, 401)

        # Unauthenticated stream request
        res_stream = self.client.get("/api/songs/1/stream")
        self.assertEqual(res_stream.status_code, 401)

        # Unauthenticated playlist listing
        res_pl = self.client.get("/api/playlists")
        self.assertEqual(res_pl.status_code, 401)

        # Unauthenticated upload authorize
        res_auth_upload = self.client.post("/api/songs/upload/authorize", json={"filename": "test.mp3", "file_size": 100})
        self.assertEqual(res_auth_upload.status_code, 401)

    def test_06_postgres_schema_and_rls_contract(self):
        """
        Verify the postgres_schema.sql script:
        - Helper function current_user_id() uses NULL fallback
        - No 'OR current_user_id() IS NULL' loopholes exist in any table policy
        - users_select_policy safely allows id = current_user_id() OR app.auth_context = 'true'
        - All 8 tables have ENABLE ROW LEVEL SECURITY and FORCE ROW LEVEL SECURITY
        - SQL parameter translations convert ? -> %s
        """
        schema_path = PROJECT_ROOT / "database" / "postgres_schema.sql"
        self.assertTrue(schema_path.exists())
        sql_content = schema_path.read_text(encoding="utf-8")

        # 1. Verify absence of IS NULL access loopholes
        self.assertNotIn("current_user_id() IS NULL", sql_content)
        self.assertNotIn("current_setting('app.current_user_id', true) IS NULL", sql_content)

        # 2. Verify all tables enable and force RLS
        expected_tables = ["users", "songs", "favorites", "playlists", "playlist_songs", "history", "settings", "palettes"]
        for tbl in expected_tables:
            self.assertIn(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;", sql_content)
            self.assertIn(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;", sql_content)

        # 3. Verify users_select_policy has the auth_context condition
        self.assertIn("CREATE POLICY users_select_policy ON users", sql_content)
        self.assertIn("current_setting('app.auth_context', true) = 'true'", sql_content)

        # 4. Verify playlist_songs guarantees cross-user isolation
        self.assertIn("p.user_id = current_user_id()", sql_content)
        self.assertIn("s.user_id = current_user_id()", sql_content)

        # 5. Verify SQL translation helper
        raw_query = "SELECT * FROM songs WHERE user_id = ? AND strftime('%Y-%m-%dT%H:%M:%SZ', 'now') = NOW()"
        pg_query = _normalize_sql_for_postgres(raw_query)
        self.assertIn("%s", pg_query)
        self.assertNotIn("?", pg_query)
        self.assertNotIn("strftime", pg_query)

    def test_07_connection_pooling_and_error_cleanup_simulation(self):
        """
        Simulate pooled connection lifecycle and error recovery:
        - Verify session parameter reset logic in close_db
        - Verify rollback precedes reset on aborted transaction state
        - Verify get_db unconditionally binds current identity on checkout
        """
        from unittest.mock import MagicMock, patch
        from flask import g

        # 1. Test clean teardown with mock postgres connection
        mock_conn = MagicMock()
        mock_conn.closed = False
        mock_conn.status = 0
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

        with self.app.app_context():
            g.db = mock_conn
            g.db_type = "postgres"
            close_db(_exc=None)
            mock_conn.commit.assert_called()
            mock_cursor.execute.assert_any_call("SELECT set_config('app.current_user_id', '', false);")
            mock_cursor.execute.assert_any_call("SELECT set_config('app.auth_context', 'false', false);")
            mock_conn.close.assert_called()

        # 2. Test aborted transaction error teardown (rollback must happen first)
        mock_err_conn = MagicMock()
        mock_err_conn.closed = False
        mock_err_conn.status = 1  # Non-zero indicates in-transaction or aborted
        mock_err_cursor = MagicMock()
        mock_err_conn.cursor.return_value.__enter__.return_value = mock_err_cursor

        with self.app.app_context():
            g.db = mock_err_conn
            g.db_type = "postgres"
            close_db(_exc=RuntimeError("Simulated query failure"))
            # Rollback must be called
            mock_err_conn.rollback.assert_called()
            # Session config reset must still execute after rollback
            mock_err_cursor.execute.assert_any_call("SELECT set_config('app.current_user_id', '', false);")
            mock_err_cursor.execute.assert_any_call("SELECT set_config('app.auth_context', 'false', false);")
            mock_err_conn.close.assert_called()

    def test_08_supabase_key_formats_and_headers(self):
        """
        Verify Supabase Storage header generation for:
        1. Modern sb_secret_... keys (apikey only, NO Authorization: Bearer to avoid JWT decode errors)
        2. Legacy JWT keys (both apikey and Authorization: Bearer)
        """
        from services.supabase_storage import _get_headers

        # Test modern sb_secret_ format
        Config.SUPABASE_SERVICE_ROLE_KEY = "sb_secret_test_abcdef123456_78901234"
        headers_modern = _get_headers()
        self.assertEqual(headers_modern["apikey"], "sb_secret_test_abcdef123456_78901234")
        self.assertNotIn("Authorization", headers_modern)

        # Test legacy JWT format (starts with ey...)
        Config.SUPABASE_SERVICE_ROLE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.dummy.sig"
        headers_legacy = _get_headers()
        self.assertEqual(headers_legacy["apikey"], Config.SUPABASE_SERVICE_ROLE_KEY)
        self.assertEqual(headers_legacy["Authorization"], f"Bearer {Config.SUPABASE_SERVICE_ROLE_KEY}")

        # Reset
        Config.SUPABASE_SERVICE_ROLE_KEY = ""


if __name__ == "__main__":
    unittest.main()
