---
title: Fix YouTube Music → Tidal E2E from Electron UI
date: 2026-08-11
status: archived
---

# Fix YouTube Music → Tidal E2E from Electron UI

## Intent

Make the YouTube Music → Tidal flow work end-to-end from the Electron UI: the
analyze-first preview must be truly non-mutating, YouTube Music OAuth must fail
fast instead of hanging when credentials are missing, and after a UI-driven
OAuth the sync must work with zero manual `config.yml` edits while the UI's
"Conectado" state reflects what sync will actually resolve. This proposal
refines the earlier draft to match the evidence in `explore.md` (same change,
no new scope).

## Problem

Three defects (G1–G3) break the E2E flow. Evidence below quotes
`openspec/changes/fix-ytmusic-electron-e2e/explore.md`.

### G1 — Analyze-first preview performs a full sync

- `desktop-ui/app.js:1348-1356` builds `options.mode` from `state.ytMode`
  **after** the one-shot reset to `"sync"` (app.js:1313), so the analyze button
  always sends `mode:"sync"`. Pure frontend ordering bug.
- `electron/main.js:598` maps `mode:"analyze"` → `--ytmusic-analyze` correctly,
  but that branch is unreachable from the UI.
- Backend is confirmed non-mutating for `--ytmusic-analyze`
  (`cli/commands/ytmusic_sync.py:122-143`; the only Tidal mutation helpers are
  called from `sync_ytmusic_to_tidal`, `services/ytmusic_sync_service.py`
  ~330-371). No backend change needed for G1; the backend contract must be
  pinned by a test so the frontend fix rests on a verified base.

### G2 — YT OAuth hangs when client_id/client_secret are missing

- `cli/commands/ytmusic_setup.py:24-37` falls back to `input()`/`getpass()`
  when creds are missing; the Electron spawn (main.js:136-150) leaves stdin as
  an open pipe, so the prompt blocks until the 5-minute timeout (main.js:464)
  kills the child. The UI then shows a generic timeout error.
- The whole `ytmusic:` block is commented out in `config.yml`
  (`example_config.yml:28-33`), so `client_id` resolves to None
  (`config/loader.py:50-52`) — every fresh install hits this path.
- `env:check` (main.js:398-400) only checks file existence, never the
  credentials, so the UI gives no warning before the hang.

### G3 — Post-OAuth sync resolves a different headers file than the UI claims

- Headers resolution: `cli/app.py:175-178` → `config.ytmusic_headers_file`
  (`config/loader.py:41-42`) defaults to `.ytmusic_headers.json`; there is no
  `oauth.json` fallback.
- `run_oauth` (`ytmusic_setup.py:41-56`) writes `oauth.json` but only prints
  instructions; it never writes the `ytmusic:` config block.
- The OAuth runtime path additionally requires client creds in config
  (`providers/ytmusic/auth.py:174-184`), so writing `headers_file` alone would
  not suffice — the config write-back must include all three keys.
- UI "Conectado" (app.js:548, 596) and `env:check` (main.js:398-400) are based
  on `oauth.json` existence, not on the path sync will resolve → "Conectado"
  while sync fails with `FileNotFoundError`/`ValueError`.

## Goals

1. Analyze-first preview must never write to the user's Tidal library (no
   playlist creation/modification, no track adds).
2. YT OAuth with missing `client_id`/`client_secret` fails fast with an
   actionable message — in the UI and from any non-interactive caller; it never
   hangs.
3. After a successful UI-driven OAuth, sync works with zero manual
   `config.yml` edits, and "Conectado" is shown only when the credentials and
   headers file sync actually resolves are present.

## Non-Goals

- No changes to matching/search/scoring algorithms.
- No changes to the Spotify (st) or Tidal-copy (tt) routes.
- No new JS test infrastructure (`test_command` remains pytest).
- No behavior change to the browser-headers setup path (`--ytmusic-setup`).
- No OAuth runtime changes in `providers/ytmusic/auth.py` — the OAuth session
  path is functional today; the gap is config write-back and `env:check`
  truthfulness.

## Success Criteria

### Backend (pytest — must pass)

