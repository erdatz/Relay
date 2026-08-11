# Design — Fix YouTube Music → Tidal E2E from Electron UI

Source: `proposal.md`, `explore.md`, `specs/ytmusic-e2e/spec.md`; source spot-checks done
(app.js, main.js, preload.js, ytmusic_setup.py, loader.py, cli/app.py, ytmusic_sync.py,
auth.py, test files). No source modified — design only.

## Decision summary

| # | Decision | Files |
|---|---|---|
| G1 | Capture `const ytMode = state.ytMode` before the one-shot reset; build yt `options.mode` from it. No main.js change (mapping at main.js:598 already correct). | `desktop-ui/app.js` |
| G2 | main.js `auth:start` pre-validates `ytmusic.client_id`/`client_secret` from `parseConfigYml(config.yml)` before spawn; backend `run_oauth` exits non-zero when stdin is not a TTY and creds are missing. Commented-out `ytmusic:` block → no `ytmusic` key → treated as missing. | `electron/main.js`, `src/spotify_to_tidal/cli/commands/ytmusic_setup.py` |
| G3 | `run_oauth` writes the `ytmusic:` block back via existing `AppConfig.set_ytmusic` + `save_config` (full safe_dump rewrite; comment loss accepted per spec); `envSnapshot` computes `ytmusicOk` from the resolved headers path + creds. | `ytmusic_setup.py`, `electron/main.js` |
| Tests | 4 files: 1 extended, 1 new, 2 extended; map 1:1 to spec AC. JS covered by manual QA only (no JS runner). | `tests/` |

---

## G1 — Analyze-first preview sends `mode:"analyze"` (UI-1, CLI-1)

### Current code (verified)

`desktop-ui/app.js:1307-1314` (capture/reset block in `startSyncReal`):

```js
      // Modos one-shot: capturarlos ANTES de resetear el estado (los botones
      // los setean y esta función los consume para armar options).
      const reimportName = state.reimportName;
      const analyzeMode = state.ytMode === "analyze";
      const shareFavorites = state.shareFavorites;
      state.reimportName = null;
      if (analyzeMode) state.ytMode = "sync";
      state.shareFavorites = false;
```

`desktop-ui/app.js:1352-1356` (yt options — reads `state.ytMode` AFTER the reset at 1313):

```js
        options = {
          mode: state.ytMode,
          playlists: [...state.selected],
          ...(targetName ? { targetName } : {}),
        };
```

### New code

Edit 1 — capture the mode **string** alongside the boolean (app.js, after line 1310):

```js
      const reimportName = state.reimportName;
      const analyzeMode = state.ytMode === "analyze";
      const ytMode = state.ytMode; // G1: capturar el modo YT (string) antes del reset
      const shareFavorites = state.shareFavorites;
      state.reimportName = null;
      if (analyzeMode) state.ytMode = "sync";
      state.shareFavorites = false;
```

Edit 2 — build `options.mode` from the captured const (app.js:1353):

```js
        options = {
          mode: ytMode,
          playlists: [...state.selected],
          ...(targetName ? { targetName } : {}),
        };
```

- `analyzeMode` (boolean) keeps driving `state.lastJobKind`, the UI title ("Analizando"),
  and `const analyzing` — unchanged.
- Clicking "Analizar primero" → `ytMode === "analyze"` → main.js:598 picks
  `--ytmusic-analyze` (mapping verified correct; `LM` stays on the analyze flag when
  `mode !== "analyze"` is false — main.js:603 `id === "LM" && options.mode !== "analyze"`
  correctly skips `--ytmusic-liked` for analyze). **No main.js change for G1.**
- Backend contract is already non-mutating (`ytmusic_sync.py:79-84` analyze branch calls
  only `analyze_ytmusic_against_tidal`; mutation helpers are reachable only from
  `sync_ytmusic_to_tidal_wrapper`). Pinned by test (see §Tests, T1).

---

## G2 — YT OAuth fails fast on missing credentials (UI-2, UI-3, CLI-2, CLI-3)

### G2a. main.js pre-validation before spawn (UI-2/UI-3)

