# Exploration — fix-ytmusic-electron-e2e

Branch: `slice-b/tt-wiring` (HEAD = 644e234). Store: openspec. No skills were injected
(`skill_resolution: none`). Exploration only — no source modified.

---

## G1 — Analyze-first preview actually runs a full sync

### Current code evidence

`desktop-ui/app.js` (HEAD 644e234 applied — the commit is the branch tip):

```js
// app.js:92 (state init)
  ytMode: "sync", // F2a: "sync" | "analyze" (preview sin tocar Tidal)

// app.js:1614-1619 (Analyze button)
$("btnAnalyze").addEventListener("click", () => {
  if (state.syncStarting || !reviewScopeReady()) return;
  state.ytMode = "analyze";
  state.syncStarting = true;
  goTo(3);
  startSync();
```

```js
// app.js:1305-1319 (startSyncReal — commit 644e234's capture/reset block)
  state.realStats = SummaryParser.createStats();
  state.cancelRequested = false;

  // Modos one-shot: capturarlos ANTES de resetear el estado (los botones
  // los setean y esta función los consume para armar options).
  const reimportName = state.reimportName;
  const analyzeMode = state.ytMode === "analyze";
  const shareFavorites = state.shareFavorites;
  state.reimportName = null;
  if (analyzeMode) state.ytMode = "sync";
  state.shareFavorites = false;
  state.lastJobKind = shareFavorites
    ? "favorites-export"
    : analyzeMode ? "analyze" : "sync";
```

```js
// app.js:1348-1356 (yt options — reads state AFTER the reset)
  } else if (route === "yt") {
    const targetName = ($("ytTargetName").value || "").trim();
    options = {
      mode: state.ytMode,        // ← already reset to "sync" at line 1313
      playlists: [...state.selected],
      ...(targetName ? { targetName } : {}),
    };
  }
```

`electron/main.js` sync:start yt branch (lines 590-608):

```js
// main.js:598
    const flag = options.mode === "analyze" ? "--ytmusic-analyze" : "--ytmusic-sync";
    const targetArgs = ...;
    for (const id of options.playlists || []) {
      if (typeof id !== "string" || !id) continue;
      if (id === "LM" && options.mode !== "analyze") {
        jobs.push(["-m", "spotify_to_tidal", "--ytmusic-liked", ...targetArgs]);
      } else {
        jobs.push(["-m", "spotify_to_tidal", flag, id, ...targetArgs]);
      }
```

So main.js maps `mode:"analyze"` → `--ytmusic-analyze` correctly (and the LM case keeps
analyze on the analyze flag); it is reachable only if the renderer actually sends
`mode:"analyze"` — which it never does (see below).

Backend dispatch (`src/spotify_to_tidal/cli/app.py`):

```python
# app.py:175-179 (_build_context)
    config = load_config(args.config)
    ytmusic_headers = args.ytmusic_headers
    if ytmusic_headers == ".ytmusic_headers.json":
        ytmusic_headers = config.ytmusic_headers_file(default=ytmusic_headers)
# app.py:203-207 (dispatch)
        if args.ytmusic_analyze or args.ytmusic_sync or args.ytmusic_liked:
            from .commands.ytmusic_sync import run_analyze_or_sync
            run_analyze_or_sync(ctx)
```

`ytmusic_sync.py:122-143` (`_run_ytmusic_sync`): `if args.ytmusic_analyze or (dry …)` →
`analyze_ytmusic_against_tidal(...)` (CSV/TXT exports only); `else` →
`sync_ytmusic_to_tidal_wrapper(...)` (create/find playlist + add tracks). Verified in
`services/ytmusic_sync_service.py`: `analyze_ytmusic_against_tidal` never calls
`sync_ytmusic_to_tidal`/`create_playlist`/`add_multiple_tracks_to_playlist` — the ONLY
Tidal mutation helpers (`create_playlist`, `add_multiple_tracks_to_playlist`) are called
from `sync_ytmusic_to_tidal` (lines ~330-371). **Backend is truly non-mutating for
`--ytmusic-analyze`.**

### Root cause

