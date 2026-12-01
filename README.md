# Resonance — Feel Every Frequency ("Liquid Crystal" Edition)

**Resonance** is an infinite-premium **Liquid Crystal** glassmorphism music player engineered for desktop, tablet, and mobile browsers. Built from scratch with **Python + Flask**, **SQLite**, **Mutagen**, **HTML5 / CSS3**, **Vanilla ES Modules**, **Web Audio API**, and **Media Session API**—zero frontend frameworks or runtime CDN dependencies.

---

## ✨ Key Highlights

- **5-Layer "Liquid Crystal" Glass System (`G0`–`G4`):** High-saturation (`200%–240%`) backdrop blur (`10px–48px`), bright `2px` specular top edge highlights, palette-tinted inner bottom underglow, diagonal reflection overlays, and subtle procedural film grain (`0.025` opacity).
- **6 Interactive Color Palettes (Light & Dark Modes):**
  1. **Ice Blue (`ice`)** — Crisp glacial cyan & sapphire crystal *(default)*
  2. **Rose Quartz (`rose`)** — Warm blush quartz & magenta-rose refraction
  3. **Mint Mist (`mint`)** — Cool seafoam emerald & jade mineral glass
  4. **Peach Glow (`peach`)** — Sunlit amber-coral & warm golden crystal
  5. **Lavender Haze (`lavender`)** — Atmospheric violet-iris & amethyst glass
  6. **Dynamic From Artwork (`artwork`)** — Real-time dominant color extraction from the active track's cover art, with automatic luminance & saturation clamping for guaranteed WCAG AA legibility
- **Live Appearance Studio (`Settings → Appearance`):**
  - **6-Palette Visual Picker** with a live miniature App Preview card that responds to hover before committing
  - **Light / Dark / Auto** mode selector with smooth `700ms` CSS `@property` ambient cross-fades
  - **Glass Intensity Presets (`Subtle` / `Balanced` / `Rich`)** plus fine-grained **Glass Blur (`px`)** and **Surface Opacity (`%`)** sliders
- **Studio-Grade Web Audio Engine:**
  - **10-Band Parametric Equalizer** (`32Hz`, `64Hz`, `125Hz`, `250Hz`, `500Hz`, `1kHz`, `2kHz`, `4kHz`, `8kHz`, `16kHz`) + **Preamp (`-12dB` to `+12dB`)** with interactive SVG frequency-response curve and 11 built-in presets (*Flat, Bass Boost, Treble Boost, Vocal, Electronic, Rock, Pop, Classical, Jazz, Night Mode, Lo-Fi*) + custom user presets
  - **Real-Time 60fps Audio Visualizer** with 4 modes (*Spectrum Bars, Liquid Wave, Radial Halo, Ambient Particles*)
  - **Spinning Vinyl / Full-Bleed Artwork Expanded Player**, **Gapless/Crossfade (`0–12s`)**, **Playback Speed (`0.5×–2.0×`)**, **Sleep Timer**, and **HTTP `206 Partial Content` Range Streaming**
- **First-Class Mobile & PWA Experience:**
  - Floating bottom navigation pill + swipeable mini-player and expanded player sheet
  - Lock-screen and Bluetooth/headset controls via **Media Session API**
  - Installable **Progressive Web App** (`manifest.webmanifest` + `sw.js` app-shell caching)

---

## 🚀 Quick Start (Desktop & Local Wi-Fi Mobile)

### 1. Prerequisites
- **Python 3.10+**

### 2. Install Dependencies
```bash
cd Resonance-Music-Player
pip install -r requirements.txt
```
*(Only `Flask` and `mutagen` are required.)*