Placement: inside `ipcMain.handle("auth:start", ...)` (main.js:440), **after** the
`if (!snippets[service])` unknown-service guard (main.js:460) and **before**
`let lastLine = null; const result = await runPython(...)` (main.js:463). No process is
spawned when validation fails.

New snippet (insert at main.js:461, reusing `parseConfigYml` + `PROJECT_ROOT` — same
pattern as the spotify env check at main.js:390-396):

```js
      if (service === "ytmusic") {
        // G2: validar credenciales ANTES de spawnear. Sin ellas el CLI haría
        // input()/getpass() sobre un pipe abierto y colgaría 5 minutos.
        let yt = {};
        try {
          const cfgPath = path.join(PROJECT_ROOT, "config.yml");
          if (fs.existsSync(cfgPath)) {
            yt = parseConfigYml(fs.readFileSync(cfgPath, "utf8")).ytmusic || {};
          }
        } catch { yt = {}; }
        const cid = yt.client_id;
        const csec = yt.client_secret;
        if (!cid || !csec || cid === "your_client_id" || csec === "your_client_secret") {
          return {
            ok: false,
            error:
              "Falta client_id/client_secret en config.yml (sección ytmusic). " +
              "Añade ambos valores al bloque ytmusic y reintenta.",
          };
        }
      }
```

- Commented-out `ytmusic:` block (example_config.yml:29-33) → `parseConfigYml` skips
  comment lines → no `ytmusic` key → `yt = {}` → treated as missing. ✓ UI-2 scenario 1.
- Error shape: `auth:start` already returns `{ ok, error }`; the renderer (`realAuth`,
  app.js:578) awaits `window.relay.authStart(...)`, then `refreshEnv()` +
  `applyEnvToConnect()` and on `res.ok === false` shows
  `No se pudo conectar: ${res.error}` in `dockHint` (app.js:606-608). No rejection is
  thrown by the main process for this path — the existing `try/catch` in realAuth covers
  IPC failures as a fallback. **No app.js change needed for UI-3**: the busy/"Conectando..."
  state is immediately replaced because `applyEnvToConnect()` marks ytmusic disconnected
  and the error text is set synchronously; no `auth:line` events, no timeout. ✓ UI-3.

### G2b. Backend fail-fast on non-TTY (CLI-2/CLI-3)

`src/spotify_to_tidal/cli/commands/ytmusic_setup.py` — insert the isatty check inside the
missing-creds branch of `run_oauth` (after the `client_id`/`client_secret` reads at
lines 24-25, **before** the `print(...)` at line 26, i.e. before any `input()`/`getpass()`):

```python
    client_id = ctx.ytmusic_client_id
    client_secret = ctx.ytmusic_client_secret
    if not client_id or not client_secret:
        if not sys.stdin.isatty():
            sys.exit(
                "YouTube Music OAuth needs client_id/client_secret in config.yml "
                "(ytmusic section). No interactive prompt available."
            )
        print(
            "To setup OAuth, you must provide your Google Cloud Client ID "
            "and Client Secret."
        )
        client_id = input("Enter Client ID: ").strip()
        client_secret = getpass.getpass("Enter Client Secret: ").strip()
```

- Exit path: `sys.exit(<str>)` prints the message to stderr and exits with **code 1**
  (non-zero). For a hypothetical non-UI caller, main.js `runPython` resolves
  `{ ok: code === 0, code }` → `auth:start` returns `{ ok:false, error: "El proceso
  terminó con código 1", detail: lastLine }` where `lastLine` is the actionable message
  (runPython pumps stderr; `sys.exit` message lands there). With G2a in place the UI never
  spawns this path, so this is defense-in-depth for CLI scripts/CI.
- TTY path preserved (CLI-3): when `sys.stdin.isatty()` is true and creds are missing,
  the original `print` + `input()` + `getpass()` sequence runs unchanged; the
  "Client ID and Client Secret cannot be empty." exit remains.