Commit 644e234 fixed the capture/reset *ordering* for the UI title and `lastJobKind`
(boolean `analyzeMode`), but `options.mode` is built from `state.ytMode` **after** the
reset to `"sync"` (app.js:1353 vs 1313). Therefore `syncStart({route:"yt", options})`
always carries `mode:"sync"`, main.js:598 always picks `--ytmusic-sync`, and the analyze
button runs a full sync. The main.js mapping is correct but unreachable. Pure frontend
bug; no backend change needed for G1.

### Fix options

1. **Capture the mode string, not a boolean** (recommended). In `startSyncReal`:
   ```js
   const ytMode = state.ytMode;                       // before reset
   if (ytMode === "analyze") state.ytMode = "sync";   // reset (one-shot)
   ...
   options = { mode: ytMode, playlists: [...state.selected], ... };
   ```
   Files: `desktop-ui/app.js` (2-3 lines). Tests: none (no JS runner); covered by manual
   QA + existing contract (main.js mapping already tested by usage). Risk: minimal —
   `analyzing`/`lastJobKind` keep using `analyzeMode` unchanged.
2. Reorder so options are built before the state reset. Equivalent outcome, larger diff;
   not recommended (capture-const is the established pattern in this function).
3. Backend fail-closed on mode: make main.js reject unknown yt modes
   (`mode !== "analyze" && mode !== "sync"` → `{ok:false}`). Defense-in-depth only; does
   not fix the analyze button. Optional.

### Recommendation

Option 1, single-file edit in `desktop-ui/app.js`. Add a comment tying `mode` to the
captured const (the existing comment at app.js:1307 already documents the intent).

---

## G2 — YT OAuth hangs on missing config

### Current code evidence

`electron/main.js` auth:start ytmusic case (lines 443-475):

```js
ipcMain.handle("auth:start", async (event, service, options) => {
  if (activeChild) return { ok: false, error: "Ya hay un proceso en curso" };
  const snippets = {
    spotify: [...],
    tidal: ["-c", TidalCopy.tidalAuthSnippet(options && options.account)],
    ytmusic: ["-m", "spotify_to_tidal", "--ytmusic-oauth"],   // main.js:458
  };
  if (!snippets[service]) return { ok: false, error: "Servicio desconocido" };

  let lastLine = null;
  const result = await runPython(snippets[service], {
    timeoutMs: 5 * 60 * 1000,          // main.js:464 — the 5-min hang
    onLine: (line) => { ... sendToRenderer(event, "auth:line", line); },
  });
  if (result.ok && service === "ytmusic") {
    const ok = fs.existsSync(path.join(PROJECT_ROOT, "oauth.json")) ||
      fs.existsSync(path.join(PROJECT_ROOT, ".ytmusic_headers.json"));
    return { ok, error: ok ? null : "OAuth terminado pero no se encontró oauth.json" };
  }
```

`runPython` spawn (main.js:136-150): `spawn(PYTHON, args, { cwd, windowsHide, detached,
env })` — **no `stdio` option** → stdin defaults to a pipe that is never written to and
never closed. `input()`/`getpass()` on that pipe block forever → killed by the 5-min
timeout.

`src/spotify_to_tidal/cli/commands/ytmusic_setup.py:24-37`:

```python
def run_oauth(ctx) -> None:
    """Run the YouTube Music OAuth flow and persist the token to oauth.json."""
    import ytmusicapi

    client_id = ctx.ytmusic_client_id
    client_secret = ctx.ytmusic_client_secret
    if not client_id or not client_secret:
        print(
            "To setup OAuth, you must provide your Google Cloud Client ID "
            "and Client Secret."
        )
        client_id = input("Enter Client ID: ").strip()                # blocks on pipe
        client_secret = getpass.getpass("Enter Client Secret: ").strip()
    if not client_id or not client_secret:
        sys.exit("Client ID and Client Secret cannot be empty.")
```

`config.yml`: the whole `ytmusic:` block is commented out (identical in
`example_config.yml` lines 28-33) → `config.ytmusic_client_id()` returns None
(`config/loader.py:50-52`).

