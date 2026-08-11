# YouTube Music E2E (Electron UI + CLI) Specification

## Purpose

Make the YouTube Music → Tidal flow work end-to-end from the Electron UI: the
analyze-first preview is truly non-mutating, YT OAuth fails fast instead of
hanging when credentials are missing, and after a UI-driven OAuth the sync works
with zero manual `config.yml` edits while the UI's connection state reflects the
headers file and credentials sync will actually resolve.

## Requirements

### UI-1: Analyze-first preview sends `mode:"analyze"`

The renderer (`desktop-ui/app.js` `startSyncReal`) MUST capture the one-shot
`state.ytMode` value **before** the state reset, and MUST build the yt-route
`options` from that captured value. Clicking "Analizar primero" MUST therefore
produce `options.mode === "analyze"`; the default sync button MUST produce
`mode: "sync"`. The captured value MUST be used for `options.mode` even though
`state.ytMode` is reset to `"sync"` for the next run.

#### Scenario: Analyze button clicked

- GIVEN `state.ytMode` is `"sync"` (default) and playlists are selected
- WHEN the user clicks "Analizar primero" (sets `ytMode="analyze"`) and `startSyncReal` runs
- THEN the yt `options` object carries `mode: "analyze"`, `state.ytMode` is reset to `"sync"` after capture, and `electron/main.js` maps the mode to `--ytmusic-analyze` (never `--ytmusic-sync`)

#### Scenario: Sync button clicked

- GIVEN `state.ytMode` is `"sync"`
- WHEN the user clicks the sync button and `startSyncReal` runs
- THEN `options.mode` is `"sync"` and main.js maps it to `--ytmusic-sync`

### UI-2: Pre-validate YT credentials before spawning

In `electron/main.js` `auth:start` for service `"ytmusic"`, the main process
MUST parse `config.yml` with the existing `parseConfigYml` and require non-empty,
non-placeholder values for `ytmusic.client_id` and `ytmusic.client_secret`
before spawning the child. When either value is missing, main.js MUST NOT spawn
any process and MUST return `{ ok: false, error: <actionable message> }`. A
commented-out `ytmusic:` block MUST be treated as missing credentials.

#### Scenario: config.yml has the ytmusic block commented out

- GIVEN a fresh install whose `config.yml` has the whole `ytmusic:` block commented out
- WHEN the user triggers YT OAuth connect from the UI
- THEN `auth:start` returns `ok: false` with an error naming `client_id`/`client_secret`/`config.yml` and no child process is spawned

#### Scenario: credentials present

- GIVEN `ytmusic.client_id` and `ytmusic.client_secret` are set in `config.yml`
- WHEN the user triggers YT OAuth connect from the UI
- THEN `auth:start` spawns `spotify_to_tidal --ytmusic-oauth` as today

### UI-3: Missing-credential error is immediate and actionable

When pre-validation fails (UI-2), the renderer MUST surface the error message
immediately. The message MUST instruct the user to add `client_id` and
`client_secret` to the `ytmusic` section of `config.yml`. The UI MUST NOT show an
indeterminate "connecting" state and MUST NOT wait for the 5-minute spawn
timeout.

#### Scenario: Immediate error on missing creds

- GIVEN credentials are missing and `auth:start` returns the pre-validation error
- WHEN the renderer receives the `{ ok: false, error }` result
- THEN the error text (e.g. "Falta client_id/client_secret en config.yml (sección ytmusic)") is displayed at once and no timeout/retry progress is shown

### UI-4: env:check resolves the actual headers path

`envSnapshot` in `electron/main.js` MUST compute `ytmusicOk` from the same
resolution sync uses: resolve `config.ytmusic.headers_file` with default
`.ytmusic_headers.json` relative to `PROJECT_ROOT`; `ytmusicOk` is true ONLY when
that resolved file exists AND (the resolved file name does not contain
`oauth.json` OR both `client_id` and `client_secret` are present and
non-placeholder in the parsed config).

#### Scenario: browser-headers file present

- GIVEN config has no `ytmusic.headers_file` and `.ytmusic_headers.json` exists at PROJECT_ROOT
- WHEN `env:check` runs
- THEN `ytmusicOk` is true

#### Scenario: oauth.json present but creds missing