- Edge (non-tty wrapper around a real terminal, e.g. `echo | spotify_to_tidal
  --ytmusic-oauth`): treated as non-interactive per spec — fail fast with the message;
  the fix is to put creds in config.yml. No prompt-anyway fallback (kept simple, per spec).

---

## G3 — Post-OAuth sync resolves what the UI claims (CLI-4, CFG-1, CFG-2, UI-4, UI-5)

### G3a. run_oauth config write-back (CLI-4, CFG-1)

`ytmusic_setup.py` — add import and write-back. After `chmod_private("oauth.json")`
(current line 52), before the existing completion `print`s:

```python
            chmod_private("oauth.json")
            # G3: persistir el bloque ytmusic para que el próximo sync resuelva
            # oauth.json + credenciales sin editar config.yml a mano.
            ctx.config.set_ytmusic(
                headers_file="oauth.json",
                client_id=client_id,
                client_secret=client_secret,
            )
            save_config(ctx.config, ctx.args.config)
```

plus at module top: `from ...config import save_config` (package re-export, same import
used by `tests/unit/config/test_loader.py`; `config/__init__.py` exports
`save_config`/`AppConfig`).

- What gets written back is what was actually used: `ctx` is the `CliContext` built by
  `_build_context` (cli/app.py:168-182), whose `ytmusic_client_id/secret` come from
  `config.ytmusic_client_id()/ytmusic_client_secret()` and `args.config` defaults to
  `DEFAULT_CONFIG_PATH = "config.yml"` (app.py:32-33). After G2b, when `run_oauth`
  reaches the write-back, `client_id`/`client_secret` are non-None (either from ctx or
  from TTY prompts), so `set_ytmusic`'s `if v is not None` filter never drops them
  (loader.py:76-82).
- `set_ytmusic` merges into the existing `ytmusic` dict (or creates it) without touching
  other top-level keys (`spotify`, `max_concurrency`, …) — loader.py:76-82; `save_config`
  dumps the whole `AppConfig.data` (loader.py:98-103). CFG-1 round-trip is pinned by test
  T3.
- **Comment-loss mitigation decision: full rewrite via `save_config` (accepted).**
  Justification: (1) spec constraint explicitly accepts comment loss — "config.yml is a
  generated template"; (2) it reuses the existing loader API with zero new code paths;
  (3) an append-only `ytmusic:` block would need a raw-text writer that duplicates loader
  semantics and must handle "block present but commented" (would emit duplicate keys) —
  strictly more complex; (4) the observable contract (three `ytmusic:` keys persisted) is
  identical either way. Documented accepted loss: user comments in `config.yml` are
  dropped after a UI/CLI OAuth run; all data keys are preserved (round-trip test T3).
- Completion messages (CFG-3): the existing `print` block
  ("OAuth setup complete! … You should now update config.yml …") is **kept verbatim** —
  CFG-3 forbids changing prompts/messages for interactive users; the redundancy after
  write-back is accepted for spec compliance and keeps the diff minimal.
- `setup_oauth` failure path unchanged: `sys.exit(f"OAuth setup failed: {e}")` (code 1).

### G3b. env:check resolves the actual headers path (UI-4, UI-5, CFG-2)

`electron/main.js` — replace the current yt block (lines 386-400). Current:

```js
      let spotifyOk = false;
      if (fs.existsSync(configPath)) {
        try {
          const cfg = parseConfigYml(fs.readFileSync(configPath, "utf8"));
          const s = cfg.spotify || {};
          spotifyOk = Boolean(
            s.client_id && s.client_secret &&
            s.client_id !== "your_client_id" && s.client_secret !== "your_client_secret"
          );
        } catch { spotifyOk = false; }
      }
      const ytOk =
        fs.existsSync(path.join(PROJECT_ROOT, ".ytmusic_headers.json")) ||
        fs.existsSync(path.join(PROJECT_ROOT, "oauth.json"));
```

New (hoist `cfg` so the yt check mirrors backend resolution
`config.ytmusic_headers_file(default=".ytmusic_headers.json")`, loader.py:41-42):

