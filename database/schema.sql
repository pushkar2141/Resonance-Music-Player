-- Resonance — Feel Every Frequency (Liquid Crystal Edition)
-- SQLite Database Schema (Multi-User Isolated Architecture)

PRAGMA foreign_keys = ON;

-- 1. Users Table
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    display_name TEXT NOT NULL,
    avatar_url TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    last_login_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_users_email ON users(email COLLATE NOCASE);

-- Seed Default Demo User for Offline / Local Development
INSERT OR IGNORE INTO users (id, email, password_hash, display_name) VALUES
    ('00000000-0000-0000-0000-000000000001', 'demo@resonance.local', 'scrypt:32768:8:1$demo$placeholder', 'Demo Listener');

-- 2. Songs Table (Private to each user)
CREATE TABLE IF NOT EXISTS songs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001',
    title TEXT NOT NULL,
    artist TEXT NOT NULL DEFAULT 'Unknown Artist',
    album TEXT NOT NULL DEFAULT 'Unknown Album',
    duration REAL NOT NULL DEFAULT 0.0,
    filename TEXT NOT NULL,
    storage_path TEXT,
    cover_filename TEXT,
    cover_storage_path TEXT,
    file_hash TEXT NOT NULL,
    file_size INTEGER NOT NULL DEFAULT 0,
    mime_type TEXT NOT NULL DEFAULT 'audio/mpeg',
    mood TEXT NOT NULL DEFAULT '[]',
    play_count INTEGER NOT NULL DEFAULT 0,
    last_played_at TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE(user_id, file_hash)
);

CREATE INDEX IF NOT EXISTS idx_songs_user_id ON songs(user_id);
CREATE INDEX IF NOT EXISTS idx_songs_title ON songs(user_id, title COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_songs_artist ON songs(user_id, artist COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_songs_album ON songs(user_id, album COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_songs_created_at ON songs(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_songs_play_count ON songs(user_id, play_count DESC);
CREATE INDEX IF NOT EXISTS idx_songs_storage_path ON songs(storage_path);

-- 3. Favorites Table (Private per user)
CREATE TABLE IF NOT EXISTS favorites (
    user_id TEXT NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001',
    song_id INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    PRIMARY KEY (user_id, song_id),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (song_id) REFERENCES songs(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_favorites_user ON favorites(user_id, created_at DESC);

-- 4. Playlists Table (Private per user)
CREATE TABLE IF NOT EXISTS playlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001',
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    cover_filename TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_playlists_user ON playlists(user_id, updated_at DESC);

-- 5. Playlist Songs Table (Scoped via playlist ownership)
CREATE TABLE IF NOT EXISTS playlist_songs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    playlist_id INTEGER NOT NULL,
    song_id INTEGER NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    added_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (playlist_id) REFERENCES playlists(id) ON DELETE CASCADE,
    FOREIGN KEY (song_id) REFERENCES songs(id) ON DELETE CASCADE,
    UNIQUE(playlist_id, song_id)
);

CREATE INDEX IF NOT EXISTS idx_playlist_songs_order ON playlist_songs(playlist_id, position ASC);

-- 6. Listening History Table (Private per user)
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001',
    song_id INTEGER NOT NULL,
    played_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (song_id) REFERENCES songs(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_history_user_played ON history(user_id, played_at DESC);

-- 7. Settings Table (Per user settings)
CREATE TABLE IF NOT EXISTS settings (
    user_id TEXT NOT NULL DEFAULT '00000000-0000-0000-0000-000000000001',
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    PRIMARY KEY (user_id, key),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

-- 8. Palettes Table (Extracted artwork colors for each song)
CREATE TABLE IF NOT EXISTS palettes (
    song_id INTEGER PRIMARY KEY,
    art_1 TEXT NOT NULL,
    art_2 TEXT NOT NULL,
    art_3 TEXT NOT NULL,
    is_procedural INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (song_id) REFERENCES songs(id) ON DELETE CASCADE
);

-- Seed Default Settings for the Demo User
INSERT OR IGNORE INTO settings (user_id, key, value) VALUES
    ('00000000-0000-0000-0000-000000000001', 'palette', 'ice'),
    ('00000000-0000-0000-0000-000000000001', 'theme_mode', 'light'),
    ('00000000-0000-0000-0000-000000000001', 'theme', 'light'),
    ('00000000-0000-0000-0000-000000000001', 'glass_preset', 'rich'),
    ('00000000-0000-0000-0000-000000000001', 'glass_blur', '34'),
    ('00000000-0000-0000-0000-000000000001', 'glass_opacity', '0.52'),
    ('00000000-0000-0000-0000-000000000001', 'reduced_effects', 'false'),
    ('00000000-0000-0000-0000-000000000001', 'adaptive_color_intensity', 'full'),
    ('00000000-0000-0000-0000-000000000001', 'default_volume', '0.8'),
    ('00000000-0000-0000-0000-000000000001', 'resume_last_track', 'true'),
    ('00000000-0000-0000-0000-000000000001', 'remember_queue', 'true'),
    ('00000000-0000-0000-0000-000000000001', 'visualizer_style', 'bars'),
    ('00000000-0000-0000-0000-000000000001', 'eq_enabled', 'true'),
    ('00000000-0000-0000-0000-000000000001', 'eq_preset', 'flat'),
    ('00000000-0000-0000-0000-000000000001', 'eq_preamp', '0'),
    ('00000000-0000-0000-0000-000000000001', 'eq_bands', '[0,0,0,0,0,0,0,0,0,0]'),
    ('00000000-0000-0000-0000-000000000001', 'motion_mode', 'full');