- GIVEN config sets `ytmusic.headers_file: oauth.json`, `oauth.json` exists, and no `client_id`/`client_secret` are configured
- WHEN `env:check` runs
- THEN `ytmusicOk` is false

#### Scenario: oauth.json and creds present

- GIVEN config sets `ytmusic.headers_file: oauth.json` with `client_id`/`client_secret`, and `oauth.json` exists
- WHEN `env:check` runs
- THEN `ytmusicOk` is true

#### Scenario: headers file missing

- GIVEN config resolves to `oauth.json` (or `.ytmusic_headers.json`) and the file does not exist
- WHEN `env:check` runs
- THEN `ytmusicOk` is false even if the other file exists on disk

### UI-5: "Conectado" is truthful

The renderer's YT connection indicator MUST be driven solely by the `ytmusicOk`
value computed by `env:check` (UI-4). The UI MUST NOT show "Conectado" when the
headers file sync will actually resolve is absent, or when that file is
`oauth.json` and credentials are missing.

#### Scenario: stale oauth.json without credentials

- GIVEN `oauth.json` exists on disk but config has no `ytmusic` credentials and no `headers_file`
- WHEN the UI renders the env state after `env:check`
- THEN the YT indicator shows disconnected (no "Conectado"), despite `oauth.json` existing

#### Scenario: post-OAuth connected state

- GIVEN the OAuth write-back (CLI-4/CFG-1) has run
- WHEN the UI renders the env state after `env:check`
- THEN the YT indicator shows "Conectado" and a sync run succeeds

### CLI-1: Analyze is export-only (pinned by test)

`run_analyze_or_sync` with `ytmusic_analyze` set MUST invoke only the analyze
path (`analyze_ytmusic_against_tidal`, CSV/TXT exports) and MUST NOT call
`sync_ytmusic_to_tidal_wrapper` or any Tidal mutation helper. This contract MUST
be pinned by a pytest assertion that the sync wrapper was never called.

#### Scenario: analyze job runs

- GIVEN a `--ytmusic-analyze <playlist-id>` invocation
- WHEN `run_analyze_or_sync` executes
- THEN `analyze_ytmusic_against_tidal` is called with that playlist id, `sync_ytmusic_to_tidal_wrapper` is not called, and exactly one SUMMARY line is emitted

### CLI-2: run_oauth fails fast on non-TTY without credentials

`run_oauth` MUST check `sys.stdin.isatty()` before any `input()`/`getpass()`
call. When stdin is not a TTY and `client_id` or `client_secret` is missing, it
MUST exit non-zero (SystemExit) with a message naming `client_id`,
`client_secret`, and `config.yml`, without blocking on stdin.

#### Scenario: non-tty spawn with missing creds

- GIVEN stdin is not a TTY and config provides no YT credentials
- WHEN `run_oauth` executes
- THEN SystemExit with a non-zero code occurs before `input()` or `getpass()` is called, and the message names `client_id`/`client_secret`/`config.yml`

### CLI-3: Interactive TTY prompting is preserved

When stdin IS a TTY and credentials are missing, `run_oauth` MUST keep prompting
via `input()` and `getpass()` exactly as today, so terminal users can enter
credentials interactively.

#### Scenario: terminal user without credentials

- GIVEN stdin is a TTY and config provides no YT credentials
- WHEN `run_oauth` executes
- THEN `input()` and `getpass()` are called and the flow proceeds with the entered values

### CLI-4: Successful OAuth persists oauth.json and writes config back

On successful `setup_oauth`, `run_oauth` MUST write `oauth.json` (with
`chmod_private` applied as today) and MUST persist the `ytmusic:` config block
with `headers_file: oauth.json`, `client_id`, and `client_secret` via
`AppConfig.set_ytmusic` + `save_config`, so no manual `config.yml` edit is
required afterwards.

#### Scenario: successful OAuth run

- GIVEN credentials are present and `setup_oauth` succeeds
- WHEN `run_oauth` completes
- THEN `oauth.json` exists and the saved config loads back with `ytmusic.headers_file == "oauth.json"`, `ytmusic.client_id == <value>`, and `ytmusic.client_secret == <value>`

#### Scenario: setup_oauth failure

- GIVEN `setup_oauth` raises
- WHEN `run_oauth` executes
- THEN SystemExit with a non-zero code and a message containing "OAuth setup failed"

