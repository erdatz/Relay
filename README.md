# spotify_to_tidal — refactored

CLI tool to sync music between **Spotify**, **YouTube Music** and **Tidal**. Built for large libraries — ISRC fast-path, fuzzy matching, retry/rate-limit handling, parallel processing.

---

## Requirements

- **Python ≥ 3.10**
- A [Spotify Developer](https://developer.spotify.com/dashboard/applications) app (client ID + secret)
- A Tidal account (free or premium)

---

## Quick start

```bash
# 1. Clone
git clone <repo>
cd spotify_to_tidal-refactored

# 2. Create venv + install
python -m venv .venv

# Windows:  .venv\Scripts\Activate.ps1
# Linux/Mac: source .venv/bin/activate

pip install --upgrade pip
pip install -e .

# 3. Configure
cp example_config.yml config.yml    # Windows: copy example_config.yml config.yml
# Edit config.yml with your Spotify credentials

# 4. Run
spotify_to_tidal --help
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

The Electron app uses the official Google OAuth desktop flow: the user clicks
**Continue with Google**, chooses an account in the system browser, and returns
to Relay automatically. Relay only requests read access to YouTube and stores
the renewable token encrypted with the operating system credential store.

Publisher setup (once per distributed app, not once per user):

1. Enable **YouTube Data API v3** in the Google Cloud project.
2. Configure the OAuth consent screen and create a **Desktop app** OAuth client.
3. Download the client JSON as `google-oauth-client.json` in the project root.
   Packaged builds must copy that file to Electron's resources directory.

`google-oauth-client.example.json` documents the expected shape. For local CI
or development, `RELAY_GOOGLE_CLIENT_ID` and `RELAY_GOOGLE_CLIENT_SECRET` are
also supported. The real JSON is ignored by Git.

The CLI keeps its existing compatibility methods:

```bash
spotify_to_tidal --ytmusic-setup     # browser headers (manual fallback)
spotify_to_tidal --ytmusic-oauth     # legacy ytmusicapi OAuth
```

Coverage note: the official YouTube Data API exposes playlists owned by the
account and the account's YouTube-wide likes. It does not expose every saved
album or auto-generated shelf from the YouTube Music app, and likes may include
non-music videos. Relay keeps the manual `ytmusicapi` connection for users who
need that broader YouTube Music-specific library surface.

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
spotify_to_tidal                                    # all playlists + favorites
spotify_to_tidal --uri <PLAYLIST_ID>                # single playlist
spotify_to_tidal --sync-favorites                   # only favorites
spotify_to_tidal --tidal-favorites-to-playlist "Name"  # Tidal liked → shareable playlist
```

### YouTube Music → Tidal

```bash
spotify_to_tidal --ytmusic-list                     # list playlists
spotify_to_tidal --ytmusic-analyze <ID>             # preview matches + CSV/TXT export
spotify_to_tidal --ytmusic-sync <ID>                # full sync (analyze + create + add)
spotify_to_tidal --ytmusic-liked                    # sync liked songs
```

### Reimport not-found tracks

```bash
spotify_to_tidal_reimport --input "songs not found.txt" --playlist <TIDAL_PLAYLIST_ID>
```

---

## Tests

```bash
pip install -e ".[dev]"
pytest
```

Tests are split by layer (`tests/unit/domain/`, `tests/unit/providers/`, etc.) so failures point at the broken layer.

---

## Architecture

```
src/spotify_to_tidal/
├── domain/         # Pure logic — no I/O, no third-party imports
│   ├── models/     # Track, Playlist, MatchResult
│   ├── matching/   # Text normalization, scoring
│   └── exports/    # CSV + TXT writers
├── providers/      # External API adapters (spotify/, tidal/, ytmusic/)
├── services/       # Use-case orchestrators
├── infrastructure/ # Cache, rate limiter, retry
├── config/         # YAML loader + typed schema
├── cli/            # argparse entry point + commands/
└── scripts/        # Standalone tools (reimport_not_found)
```

**Dependency flow:** `domain ← providers ← services ← cli/scripts`

- Adding a provider = one folder under `providers/` + one service
- Adding a CLI command = one file under `cli/commands/`
- Adding an export format = one writer under `domain/exports/`

---

## Troubleshooting

| Problem | Fix |
|---|---|
| Google connection says OAuth is not configured | Add the publisher-owned `google-oauth-client.json`; end users should never provide it |
| YT Music manual connection returns empty results | Headers expired — reconnect with Google or re-run `--ytmusic-setup` |
| Tidal reports `Too many requests` during a YouTube import | Relay now cools down and adapts automatically; if it repeats often, set the YouTube-specific limits above to `3` |
| HTTP 429 from Tidal | Lower `max_concurrency` / `rate_limit` in `config.yml` |
| `spotify_to_tidal` not found | Make sure the venv is active (`Activate.ps1` / `source .venv/bin/activate`) |