`env:check` (main.js:386-426): `envSnapshot` parses config.yml via `parseConfigYml`
(own minimal parser, main.js:19-55 — supports indented key-value blocks like the
`spotify:`/`ytmusic:` sections; no new deps needed) and checks **spotify** credentials,
but for ytmusic only checks file existence (`ytOk`, main.js:398-400) — never
client_id/client_secret. Precedent for option (b) already exists in the spotify branch
(main.js:390-396).

### Root cause

`run_oauth` falls into interactive `input()`/`getpass()` when creds are missing; under
Electron's spawn, stdin is an open pipe, so the prompt blocks until the 5-minute
timeout kills the child. The UI then shows a generic timeout error.

### Fix options

a) **CLI fail-fast on non-tty (recommended, backend, 3 lines)**. In `run_oauth`, before
   `input()`:
   ```python
   if not sys.stdin.isatty():
       sys.exit(
           "YouTube Music OAuth needs client_id/client_secret in config.yml "
           "(ytmusic section). No interactive prompt available."
       )
   ```
   Files: `src/spotify_to_tidal/cli/commands/ytmusic_setup.py`. Tests: NEW
   `tests/unit/cli/test_ytmusic_setup.py` (mock `sys.stdin.isatty()==False` → SystemExit
   before `input` is called). Risk: none for terminal users (isatty true → prompt as
   before).
b) **main.js pre-validation before spawn (recommended, primary UX)**. In
   `auth:start`, ytmusic case: parse config.yml with the existing `parseConfigYml`,
   require `ytmusic.client_id`/`client_secret` (and not placeholder empty), else
   `return { ok:false, error: "Falta client_id/client_secret en config.yml (sección
   ytmusic)" }` without spawning. Files: `electron/main.js` (~8 lines). Tests: none
   (no JS runner) — manual QA. Risk: parser limitations (no nested lists; fine here);
   commented-out block yields no `ytmusic` key → correctly treated as missing.
c) Backend `validate()` helper surfaced via `env:check`. Heavier; env:check already
   parses in JS (option b covers it). Not recommended.

### Recommendation

(b) primary (immediate, no process spawn, reuses `parseConfigYml` precedent from the
spotify check) **plus** (a) as defense-in-depth so ANY non-tty caller (CLI scripts,
CI) fails fast instead of hanging. Both are cheap; neither touches sync behavior.

---

## G3 — Post-OAuth sync reads wrong headers_file

### Current code evidence

Headers resolution (`cli/app.py:175-178`):

```python
    config = load_config(args.config)
    ytmusic_headers = args.ytmusic_headers
    if ytmusic_headers == ".ytmusic_headers.json":
        ytmusic_headers = config.ytmusic_headers_file(default=ytmusic_headers)
```

`AppConfig.ytmusic_headers_file` (`config/loader.py:41-42`):
`return self.ytmusic.get("headers_file") or default` — default `.ytmusic_headers.json`,
**no oauth.json fallback**; with the commented-out config block it always resolves to
`.ytmusic_headers.json`.

`providers/ytmusic/auth.py`:

```python
# auth.py:159-167
        if not path.exists():
            raise FileNotFoundError(
                f"YouTube Music headers file not found: {headers_file}\n"
                "Run `spotify_to_tidal --ytmusic-setup` to create it interactively, ..."
            )
        is_oauth = "oauth.json" in path.name
# auth.py:174-184
        if is_oauth:
            if not client_id or not client_secret:
                raise ValueError(
                    "To use OAuth, you must provide both client_id and "
                    "client_secret in your config.yml."
                )
            from ytmusicapi import OAuthCredentials
            creds = OAuthCredentials(client_id, client_secret)
            return YTMusic(headers_file, user=user, oauth_credentials=creds)
```

env check (`main.js:398-400`) and UI "Conectado" (`app.js:548`, `app.js:596`):
`ytmusicOk = root/.ytmusic_headers.json OR root/oauth.json exists` — **not** the path
sync will actually resolve, and **not** client creds presence. After UI OAuth,
`oauth.json` exists → "Conectado" even though sync resolves `.ytmusic_headers.json`
→ `FileNotFoundError` (or ValueError if pointed at oauth.json without creds).