### CFG-1: Post-OAuth sync works with zero manual edits

After the write-back from CLI-4, a subsequent sync MUST resolve the headers file
to `oauth.json`, MUST resolve non-None `client_id`/`client_secret`, and
`open_ytmusic_session` MUST build the session with `OAuthCredentials`. The config
layer MUST round-trip all three keys through `set_ytmusic` + `save_config` +
`load_config` without loss.

#### Scenario: sync right after UI-driven OAuth

- GIVEN config contains the written `ytmusic:` block and `oauth.json` exists
- WHEN a sync job runs
- THEN `_build_context` resolves `ytmusic_headers` to `oauth.json`, client credentials are non-None, and `open_ytmusic_session` constructs `YTMusic` with `oauth_credentials`

#### Scenario: config round-trip

- GIVEN an `AppConfig` whose `set_ytmusic(headers_file="oauth.json", client_id="c", client_secret="s")` was applied and saved
- WHEN the file is loaded again
- THEN all three accessors return the written values and unrelated pre-existing keys are preserved

### CFG-2: Manual header-file users keep working

Headers resolution MUST remain config-driven only: with no `ytmusic.headers_file`
configured, the default remains `.ytmusic_headers.json`. There MUST be NO
implicit fallback to `oauth.json` in `_build_context` that could hijack manual
browser-header users. The non-OAuth session path (`clean_ytmusic_headers_file`
auto-cleanup, plain `YTMusic(headers_file, user=...)`) MUST be unchanged.

#### Scenario: browser-headers user syncs

- GIVEN config has no `ytmusic.headers_file` and `.ytmusic_headers.json` exists
- WHEN a sync job runs
- THEN resolution uses `.ytmusic_headers.json` and the non-OAuth session path behaves exactly as today

### CFG-3: Interactive OAuth flow unchanged

The TTY OAuth flow — prompts, `setup_oauth` with `open_browser=True`, filepath
`oauth.json`, `chmod_private`, and completion messages — MUST remain unchanged
for interactive users; the only addition is the config write-back after success.

#### Scenario: terminal OAuth run

- GIVEN a terminal user with credentials configured
- WHEN `--ytmusic-oauth` runs
- THEN the same browser flow and messages occur, `oauth.json` is written, and additionally the `ytmusic:` config block is persisted (no prompts or messages changed)

## Behavior Scenarios

| Path | Precondition | Action | Expected result | Verification |
|---|---|---|---|---|
| Analyze-first preview | Playlists selected, `ytMode` default `"sync"` | Click "Analizar primero" | `options.mode="analyze"` → each job runs `--ytmusic-analyze`; only CSV/TXT exports; no Tidal playlist created/modified | Manual QA G1 + `test_analyze_job_never_calls_sync_wrapper` |
| Normal sync | Playlists selected | Click sync | `options.mode="sync"` → jobs run `--ytmusic-sync`; SUMMARY lines per playlist | Existing `test_ytmusic_sync.py` suite stays green |
| Missing-creds OAuth | `ytmusic:` block commented out | Click YT OAuth connect | Immediate actionable error, no spawn, no 5-min wait | Manual QA G2 (UI-2/UI-3); backend defense: `test_run_oauth_non_tty_..._fails_fast` |
| Post-OAuth sync | Creds in config; OAuth completed from UI | Run sync (and check env state) | `oauth.json` + `ytmusic:` block written; sync resolves `oauth.json` with creds; "Conectado" shown; zero manual edits | Manual QA G3 + `test_run_oauth_success_...` + `test_set_ytmusic_..._roundtrip` |
| Manual-header path | `.ytmusic_headers.json` exists, no config override | Run sync | Resolution stays `.ytmusic_headers.json`; non-OAuth path unchanged; no oauth fallback | Existing provider/loader tests + `test_open_ytmusic_session_success` |

## Acceptance Criteria

### Backend (pytest — must pass)