1. NEW `tests/unit/cli/test_ytmusic_setup.py`:
   - `run_oauth` with missing creds on a non-tty stdin exits (SystemExit) with
     a message naming `client_id`/`client_secret`/`config.yml`, before any
     `input()`/`getpass()` call (no stdin blocking).
   - `run_oauth` with missing creds on a tty still prompts interactively
     (terminal UX unchanged).
   - `run_oauth` with creds present completes and persists `oauth.json` AND
     writes back the `ytmusic:` config block (`headers_file: oauth.json`,
     `client_id`, `client_secret`).
2. `tests/unit/config/test_loader.py` (extended): `ytmusic` accessor defaults
   when the block is absent/commented; `set_ytmusic` merge; `save_config`
   roundtrip preserves the written keys.
3. `tests/unit/providers/test_ytmusic.py` (extended): `oauth.json` + missing
   creds → `ValueError`; `oauth.json` + creds → session built with
   `OAuthCredentials`; no header-file cleanup for oauth files.
4. `tests/unit/cli/test_ytmusic_sync.py` (extended): analyze job must not call
   the sync wrapper (`assert_not_called`) — pins the non-mutating backend
   contract G1 relies on.
5. Full suite: `pytest` passes with existing tests staying green.

### CLI behaviors (verifiable by hand)

6. `spotify_to_tidal --ytmusic-oauth` with missing creds from a non-tty exits
   immediately with the actionable message — no hang, no 5-minute wait.
7. `spotify_to_tidal --ytmusic-oauth` with creds present results in
   `oauth.json` plus a `ytmusic:` block in `config.yml`; a subsequent sync
   resolves `oauth.json` with the creds and succeeds without manual edits.
8. `--ytmusic-analyze` continues to produce exports only; no Tidal playlist is
   created or modified (existing analyze tests + criterion 4).

### UI (manual QA checklist — no JS runner; must hold in each state)

9. G1: clicking "Analizar primero" sends `mode:"analyze"` (main.js maps to
   `--ytmusic-analyze`); no Tidal playlist created/modified; UI shows the
   analyze summary, not sync results.
10. G2: clicking YT OAuth connect with `client_id`/`client_secret` missing
    shows an immediate, actionable error (e.g., "Falta client_id/client_secret
    en config.yml (sección ytmusic)") without spawning a process or waiting.
11. G3: `env:check` resolves the same headers file sync will use — "Conectado"
    shown only when that file exists (and, for `oauth.json`, when creds are
    present). After UI OAuth plus the backend write-back, the env state shows
    "Conectado" and a sync run succeeds with zero manual `config.yml` edits.

## Affected Areas

- `electron/main.js` — `auth:start` ytmusic pre-validation before spawn;
  `env:check` ytmusic resolution truthfulness.
- `desktop-ui/app.js` — analyze mode capture (G1 only; minimal change).
- `src/spotify_to_tidal/cli/commands/ytmusic_setup.py` — non-tty fail-fast;
  config write-back after OAuth.
- `src/spotify_to_tidal/config/loader.py` — reuse existing
  `set_ytmusic`/`save_config`; no new APIs expected.
- Tests: `tests/unit/cli/test_ytmusic_setup.py` (new); `test_loader.py`,
  `test_ytmusic.py`, `test_ytmusic_sync.py` (extended).

## Risks

- `save_config` rewrites `config.yml` via `yaml.safe_dump` and drops user
  comments. Accepted for this change (`config.yml` is a generated template); if
  unacceptable, fall back to appending a `ytmusic:` block only when none exists
  — decision belongs to design.
- main.js pre-validation relies on the minimal `parseConfigYml` parser (flat
  keys + one indent level); adequate for the `ytmusic:` block, and commented
  blocks must be treated as missing (already the case).
- G1 and the JS-side of G2/G3 have no automated tests (no JS runner);
  mitigated by the backend analyze contract test (criterion 4) plus the manual
  QA checklist.

## Rollback

- Each fix is independently revertible: G1 is a few-line `app.js` change; G2 is
  a pre-spawn guard plus a non-tty exit; G3 is a write-back in
  `ytmusic_setup.py` plus an `env:check` change in `main.js`. Reverting any one
  piece leaves the other two intact. No schema or data migrations involved.

## Out of Scope / Future Work

- `refresh_ytmusic_browser_auth` is dead code (no callers/tests) — not touched
  here; candidate for later removal.
- Resumable/partial sync progress and long-session token refresh UX are future
  work.
- Preserving user comments across `save_config`, and a sidecar credentials
  file, are noted alternatives if comment loss becomes an issue.
