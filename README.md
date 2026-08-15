# Relay

Desktop app to sync music between **Spotify**, **YouTube Music** and **Tidal**. Built for large libraries — ISRC fast-path, fuzzy matching, retry/rate-limit handling, parallel processing.

Relay has two parts:

- **Shell**: Tauri v2 (Rust) desktop app in `src-tauri/` with a vanilla-JS frontend (`src-tauri/ui/`).
- **Engine**: a Python CLI (`spotify_to_tidal`) in `src/spotify_to_tidal/`, spawned per operation. The frontend talks to it through the `window.relay` contract and the IPC commands in `src-tauri/src/commands.rs`.

Every pair between Spotify, YouTube Music and Tidal is supported (8 routes): Spotify → Tidal, YouTube Music → Tidal, Tidal → Tidal (two accounts), Spotify → Spotify (two accounts), Tidal → Spotify, YouTube Music → Spotify, Tidal → YouTube Music, Spotify → YouTube Music. Routes into YouTube Music work with the **Google sign-in inside the app** (webview session, full access) or the **manual** browser-headers connection; only the legacy desktop OAuth is read-only.

---

## Requirements

- **Python ≥ 3.10**
- **Node.js + Rust** (only for the desktop shell; the CLI alone needs just Python)
- A [Spotify Developer](https://developer.spotify.com/dashboard/applications) app (client ID + secret)
- A Tidal account (free or premium)

---

## Quick start

```bash
# 1. Clone
git clone git@github.com:erdatz/Relay.git
cd Relay

# 2. Create venv + install the engine
python -m venv .venv

# Windows:  .venv\Scripts\Activate.ps1
# Linux/Mac: source .venv/bin/activate

pip install --upgrade pip
pip install -e ".[dev]"

# 3. Configure
cp example_config.yml config.yml    # Windows: copy example_config.yml config.yml
# Edit config.yml with your Spotify credentials

# 4. Run the CLI (engine only)
spotify_to_tidal --help

# 5. Or run the desktop app (needs Rust + Node)
npm install
npm run dev
```

> **Windows note:** if `python` isn't on PATH, use `py -3 -m venv .venv` instead.

---

## Configuration

Edit `config.yml` and fill in your Spotify credentials from the [Developer Dashboard](https://developer.spotify.com/dashboard/applications):

| Field | Description |
|---|---|
| `client_id` | Spotify app client ID |
| `client_secret` | Spotify app client secret |
| `redirect_uri` | Default `http://127.0.0.1:8888/callback` works for local use |
| `open_browser` | Set to `False` on headless servers |

Optional settings: `sync_playlists` (sync only specific playlists), `excluded_playlists`, `sync_favorites_default`, `max_concurrency`, `rate_limit`. See `example_config.yml` for details.

### YouTube Music (optional)

The desktop app's primary connection is **Sign in with Google inside the app**:
Relay opens a small Google login window (its own storage partition), the user
picks an account, and Relay harvests the resulting YouTube Music session cookie
— the same approach used by Zuno / JustAnotherMusicClient. No Google Cloud
client is needed, and the session has **full access** (read + create/edit
playlists), so one login covers all eight routes. The session is stored as the
standard headers file (`0600`) and verified against YouTube Music before the UI
reports success; the engine keeps it fresh by recomputing `SAPISIDHASH` on
every request.

Legacy alternatives (under *Opciones avanzadas* in the UI, or the CLI):

- **OAuth de escritorio (read-only)**: the official Google OAuth desktop flow
  (PKCE + loopback, Rust `keyring`). Only grants read access, so it cannot be
  used as a destination for `--to-ytmusic-*` routes. Publisher setup:

  1. Enable **YouTube Data API v3** in the Google Cloud project.
  2. Configure the OAuth consent screen and create a **Desktop app** OAuth client.
  3. Download the client JSON as `google-oauth-client.json` in the project root.
     Packaged builds must copy that file next to the app (the shell checks the
     project root and the app resources directory).

  `google-oauth-client.example.json` documents the expected shape. For local CI
  or development, `RELAY_GOOGLE_CLIENT_ID` and `RELAY_GOOGLE_CLIENT_SECRET` are
  also supported. The real JSON is ignored by Git.

- **Conexión manual (browser headers)**: paste a session cookie from
  DevTools (`--ytmusic-setup` or the UI). Same session mechanics as the
  in-app sign-in, kept for power users and headless use.

The CLI keeps its existing compatibility methods:

```bash
spotify_to_tidal --ytmusic-setup     # browser headers (manual fallback)
spotify_to_tidal --ytmusic-oauth     # legacy ytmusicapi OAuth
```

Coverage note: the legacy OAuth connection (read-only) exposes only what the
YouTube Data API offers — playlists owned by the account and YouTube-wide
likes, without every saved album or auto-generated shelf from the YouTube
Music app. The in-app Google sign-in and the manual connection use
`ytmusicapi`'s full YouTube Music surface, which is why they are the only
ones usable as a destination.

### Tidal rate protection for YouTube imports

YouTube → Tidal imports use one adaptive guard shared by track, artist, EP and
album lookups as well as destination-playlist reads and writes. The default is
at most 4 concurrent calls and 4 requests per second. When Tidal responds with
HTTP 429, Relay honors `Retry-After`, pauses all workers together, halves the
request rate, and then recovers gradually after successful calls. This avoids
synchronized retry bursts while keeping unused network capacity available.

If repeated 429 responses exhaust the retry budget, a shared circuit opens so
queued tracks fail fast instead of each starting another retry storm. Relay
marks those tracks as temporarily unavailable and does not create or update the
destination playlist from an incomplete analysis; the user can retry safely
after Tidal's cooldown.

Most users should keep the defaults. Slow or heavily rate-limited accounts can
set conservative overrides without changing the global Spotify tuning:

```yaml
ytmusic:
  tidal_max_concurrency: 3
  tidal_rate_limit: 3.0
```

The desktop shows when protection is active or cooling down, and the log keeps
the starting guard plus a final request/429 summary even if the job fails. This
makes tuning evidence-based rather than guesswork.

---

## Usage

Make sure the venv is active before running any command.

### Spotify → Tidal

```bash
spotify_to_tidal                                     # all playlists + favorites
spotify_to_tidal --uri <PLAYLIST_ID>                 # single playlist
spotify_to_tidal --spotify-playlists <ID> [<ID>...]  # specific playlists
spotify_to_tidal --sync-favorites                    # only favorites
spotify_to_tidal --tidal-favorites-to-playlist "Name"  # Tidal liked → shareable playlist
```

### Tidal → Tidal

```bash
spotify_to_tidal --tidal-list-playlists              # list a Tidal account's playlists
spotify_to_tidal --tidal-copy-playlist <SOURCE>      # copy favorites (or a named
  --tidal-copy-source-file .session_source.yml       # playlist) between two accounts
  --tidal-copy-target-file .session_target.yml
```

### YouTube Music → Tidal

```bash
spotify_to_tidal --ytmusic-list                      # list playlists (liked songs first)
spotify_to_tidal --ytmusic-analyze <ID>              # preview matches + CSV/TXT export
spotify_to_tidal --ytmusic-sync <ID>                 # full sync (analyze + create + add)
spotify_to_tidal --ytmusic-sync <ID> --ytmusic-target-name "Name"  # custom Tidal playlist name
spotify_to_tidal --ytmusic-liked                     # sync liked songs
spotify_to_tidal --ytmusic-analyze <ID> --ytmusic-dry  # stats only, nothing written
spotify_to_tidal --ytmusic-output-dir <DIR>          # where CSV/TXT exports land
```

### Spotify → Spotify (two accounts)

```bash
spotify_to_tidal --spotify-copy-playlist "Liked Songs"  # copy favorites (or a playlist
  --spotify-copy-source-file .cache-spotify-source      # by id) between two accounts
  --spotify-copy-target-file .cache-spotify-target
  --spotify-copy-target-name "Name"                     # reused or created by name
  # or --spotify-copy-target-existing <PLAYLIST_ID>     # add to an existing playlist
```

### Tidal / YT Music → Spotify

```bash
spotify_to_tidal --to-spotify-source tidal \
  --to-spotify-playlist "Favorites / Tracks" \
  --to-spotify-target-name "Mi playlist"
spotify_to_tidal --to-spotify-source ytmusic --to-spotify-liked \
  --to-spotify-target-name "Mis favoritos"
```

### Tidal / Spotify → YouTube Music

```bash
spotify_to_tidal --to-ytmusic-source tidal --to-ytmusic-liked \
  --to-ytmusic-target-name "Mi playlist"
spotify_to_tidal --to-ytmusic-source spotify \
  --to-ytmusic-playlist 37i9dQZF1DXcBWIGoYBM5M \
  --to-ytmusic-target-name "Road Trip"
```

> **YouTube Music as destination** needs a session with write access: the
> in-app Google sign-in (webview) or the manual browser-headers connection.
> The legacy desktop OAuth only requests read access and cannot create
> playlists.

### Reimport not-found tracks

```bash
spotify_to_tidal_reimport --input "songs not found.txt" --playlist <TIDAL_PLAYLIST_ID>
```

---

## Desktop app (Relay)

The GUI shell is **Tauri v2** (Rust): `src-tauri/` holds the shell, `src-tauri/ui/`
the frontend assets (vanilla JS, no build step), and the Python CLI remains the
engine, spawned per operation. The frontend contract (`window.relay`) is stable
across the IPC commands in `src-tauri/src/commands.rs` and their adapter in
`src-tauri/ui/relay-adapter.js`.

```bash
# dev (needs Rust + the project .venv)
npm install
npm run dev          # tauri dev

# tests
npm test             # cargo test (shell)
pytest               # engine

# packaged build (Windows: NSIS installer)
npm run build        # → src-tauri/target/release/bundle/nsis/*.exe
```

How the pieces fit together:

- **Auth entry points**: the engine exposes `spotify_to_tidal.scripts.auth_desktop`
  as the desktop entry point (PyInstaller binaries cannot take `python -c`).
- **Secure token store**: OS credential store via Rust `keyring` — tokens never
  touch the renderer.
- **Google OAuth Desktop**: implemented in Rust (`src-tauri/src/oauth.rs`, PKCE +
  loopback on 127.0.0.1); legacy read-only path, requires a publisher client.
- **YouTube sign-in (webview)**: `src-tauri/src/ytmusic_login.rs` opens a Google
  login window in its own storage partition and harvests the session cookie
  (method adapted from Zuno/JustAnotherMusicClient); the session is verified by
  the engine and stored as the standard headers file — no OAuth client needed.
- **config.yml**: in dev it lives at the repo root; in a packaged install it
  is created per-user under the app data dir on first run.
- **Engine selection**: in dev (`debug_assertions`) the shell always uses the
  project `.venv` directly; the packaged engine applies only in release
  builds (installer). A stale sidecar in `target/debug` must never override
  the `.venv` — if it did, the app would run embedded code out of date with
  `src/`.
- The engine is bundled as `relay-core.exe` (PyInstaller onefile) via
  `bundle.externalBin`. Rebuild it after engine changes (`src/`) with:

  ```bash
  .venv/Scripts/python.exe -m PyInstaller relay-core.spec --noconfirm \
      --distpath src-tauri/binaries --workpath src-tauri/target/pyinstaller
  mv -f src-tauri/binaries/relay-core.exe \
        src-tauri/binaries/relay-core-x86_64-pc-windows-msvc.exe
  ```

  The launcher (`relay_core_launcher.py`) dispatches the module names the
  shell invokes (`spotify_to_tidal`, `scripts.auth_desktop`,
  `scripts.ytmusic_browser_setup`) with the same argv contract as
  `python -m`.

QA mode (same flags as the legacy Electron shell; tauri v2 does not forward
app args through `npm run dev`, so run the dev binary directly):

```bash
cargo build --manifest-path src-tauri/Cargo.toml
RELAY_QA=1 src-tauri/target/debug/relay.exe --smoke   # env:check end-to-end, exit 0
RELAY_QA=1 src-tauri/target/debug/relay.exe --env     # diagnóstico JSON
```

---

## Tests

```bash
pip install -e ".[dev]"
pytest                 # engine (350+ tests)
npm test               # shell Rust (cargo test)
```

Tests are split by layer (`tests/unit/domain/`, `tests/unit/providers/`, etc.) so failures point at the broken layer.

---

## Architecture

```
src/spotify_to_tidal/
├── domain/          # Pure logic — no I/O, no third-party imports
│   ├── matching/    # Text normalization, scoring
│   └── exports/     # CSV + TXT writers
├── providers/       # External API adapters (spotify/, tidal/, ytmusic/)
├── services/        # Use-case orchestrators
├── infrastructure/  # Cache, rate limiter, retry, request governor
├── config/          # YAML loader + typed schema
├── cli/             # argparse entry point + commands/
└── scripts/         # Standalone tools (reimport_not_found, auth_desktop)
```

**Dependency flow:** `domain ← providers ← services ← cli/scripts ← shell (Tauri)`

- Adding a provider = one folder under `providers/` + one service
- Adding a CLI command = one file under `cli/commands/`
- Adding an export format = one writer under `domain/exports/`
- Adding a shell IPC channel = one `#[tauri::command]` in `src-tauri/src/commands.rs` + its adapter entry in `src-tauri/ui/relay-adapter.js`

---

## Troubleshooting

| Problem | Fix |
|---|---|
| Legacy OAuth says OAuth is not configured | The in-app Google sign-in needs no client; this row only affects the legacy OAuth option — add the publisher-owned `google-oauth-client.json` |
| YT Music manual connection returns empty results | Headers expired — reconnect with Google or re-run `--ytmusic-setup` |
| Tidal reports `Too many requests` during a YouTube import | Relay now cools down and adapts automatically; if it repeats often, set the YouTube-specific limits above to `3` |
| HTTP 429 from Tidal | Lower `max_concurrency` / `rate_limit` in `config.yml` |
| `spotify_to_tidal` not found | Make sure the venv is active (`Activate.ps1` / `source .venv/bin/activate`) |