`run_oauth` (`ytmusic_setup.py:41-56`): writes `oauth.json`, then only *prints*
"update config.yml … headers_file: oauth.json / client_id / client_secret" — never
writes config. So OAuth itself is functional via CLI (ytmusicapi `setup_oauth` +
`OAuthCredentials`), but requires a manual config step; `refresh_ytmusic_browser_auth`
is dead code (defined/exported in auth.py + `providers/ytmusic/__init__.py`, no callers,
no tests) — the OAuth path does not depend on it.

### Root cause

Three-way mismatch: UI "Conectado" is based on `oauth.json` existence; sync resolution
is based on `config.ytmusic.headers_file` (default `.ytmusic_headers.json`); and the
OAuth runtime path additionally requires `client_id`/`client_secret` in config
(auth.py:176-181). `run_oauth` never writes any of the three keys back.

### Fix options

a) **run_oauth writes config back (backend, recommended)**. After `setup_oauth`
   success: `ctx.config.set_ytmusic(headers_file="oauth.json", client_id=…,
   client_secret=…)` + `save_config(ctx.config, ctx.args.config)`. Files:
   `ytmusic_setup.py` (+ reuse `AppConfig.set_ytmusic`, `save_config` — both exist,
   loader.py:76-82, 98-103). Tests: NEW `tests/unit/cli/test_ytmusic_setup.py` +
   extend `tests/unit/config/test_loader.py` (set_ytmusic merge). Risk: `save_config`
   rewrites the whole file via `yaml.safe_dump` → **user comments in config.yml are
   lost**. Mitigations: (i) accept & document (config.yml is a generated template), or
   (ii) only append a `ytmusic:` block when none exists (preserve comments when the
   block is absent), or (iii) write creds to a sidecar file and make
   `open_ytmusic_session` fall back to it (more invasive). Note (a) is REQUIRED for
   "zero manual config.yml edits" because the OAuth runtime path needs client_id/secret
   (auth.py:176-181) — writing only headers_file is insufficient.
b) **Resolution fallback (backend, optional)**. In `app.py _build_context`: if flag is
   default AND config has no `headers_file` AND `oauth.json` exists AND
   client creds present → use `oauth.json`. Files: `app.py` (+ tests in
   `tests/unit/cli/test_app.py`). Risk: changes behavior for manual users who use
   browser headers but have a stale `oauth.json` and no config entry — must be gated on
   creds presence. With (a) in place this becomes unnecessary; keep as fallback only if
   (a) is rejected.
c) **env:check validates the resolved path + creds (recommended)**. `envSnapshot`:
   resolve `config.ytmusic.headers_file` (default `.ytmusic_headers.json`, relative to
   PROJECT_ROOT), check existence of THAT file; if the resolved name contains
   `oauth.json`, also require `client_id`/`client_secret` in config. UI shows
   "Conectado" only when the file sync will actually use exists. Files: `main.js`
   envSnapshot (~6 lines) + `app.js` (no change — reads `ytmusicOk`). Tests: none (JS);
   manual QA. Risk: none to CLI behavior.
d) Combined a+c — UI-driven OAuth writes oauth.json AND config (a), and env:check
   reflects reality (c): after OAuth, "Conectado" ⇔ sync works. This satisfies proposal
   goal 3 exactly.

### Recommendation

**a + c (option d)**. Skip (b) unless (a) is rejected (it would otherwise change
behavior for manual browser-header users). `open_ytmusic_session` OAuth path is
confirmed functional today via CLI (setup_oauth → oauth.json → OAuthCredentials with
creds from config); no changes needed in auth.py.

---

## Existing tests touching these areas