1. NEW `tests/unit/cli/test_ytmusic_setup.py`:
   - `test_run_oauth_non_tty_missing_creds_fails_fast`: mock `sys.stdin.isatty()` → `False` with a cred-less ctx; assert `SystemExit` (non-zero), the message contains `client_id`/`client_secret`/`config.yml`, and `input`/`getpass` were never called (`assert_not_called`).
   - `test_run_oauth_tty_missing_creds_prompts`: `isatty()` → `True`; assert `input()` and `getpass()` are called.
   - `test_run_oauth_success_writes_oauth_and_config`: creds present, `ytmusicapi.setup_oauth` mocked; assert it was called with `client_id`, `client_secret`, `filepath="oauth.json"`, `open_browser=True`; then load the saved config file and assert `ytmusic_headers_file() == "oauth.json"`, `ytmusic_client_id()`, `ytmusic_client_secret()`.
   - `test_run_oauth_setup_failure_exits`: `setup_oauth` raises; assert `SystemExit` with "OAuth setup failed".
2. `tests/unit/cli/test_ytmusic_sync.py` — extend `test_analyze_job_emits_single_summary` (or add `test_analyze_job_never_calls_sync_wrapper`): patch `sync_ytmusic_to_tidal_wrapper`, run the analyze job, assert `sync_ytmusic_to_tidal_wrapper.assert_not_called()` while `analyze_ytmusic_against_tidal` was called with the playlist id and one SUMMARY is emitted.
3. `tests/unit/config/test_loader.py` — extend:
   - `test_ytmusic_accessors_default_when_block_absent`: `AppConfig()` without `ytmusic` → `ytmusic_headers_file() == ".ytmusic_headers.json"`, `ytmusic_client_id()`/`ytmusic_client_secret()` are `None`.
   - `test_set_ytmusic_merge_and_save_roundtrip`: `set_ytmusic(headers_file="oauth.json", client_id=..., client_secret=...)` on a config with pre-existing keys, `save_config` to tmp path, `load_config` → accessors return written values and unrelated keys preserved.
4. `tests/unit/providers/test_ytmusic.py` — extend:
   - `test_open_ytmusic_session_oauth_missing_creds_raises_value_error`: `Path.exists` patched `True`; `open_ytmusic_session("oauth.json")` → `ValueError` mentioning `client_id`/`client_secret`/`config.yml`.
   - `test_open_ytmusic_session_oauth_with_creds_builds_credentials`: `Path.exists` patched `True`, `YTMusic` mocked; call with `client_id`/`client_secret` → `YTMusic` called with `oauth_credentials` (an `OAuthCredentials` carrying the values).
   - `test_open_ytmusic_session_oauth_skips_header_cleanup`: `clean_ytmusic_headers_file` patched; oauth path → `assert_not_called`.
5. Full suite: `pytest` passes with all existing tests staying green.

### Manual QA checklist (JS side — no JS runner)

- G1: Click "Analizar primero" → job output shows `--ytmusic-analyze` per playlist; UI shows the analyze summary ("Analizando"); no Tidal playlist created or modified.
- G2: With the `ytmusic:` block commented out, click YT OAuth connect → immediate error naming `client_id`/`client_secret`/`config.yml`; no child process spawned; no 5-minute wait.
- G3: With credentials in config, run YT OAuth from the UI → `oauth.json` AND a `ytmusic:` block (three keys) written to `config.yml`; env state shows "Conectado"; a sync run succeeds resolving `oauth.json` with zero manual edits. Delete `oauth.json` → "Conectado" disappears.
- Regression: `spotify_to_tidal --ytmusic-setup` browser-header flow unchanged; CLI TTY `--ytmusic-oauth` still prompts interactively; `--ytmusic-analyze` from CLI still exports only.

## Constraints & Non-Goals

- No changes to matching/search/scoring algorithms.
- No changes to the Spotify (`st`) or Tidal-copy (`tt`) routes.
- No new JS test infrastructure (`test_command` remains pytest).
- No behavior change to the browser-headers setup path (`--ytmusic-setup`).
- No OAuth runtime changes in `providers/ytmusic/auth.py` — the OAuth session path is functional; only config write-back and `env:check` truthfulness change.
- No implicit `oauth.json` fallback in headers resolution (explore option b is rejected): resolution stays config-driven so manual header-file users are unaffected.
- `save_config` rewrites `config.yml` via `yaml.safe_dump` and drops user comments; accepted (config.yml is a generated template). If design chooses the append-only mitigation, the observable behavior after the change must be identical: the three `ytmusic:` keys persisted.
- `refresh_ytmusic_browser_auth` (dead code) is not touched.