```js
      let cfg = {};
      let spotifyOk = false;
      if (fs.existsSync(configPath)) {
        try {
          cfg = parseConfigYml(fs.readFileSync(configPath, "utf8"));
          const s = cfg.spotify || {};
          spotifyOk = Boolean(
            s.client_id && s.client_secret &&
            s.client_id !== "your_client_id" && s.client_secret !== "your_client_secret"
          );
        } catch { spotifyOk = false; }
      }
      // G3/UI-4: "Conectado" debe reflejar el archivo que el sync realmente va
      // a resolver (ytmusic.headers_file, default .ytmusic_headers.json) y, para
      // oauth.json, que client_id/client_secret existan en config.yml.
      const yt = cfg.ytmusic || {};
      const ytHeaders = yt.headers_file || ".ytmusic_headers.json";
      const ytCreds = Boolean(
        yt.client_id && yt.client_secret &&
        yt.client_id !== "your_client_id" && yt.client_secret !== "your_client_secret"
      );
      const ytOk =
        fs.existsSync(path.join(PROJECT_ROOT, ytHeaders)) &&
        (!ytHeaders.includes("oauth.json") || ytCreds);
```

- Resolution matches the backend exactly: `headers_file` or default `.ytmusic_headers.json`,
  relative to `PROJECT_ROOT` (spawn cwd). `path.join` also handles an absolute
  `headers_file`.
- **CFG-2 regression guard**: a manual header-file user with `headers_file` set to a real
  file (e.g. `my_headers.json`) and **no** `oauth.json` → `ytOk = exists(my_headers.json)
  && (true)` → stays "Conectado" without creds. A stale `oauth.json` alone no longer
  counts (default resolution points at `.ytmusic_headers.json`). ✓ UI-5 scenario 1,
  CFG-2.
- Key flow to renderer: `envSnapshot` returns `ytmusicOk: ytOk` (main.js:416), preload
  exposes `envCheck` → `env:check` (preload.js:9), app.js `applyEnvToConnect` reads
  `envState.ytmusicOk` (app.js:548, 596) → `markConnected("ytmusic", ...)` /
  `markDisconnected("ytmusic")`. **No app.js change needed for UI-5**; the indicator is
  already driven solely by `ytmusicOk`.
- No implicit `oauth.json` fallback in `_build_context` (explore option b rejected):
  resolution stays config-driven — zero backend resolution changes.

---

## Tests (1:1 mapping to spec Acceptance Criteria)

`test_command` = `pytest` (backend only; JS covered by §Manual QA).

### T1 — `tests/unit/cli/test_ytmusic_sync.py` (extend; AC-4/CLI-1)

Extend `test_analyze_job_emits_single_summary` (test file lines 108-124): add

```python
        sync_mock = mocker.patch(
            "spotify_to_tidal.cli.commands.ytmusic_sync.sync_ytmusic_to_tidal_wrapper"
        )
```

before `run_analyze_or_sync(...)`, then after the existing assertions:

```python
        sync_mock.assert_not_called()   # G1/CLI-1: analyze nunca toca Tidal
```

Existing mocks stay (analyze `return_value` tuple, `_patch_env`). Assertions after change:
`analyze_mock.call_args.args[2] == "PL456"`, `len(summaries) == 1`, `matched == 210`,
`sync_mock.assert_not_called()`.

### T2 — NEW `tests/unit/cli/test_ytmusic_setup.py` (AC-1: CLI-2/CLI-3/CLI-4)

Helper: `_make_ctx(config_path, client_id=None, client_secret=None)` →
`SimpleNamespace(args=SimpleNamespace(config=config_path), config=AppConfig(),
ytmusic_headers=".ytmusic_headers.json", ytmusic_client_id=client_id,
ytmusic_client_secret=client_secret)`.

1. `test_run_oauth_non_tty_missing_creds_fails_fast` — `monkeypatch.setattr(sys.stdin,
   "isatty", lambda: False)`; ctx without creds; `mocker.patch("builtins.input")`,
   `mocker.patch("getpass.getpass")`; `with pytest.raises(SystemExit) as e: run_oauth(ctx)`;
   assert `e.value.code != 0`; message (stderr via `capsys`) contains `client_id`,
   `client_secret`, `config.yml`; `input_mock.assert_not_called()`,
   `getpass_mock.assert_not_called()`; `ytmusicapi.setup_oauth` never called.
