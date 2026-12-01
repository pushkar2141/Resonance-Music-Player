-- Resonance — Feel Every Frequency (Liquid Crystal Edition)
-- PostgreSQL / Supabase Database Schema (Production Multi-User Isolated Architecture with RLS)

-- 1. Users Table
CREATE TABLE IF NOT EXISTS users (
    id VARCHAR(36) PRIMARY KEY,
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    display_name VARCHAR(255) NOT NULL,
    avatar_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_login_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_pg_users_email ON users(LOWER(email));

-- 2. Songs Table (Private per user)
CREATE TABLE IF NOT EXISTS songs (
    id SERIAL PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(255) NOT NULL,
    artist VARCHAR(255) NOT NULL DEFAULT 'Unknown Artist',
    album VARCHAR(255) NOT NULL DEFAULT 'Unknown Album',
    duration DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    filename VARCHAR(512) NOT NULL,
    storage_path TEXT,
    cover_filename VARCHAR(512),
    cover_storage_path TEXT,
    file_hash VARCHAR(64) NOT NULL,
    file_size BIGINT NOT NULL DEFAULT 0,
    mime_type VARCHAR(128) NOT NULL DEFAULT 'audio/mpeg',
    mood TEXT NOT NULL DEFAULT '[]',
    play_count INTEGER NOT NULL DEFAULT 0,
    last_played_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_songs_user_hash UNIQUE (user_id, file_hash)
);

CREATE INDEX IF NOT EXISTS idx_pg_songs_user_id ON songs(user_id);
CREATE INDEX IF NOT EXISTS idx_pg_songs_title ON songs(user_id, LOWER(title));
CREATE INDEX IF NOT EXISTS idx_pg_songs_artist ON songs(user_id, LOWER(artist));
CREATE INDEX IF NOT EXISTS idx_pg_songs_album ON songs(user_id, LOWER(album));
CREATE INDEX IF NOT EXISTS idx_pg_songs_created_at ON songs(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_pg_songs_play_count ON songs(user_id, play_count DESC);
CREATE INDEX IF NOT EXISTS idx_pg_songs_storage_path ON songs(storage_path);

-- 3. Favorites Table (Private per user)
CREATE TABLE IF NOT EXISTS favorites (
    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    song_id INTEGER NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, song_id)
);

CREATE INDEX IF NOT EXISTS idx_pg_favorites_user ON favorites(user_id, created_at DESC);

-- 4. Playlists Table (Private per user)
CREATE TABLE IF NOT EXISTS playlists (
    id SERIAL PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name VARCHAR(255) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    cover_filename VARCHAR(512),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_pg_playlists_user ON playlists(user_id, updated_at DESC);

-- 5. Playlist Songs Table (Scoped by playlist & song ownership)
CREATE TABLE IF NOT EXISTS playlist_songs (
    id SERIAL PRIMARY KEY,
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    song_id INTEGER NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
    position INTEGER NOT NULL DEFAULT 0,
    added_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(playlist_id, song_id)
);

CREATE INDEX IF NOT EXISTS idx_pg_playlist_songs_order ON playlist_songs(playlist_id, position ASC);

-- 6. Listening History Table (Private per user)
CREATE TABLE IF NOT EXISTS history (
    id SERIAL PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    song_id INTEGER NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
    played_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_pg_history_user_played ON history(user_id, played_at DESC);

-- 7. Settings Table (Per user settings)
CREATE TABLE IF NOT EXISTS settings (
    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key VARCHAR(128) NOT NULL,
    value TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, key)
);

-- 8. Palettes Table (Artwork palette extracted for a song)
CREATE TABLE IF NOT EXISTS palettes (
    song_id INTEGER PRIMARY KEY REFERENCES songs(id) ON DELETE CASCADE,
    art_1 VARCHAR(32) NOT NULL,
    art_2 VARCHAR(32) NOT NULL,
    art_3 VARCHAR(32) NOT NULL,
    is_procedural INTEGER NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- =============================================================================
-- Row Level Security (RLS) Configuration
-- =============================================================================

-- Helper Function: Returns active authenticated user ID.
-- Priority:
--   1. Flask session context set via SET LOCAL app.current_user_id (psycopg2)
--   2. Supabase PostgREST JWT claim request.jwt.claim.sub (if accessed via Supabase client)
-- Returns NULL if unauthenticated (missing identity denies all RLS queries).
CREATE OR REPLACE FUNCTION current_user_id() RETURNS TEXT AS $$
DECLARE
    uid TEXT;
BEGIN
    -- 1. Direct PostgreSQL connection setting from Flask
    uid := NULLIF(current_setting('app.current_user_id', true), '');
    IF uid IS NOT NULL THEN
        RETURN uid;
    END IF;

    -- 2. Supabase JWT sub claim (PostgREST)
    BEGIN
        uid := NULLIF(current_setting('request.jwt.claim.sub', true), '');
        IF uid IS NOT NULL THEN
            RETURN uid;
        END IF;
    EXCEPTION WHEN OTHERS THEN
        RETURN NULL;
    END;

    RETURN NULL;
END;
$$ LANGUAGE plpgsql STABLE SECURITY DEFINER;

-- Enable Row Level Security on all tables
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE songs ENABLE ROW LEVEL SECURITY;
ALTER TABLE favorites ENABLE ROW LEVEL SECURITY;
ALTER TABLE playlists ENABLE ROW LEVEL SECURITY;
ALTER TABLE playlist_songs ENABLE ROW LEVEL SECURITY;
ALTER TABLE history ENABLE ROW LEVEL SECURITY;
ALTER TABLE settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE palettes ENABLE ROW LEVEL SECURITY;

-- Force RLS even for table owners / connections to prevent accidental bypass
ALTER TABLE users FORCE ROW LEVEL SECURITY;
ALTER TABLE songs FORCE ROW LEVEL SECURITY;
ALTER TABLE favorites FORCE ROW LEVEL SECURITY;
ALTER TABLE playlists FORCE ROW LEVEL SECURITY;
ALTER TABLE playlist_songs FORCE ROW LEVEL SECURITY;
ALTER TABLE history FORCE ROW LEVEL SECURITY;
ALTER TABLE settings FORCE ROW LEVEL SECURITY;
ALTER TABLE palettes FORCE ROW LEVEL SECURITY;

-- 1. Users RLS Policies
-- New users can register (INSERT).
-- Logged in users can only view their own record, unless backend auth context is active for verification.
-- Users can only update or delete their own record.
DROP POLICY IF EXISTS users_select_policy ON users;
CREATE POLICY users_select_policy ON users
    FOR SELECT
    USING (
        id = current_user_id()
        OR
        current_setting('app.auth_context', true) = 'true'
    );

DROP POLICY IF EXISTS users_insert_policy ON users;
CREATE POLICY users_insert_policy ON users
    FOR INSERT
    WITH CHECK (true);

DROP POLICY IF EXISTS users_update_policy ON users;
CREATE POLICY users_update_policy ON users
    FOR UPDATE
    USING (id = current_user_id())
    WITH CHECK (id = current_user_id());

DROP POLICY IF EXISTS users_delete_policy ON users;
CREATE POLICY users_delete_policy ON users
    FOR DELETE
    USING (id = current_user_id());

-- 2. Songs RLS Policy: Users can only access their own songs
DROP POLICY IF EXISTS songs_isolation_policy ON songs;
CREATE POLICY songs_isolation_policy ON songs
    FOR ALL
    USING (user_id = current_user_id())
    WITH CHECK (user_id = current_user_id());

-- 3. Favorites RLS Policy: Users can only access their own favorites
DROP POLICY IF EXISTS favorites_isolation_policy ON favorites;
CREATE POLICY favorites_isolation_policy ON favorites
    FOR ALL
    USING (user_id = current_user_id())
    WITH CHECK (user_id = current_user_id());

-- 4. Playlists RLS Policy: Users can only access their own playlists
DROP POLICY IF EXISTS playlists_isolation_policy ON playlists;
CREATE POLICY playlists_isolation_policy ON playlists
    FOR ALL
    USING (user_id = current_user_id())
    WITH CHECK (user_id = current_user_id());

-- 5. Playlist Songs RLS Policy:
-- Guarantees BOTH:
--   a) The playlist belongs to the current user
--   b) The song being added/read ALSO belongs to the current user
DROP POLICY IF EXISTS playlist_songs_isolation_policy ON playlist_songs;
CREATE POLICY playlist_songs_isolation_policy ON playlist_songs
    FOR ALL
    USING (
        EXISTS (
            SELECT 1 FROM playlists p
            WHERE p.id = playlist_songs.playlist_id
              AND p.user_id = current_user_id()
        )
        AND
        EXISTS (
            SELECT 1 FROM songs s
            WHERE s.id = playlist_songs.song_id
              AND s.user_id = current_user_id()
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM playlists p
            WHERE p.id = playlist_songs.playlist_id
              AND p.user_id = current_user_id()
        )
        AND
        EXISTS (
            SELECT 1 FROM songs s
            WHERE s.id = playlist_songs.song_id
              AND s.user_id = current_user_id()
        )
    );

-- 6. History RLS Policy: Users can only access their own listening history
DROP POLICY IF EXISTS history_isolation_policy ON history;
CREATE POLICY history_isolation_policy ON history
    FOR ALL
    USING (user_id = current_user_id())
    WITH CHECK (user_id = current_user_id());

-- 7. Settings RLS Policy: Users can only access their own settings
DROP POLICY IF EXISTS settings_isolation_policy ON settings;
CREATE POLICY settings_isolation_policy ON settings
    FOR ALL
    USING (user_id = current_user_id())
    WITH CHECK (user_id = current_user_id());

-- 8. Palettes RLS Policy: Users can only access palettes for their own songs
DROP POLICY IF EXISTS palettes_isolation_policy ON palettes;
CREATE POLICY palettes_isolation_policy ON palettes
    FOR ALL
    USING (
        EXISTS (
            SELECT 1 FROM songs s
            WHERE s.id = palettes.song_id
              AND s.user_id = current_user_id()
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM songs s
            WHERE s.id = palettes.song_id
              AND s.user_id = current_user_id()
        )
    );