### 3. Run the Server
```bash
python app.py
```
- **Desktop Browser:** Open [http://127.0.0.1:5000](http://127.0.0.1:5000)
- **Live Design System & Contrast Sheet:** Open [http://127.0.0.1:5000/styleguide](http://127.0.0.1:5000/styleguide)

### 4. Testing on a Phone or Tablet over Local Wi-Fi
`app.py` binds to `0.0.0.0:5000` by default:
1. Find your computer's local LAN IP address (`ipconfig` on Windows or `ifconfig` / `ip addr` on macOS/Linux, e.g., `192.168.1.42`).
2. Ensure your phone and computer are on the same Wi-Fi network.
3. Open `http://<YOUR-LAN-IP>:5000` in Safari (iOS) or Chrome (Android).
4. **HTTPS Note for PWA Service Worker & Lock-Screen Media Session on Mobile:** Browsers treat `http://127.0.0.1` and `http://localhost` as secure contexts automatically. When accessing over LAN IP (`http://192.168.x.x:5000`), Service Worker registration and certain PWA install prompts require HTTPS (use `mkcert`, `ngrok`, or Cloudflare Tunnel if testing full offline PWA installation on a physical phone).

---

## ☁️ Production Architecture (Vercel + Supabase)

Resonance features a **multi-user cloud storage & database architecture**:
- **Public Multi-User Isolation:** Each user has their own completely isolated music library, playlists, favorites, listening history, and personal settings. User B can never list, stream, edit, or delete User A's songs.
- **Secure Authentication:** Built-in registration, login, logout, and session management using cryptographic password hashing (`scrypt`), secure `HttpOnly` `SameSite=Lax` cookies, and bearer tokens.
- **Local Development / Offline:** Automatically uses local **SQLite** (`database/resonance.db`) and local disk storage (`uploads/`). Supports instant one-click demo login or local user registration. Zero configuration required.
- **Production (Vercel):** Seamlessly connects to **Supabase Storage** and **Supabase PostgreSQL** with database **Row Level Security (RLS)** policies enabled on all tables.

### 🌟 Solving the Vercel 4.5 MB Payload Limit (Direct-to-Cloud Uploads)
Vercel Serverless Functions enforce a strict **4.5 MB HTTP request body limit**. To support audio files up to **150 MB**:
1. **Authorization:** The browser requests a short-lived signed upload URL from `/api/songs/upload/authorize` with audio metadata and MIME validation. The backend generates a user-scoped storage path: `users/<user_id>/songs/<safe_filename>_<uuid>.<ext>`.
2. **Direct Browser Upload:** The browser uploads the raw binary audio file directly to Supabase Storage via `PUT` with progress tracking (`upload-ui.js` / `api.js`). Audio data **never passes through Vercel's serverless function**, completely bypassing the 4.5 MB payload limit.
3. **Completion & Security Verification:** The browser notifies `/api/songs/upload/complete`. The backend verifies that the storage path strictly belongs to the authenticated user's directory (`users/<user_id>/songs/`), preventing path hijacking, extracts metadata, and creates records in PostgreSQL.
4. **Range Streaming & Ownership Checks:** When streaming (`/api/songs/<id>/stream`), Resonance verifies song ownership and issues a secure HTTP `307 Temporary Redirect` to a short-lived signed Supabase URL, enabling native HTTP `206 Partial Content` seeking.

---

## 🔒 Multi-User Security & Row Level Security (RLS)

1. **Authentication Endpoints:**
   - `POST /api/auth/register` — Create account with email, password (min 8 chars), display name.
   - `POST /api/auth/login` — Sign in with email and password.
   - `POST /api/auth/demo` — Quick sign-in as Demo Listener for instant previewing.
   - `POST /api/auth/logout` — Invalidate session and clear cookies.
   - `GET /api/auth/me` — Return active user profile.
2. **Private Storage Namespacing:**
   - Audio files: `users/<user_id>/songs/<filename>_<uuid>.<ext>`
   - Artwork files: `users/<user_id>/covers/<filename>.svg`
3. **Database RLS Policies:**
   - `users`, `songs`, `favorites`, `playlists`, `playlist_songs`, `history`, and `settings` all enforce Row Level Security in PostgreSQL (`database/postgres_schema.sql`).
   - Flask backend sets `SET LOCAL app.current_user_id` and enforces `WHERE user_id = %s` on all queries.

---

## 🚀 Supabase & Vercel Setup Guide

### Step 1: Create a Supabase Project
1. Go to [supabase.com](https://supabase.com) and create a free project.
2. In the Supabase Dashboard, go to **Project Settings → Database** to find your **PostgreSQL Connection String (`URI`)**.
3. In **Project Settings → API**, find your:
   - **Project URL** (`https://<project-ref>.supabase.co`)
   - **Service Role Secret Key** (`service_role` — keep this strictly server-side).

### Step 2: Create the Storage Bucket & Configure CORS
1. In Supabase Dashboard, navigate to **Storage** and click **New Bucket**:
   - Name: `resonance-audio` (or your preferred name)
   - Public bucket: **Disabled (Private)**
2. In **Storage → Settings / Policies**, configure CORS so your browser can upload directly to Supabase:
```json
[
  {
    "allowedOrigins": ["*"],
    "allowedHeaders": ["*"],
    "allowedMethods": ["GET", "POST", "PUT", "DELETE", "HEAD"],
    "maxAgeSeconds": 3600
  }
]
```

### Step 3: Run the Database Schema
1. Open the **SQL Editor** in your Supabase dashboard.
2. Open [database/postgres_schema.sql](file:///e:/pukki/Resonance/Resonance-Music-Player/database/postgres_schema.sql) in this repository.
3. Paste the contents into the SQL Editor and click **Run**. This creates the `songs`, `favorites`, `playlists`, `playlist_songs`, `listening_history`, and `settings` tables with full index coverage.

### Step 4 (Optional): Migrate Existing Local SQLite Library to Supabase
If you have local songs or playlists in `resonance.db` that you want in Supabase:
1. Configure your `.env` file locally (copy from `.env.example`).
2. Run the migration script:
```bash
python services/migrate_to_postgres.py
```
This transfers all songs, favorites, playlists, and settings to PostgreSQL and uploads local audio/cover files to Supabase Storage.

### Step 5: Configure Environment Variables in Vercel
In your Vercel Project Dashboard (**Settings → Environment Variables**), add the following:

| Variable | Description | Example / Default |
|---|---|---|
| `SUPABASE_URL` | Your Supabase project URL | `https://xyzproject.supabase.co` |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase service-role secret key (kept private) | `eyJhbGciOi...` |
| `SUPABASE_STORAGE_BUCKET` | Name of your private audio bucket | `resonance-audio` |
| `DATABASE_URL` | PostgreSQL connection URI | `postgresql://postgres:[PASSWORD]@db.[REF].supabase.co:5432/postgres` |
| `MAX_UPLOAD_SIZE_MB` | Maximum allowed audio upload size | `150` |
| `SECRET_KEY` | Flask session secret key | `<generate-a-random-32-byte-hex>` |

### Step 6: Deploy to Vercel
Deploy your repository to Vercel:
```bash
npx vercel --prod
```
Or push your changes to GitHub to trigger an automatic Vercel build. The live site will connect to PostgreSQL and Supabase Storage with full persistent storage and support for 150 MB uploads.

---

## ⌨️ Keyboard Shortcuts (Desktop)

| Key | Action |
|---|---|
| `Space` / `K` | Play / Pause |
| `←` / `→` | Seek `-5s` / `+5s` |
| `J` / `L` | Seek `-10s` / `+10s` |
| `Shift + ←` / `Shift + →` | Previous / Next track |
| `↑` / `↓` | Volume `+5%` / `-5%` |
| `M` | Mute / Unmute |
| `S` | Cycle Shuffle |
| `R` | Cycle Repeat (`Off` → `All` → `One`) |
| `F` | Open / Close Expanded Player |
| `Q` | Toggle Up Next Queue Drawer |
| `E` | Open / Close 10-Band Equalizer Modal |
| `/` | Focus Instant Search |
| `?` | Open Keyboard Shortcuts Cheat Sheet |
| `Esc` | Close active modal, sheet, or expanded player |

---

## 🗂️ Project Structure

```text
Resonance-Music-Player/
├── api/
│   └── index.py               # Vercel serverless function entry point (WSGI)
├── vercel.json                # Vercel serverless rewrite & routing rules
├── .vercelignore              # Files excluded from Vercel deployment bundles
├── .env.example               # Template for Supabase & Postgres credentials
├── app.py                     # Flask application factory, security headers, startup seeding
├── config.py                  # Environment config, Supabase / Postgres / SQLite detection
├── requirements.txt           # Flask, mutagen, psycopg2-binary, requests
├── database/
│   ├── schema.sql             # SQLite schema (songs, playlists, favorites, history, settings)
│   ├── postgres_schema.sql    # Supabase PostgreSQL schema with indexes and cascade deletes
│   └── db.py                  # Dual-engine connection pool (SQLite / PostgreSQL) & query adapter
├── routes/
│   ├── pages.py               # Main SPA shell (/), /styleguide, /manifest.webmanifest, /sw.js, /api/health
│   ├── auth.py                # User registration, login, logout, session verification (/api/auth/*)
│   ├── songs.py               # Direct upload authorization, metadata indexing, signed streaming
│   ├── playlists.py           # Playlist CRUD, custom cover upload, track ordering
│   ├── favorites.py           # Favorites toggle & list API
│   ├── history.py             # Recently played & play-count recording
│   ├── settings.py            # Persistent user settings API
│   └── palettes.py            # Built-in 6-palette metadata API (/api/palettes)
├── services/
│   ├── auth.py                # Scrypt hashing, timed bearer tokens, request user authorization
│   ├── supabase_storage.py    # Supabase Storage client (signed upload/playback URLs, byte streaming)
│   ├── migrate_to_postgres.py # SQLite-to-PostgreSQL data & audio asset migration script
│   ├── metadata.py            # Mutagen ID3/MP4/FLAC/Vorbis tag & embedded artwork extraction
│   ├── covers.py              # Procedural SVG crystal cover generator & custom cover storage
│   ├── validation.py          # Magic-byte header verification & safe UUID filenames
│   ├── library.py             # Deduplication (SHA-256) & search/sort query helpers
│   └── seed_demo.py           # Synthesizes 3 harmonic stereo demo tracks on first startup
├── static/
│   ├── css/
│   │   ├── tokens.css         # Typography, spacing, radii, shadows, motion curves
│   │   ├── palettes.css       # @property declarations & 6 palettes × Light/Dark modes
│   │   ├── glass.css          # G0–G4 Liquid Crystal surfaces, specular edges, underglow
│   │   ├── themes.css         # Semantic theme aliases & glass intensity overrides
│   │   ├── base.css           # Reset, scrollbars, focus rings, reduced-motion fallbacks
│   │   ├── layout.css         # 3-zone desktop grid, ambient stage, responsive breakpoints
│   │   ├── components.css     # Cards, buttons, sliders, Settings Appearance studio, modals
│   │   └── mobile.css         # Mobile floating nav pill, mini-player, bottom sheets
│   └── js/
│       ├── main.js            # App bootstrap, theme/palette initialization, global bindings
│       ├── core/              # store.js, api.js (direct Supabase upload), router.js
│       ├── player/            # audio-engine.js (Web Audio, auto-retry signed URLs), queue.js, sleep-timer.js
│       ├── visualizer/        # visualizer.js (4-mode 60fps canvas renderer)
│       ├── eq/                # equalizer.js (10-band BiquadFilter UI + SVG curve)
│       ├── ui/                # views.js, player-ui.js, upload-ui.js (progress bar & cancel), sheets.js
│       └── utils/             # palette.js (canvas artwork color extraction + WCAG clamp), format.js
└── templates/
    ├── base.html              # Ambient stage, SVG icon sprite, noise filter, app shell
    ├── index.html             # SPA views, sidebar, topbar, bottom player, modals & sheets
    └── styleguide.html        # Live Liquid Crystal design system & 12-combination WCAG verifier
```