2. `test_run_oauth_tty_missing_creds_prompts` — `isatty` → `True`; ctx without creds;
   `input` returns `"cid"`, `getpass.getpass` returns `"csec"`; `mocker.patch(
   "ytmusicapi.setup_oauth")`; run; assert `input` and `getpass` were called; `setup_oauth`
   called with `client_id="cid", client_secret="csec", filepath="oauth.json",
   open_browser=True`.
3. `test_run_oauth_success_writes_oauth_and_config` — tmp `config.yml` pre-seeded via
   `save_config(AppConfig({"spotify": {"client_id": "sp"}, "max_concurrency": 7}), path)`;
   ctx with `client_id="cid", client_secret="csec"`; `setup_oauth` mocked; run_oauth;
   assert `setup_oauth.assert_called_once_with(client_id="cid", client_secret="csec",
   filepath="oauth.json", open_browser=True)`; then `load_config(path)` →
   `ytmusic_headers_file() == "oauth.json"`, `ytmusic_client_id() == "cid"`,
   `ytmusic_client_secret() == "csec"`, and `spotify == {"client_id": "sp"}` /
   `max_concurrency == 7` (unrelated keys preserved). `chmod_private` runs (real fs;
   assert `oauth.json` exists in cwd tmp via `monkeypatch.chdir(tmp_path)`).
4. `test_run_oauth_setup_failure_exits` — creds present; `setup_oauth` raises
   `Exception("boom")`; `pytest.raises(SystemExit)`, message contains "OAuth setup failed".

### T3 — `tests/unit/config/test_loader.py` (extend; AC-2: CFG-1)

1. `test_ytmusic_accessors_default_when_block_absent` — `AppConfig()` →
   `ytmusic_headers_file() == ".ytmusic_headers.json"`, `ytmusic_client_id() is None`,
   `ytmusic_client_secret() is None`; also `AppConfig({"spotify": {}})`.
2. `test_set_ytmusic_merge_and_save_roundtrip` — cfg with pre-existing keys
   (`spotify`, `max_concurrency`); `set_ytmusic(headers_file="oauth.json",
   client_id="cid", client_secret="csec")`; `save_config(cfg, tmp)`; `load_config(tmp)` →
   three accessors return written values, unrelated keys preserved. (Extends existing
   `test_appconfig_set_ytmusic_merges` to the full save/load roundtrip.)

### T4 — `tests/unit/providers/test_ytmusic.py` (extend; AC-3: CFG-1/CFG-2)

1. `test_open_ytmusic_session_oauth_missing_creds_raises` — patch
   `spotify_to_tidal.providers.ytmusic.auth.Path.exists` → `True`; call
   `open_ytmusic_session("oauth.json")` without creds; **assert `RuntimeError`** whose
   message contains `client_id`, `client_secret`, `config.yml`.
   **Spec-vs-code note:** the AC text says `ValueError`, but auth.py raises `ValueError`
   *inside* the `try` and re-wraps it as `RuntimeError("Error opening YouTube Music
   session: ...")` (auth.py:196-198). auth.py is a non-goal ("No OAuth runtime changes"),
   so the test asserts the observable `RuntimeError` and checks the actionable message —
   same spirit as the AC. Flagged in Risks.
2. `test_open_ytmusic_session_oauth_with_creds_builds_credentials` — patch `Path.exists`
   → `True`, patch `spotify_to_tidal.providers.ytmusic.auth.YTMusic`, patch
   `ytmusicapi.OAuthCredentials` (imported inside the function); call with
   `client_id="cid", client_secret="csec"`; assert
   `OAuthCredentials.assert_called_once_with("cid", "csec")` and
   `YTMusic.assert_called_once_with("oauth.json", user=None,
   oauth_credentials=OAuthCredentials.return_value)`.