- `tests/unit/cli/test_ytmusic_sync.py` — `test_sync_job_emits_per_playlist_summary`
  (SUMMARY contract), `test_sync_job_streams_progress_lines` (PROGRESS lines),
  `test_sync_job_with_target_name_passes_it_through`, `test_analyze_job_emits_single_summary`
  (analyze mock called, one SUMMARY), `test_dry_run_forces_analyze_without_exports`,
  `test_liked_songs_job_uses_liked_id`, `test_missing_playlist_id_still_exits`,
  `test_dry_run_with_sync_is_rejected`. No test asserts the sync wrapper is NOT called
  on analyze — extend `test_analyze_job_emits_single_summary` with
  `sync_ytmusic_to_tidal_wrapper.assert_not_called()`.
- `tests/unit/providers/test_ytmusic.py` — `test_open_ytmusic_session_missing_file_raises`
  (FileNotFoundError), `test_open_ytmusic_session_runtime_error_wraps`,
  `test_open_ytmusic_session_success` (headers path). **No OAuth-path tests** — extend
  with: oauth.json + missing creds → ValueError (auth.py:176-181); oauth.json + creds →
  `YTMusic` called with `oauth_credentials`; `clean_ytmusic_headers_file` not called for
  oauth files.
- `tests/unit/config/test_loader.py` — `test_load_config_missing_file_returns_empty`,
  `test_load_config_invalid_yaml_returns_empty`, `test_load_config_parses_full_yaml`,
  `test_save_config_roundtrips`. Extend: `ytmusic_headers_file` default when block
  commented/missing; `set_ytmusic` merge; client accessors.
- `tests/unit/cli/test_app.py` — parser/dispatcher tests
  (`test_parser_has_core_flags`, `test_dispatcher_routes_tidal_copy`, …). Extend:
  `_build_context` headers resolution (default vs config override; oauth fallback if b).
- NO tests exist for `ytmusic_setup.py` (`run_oauth`/`run_browser_setup`) — create
  `tests/unit/cli/test_ytmusic_setup.py`.

## Docs stating intended behavior

- `README.md:58-62` — "One-time setup — pick one method: `spotify_to_tidal
  --ytmusic-setup` (browser headers, expires ~1h) / `spotify_to_tidal --ytmusic-oauth`
  (Google OAuth, recommended for long sessions)".
- `PRODUCT.md:26` — "Los flujos de autenticación abren el navegador del usuario (…,
  OAuth de YouTube Music)".
- `PRODUCT.md:39` — "Las sesiones de YouTube Music por headers expiran (~1 h);
  `oauth.json` cubre sesiones largas".
- No doc promises auto-config writes; nothing contradicts fixing G2/G3.

## Config loading map

- Backend: `src/spotify_to_tidal/config/loader.py` — `load_config` (yaml.safe_load,
  missing/invalid → empty AppConfig), `save_config` (safe_dump, **drops comments**),
  `AppConfig.set_ytmusic` (mutation helper exists), accessors
  `ytmusic_headers_file/ytmusic_user/ytmusic_client_id/ytmusic_client_secret`. Loader
  tests live at `tests/unit/config/test_loader.py`.
- Electron: main.js does NOT use the backend loader — it has its own minimal
  `parseConfigYml` (main.js:19-55, supports flat keys + one indented block level, used
  for the spotify env check) and reads `config.yml` directly via
  `fs.readFileSync(path.join(PROJECT_ROOT, "config.yml"))` (main.js:386-391). It CAN
  already read the `ytmusic:` block today; it just doesn't.

## Test files needing new/extended tests

1. `tests/unit/cli/test_ytmusic_sync.py` — extend (analyze never calls sync wrapper).
2. `tests/unit/providers/test_ytmusic.py` — extend (OAuth path: ValueError without
   creds; OAuthCredentials happy path; no header cleanup on oauth files).
3. `tests/unit/cli/test_ytmusic_setup.py` — NEW (non-tty fail-fast; tty prompts mocked;
   success writes oauth.json + config via save_config).
4. `tests/unit/config/test_loader.py` — extend (ytmusic accessor defaults; set_ytmusic
   merge/save roundtrip).
5. `tests/unit/cli/test_app.py` — extend only if G3 option (b) lands (headers
   resolution incl. oauth fallback).
6. JS changes (G1 app.js; G2(b)/G3(c) main.js) — no JS runner (test_command=pytest);
   cover via manual QA checklist in the design doc.