3. `test_open_ytmusic_session_oauth_skips_header_cleanup` — patch `Path.exists` → `True`,
   patch `clean_ytmusic_headers_file`, patch `YTMusic`; call with `"oauth.json"` + creds;
   `clean_ytmusic_headers_file.assert_not_called()`.

### T5 — Full suite

`pytest` passes with all existing tests staying green (existing ytmusic_sync sync-path
tests, provider non-OAuth tests, loader tests are unchanged).

---

## Manual QA checklist (JS side — no JS runner; copy of spec AC, executable)

Environment: app started from repo root with `.venv` Python; a scratch `config.yml` for
the broken-cred cases; playlists selected on the yt route.

1. **G1 analyze preview** — select YT playlists → click "Analizar primero" → log shows
   `--ytmusic-analyze` per playlist; title shows "Analizando"; CSV/TXT exports appear;
   **no** Tidal playlist created/modified (check Tidal account); then click the normal
   sync button → log shows `--ytmusic-sync` per playlist.
2. **G2 missing creds (UI)** — with the `ytmusic:` block commented out in `config.yml`
   (fresh-template state), click YT OAuth connect → immediate error in the dock hint
   naming `client_id`/`client_secret`/`config.yml`; button returns to "Conectar" state;
   **no** child process spawned (no browser opens); **no** 5-minute wait.
3. **G3 post-OAuth** — put real `client_id`/`client_secret` in the `ytmusic:` block,
   click YT OAuth connect → browser flow completes → `oauth.json` exists at project root
   AND `config.yml` now has a `ytmusic:` block with `headers_file: oauth.json` +
   `client_id` + `client_secret` (written by the app); env state shows "Conectado";
   run a sync → resolves `oauth.json`, succeeds with zero manual edits. Delete
   `oauth.json` → refresh env → "Conectado" disappears.
4. **UI-4 stale-oauth case** — with `oauth.json` present but no `ytmusic:` block:
   indicator stays disconnected (resolution points at `.ytmusic_headers.json`).
5. **CFG-2 manual-header regression** — with `ytmusic.headers_file: my_headers.json`
   (a real file) and no `oauth.json`: indicator shows "Conectado"; a sync uses the
   non-OAuth path as before. Also verify `spotify_to_tidal --ytmusic-setup` browser-header
   flow unchanged and CLI TTY `--ytmusic-oauth` still prompts interactively (real
   terminal); CLI `--ytmusic-analyze` from a terminal still exports only.

## Rollback (per proposal; each fix independently revertible)

- **G1**: revert the two `app.js` hunks (drop `const ytMode`, restore `mode:
  state.ytMode`). No other file affected.
- **G2**: revert the `auth:start` pre-validation block in `main.js` (G2a) and the
  `isatty` guard in `ytmusic_setup.py` (G2b) — two independent hunks, each removable
  alone.
- **G3**: revert the write-back (import + `set_ytmusic`/`save_config` block in
  `ytmusic_setup.py`) and the `envSnapshot` yt block in `main.js` (restore the two-file
  existence check).
- No schema, data migration, or config-format changes; `example_config.yml` untouched.

## Risks

- **AC text vs auth.py wrapping** (T4.1): spec AC names `ValueError`; code raises
  `RuntimeError` wrapping it. Resolved in design toward the code (auth.py is a non-goal);
  flag if reviewers prefer changing the AC wording.
- **Comment loss on `save_config`** (G3a): accepted per spec; documented; round-trip test
  pins data-key preservation.
- **JS has no runner**: G1/G2a/G3b verified by manual QA + backend contract tests
  (T1/T2/T4); residual risk of JS syntax slips mitigated by the small, quoted diffs.
- **`parseConfigYml` limits** (flat keys + one indent level): adequate for the
  `ytmusic:` block; commented block already yields no key (verified parser skips `#`).

## Out of scope (unchanged)

`refresh_ytmusic_browser_auth` dead code; matching/search/scoring; st/tt routes;
browser-headers setup path; `_build_context` resolution (no oauth fallback — CFG-2);
`example_config.yml` template (commented block is the intended fresh-install UX for
UI-2).
