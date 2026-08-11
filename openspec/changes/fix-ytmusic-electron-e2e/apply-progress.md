# Apply Progress — fix-ytmusic-electron-e2e

Change: `fix-ytmusic-electron-e2e` · Phase: apply (implementation) · Executor: SDD apply
Status consumed: authoritative OpenSpec SDD status — `applyState` pre-apply was `blocked`-free
(tasks done, design done, specs done), actionContext `mode=auto`, allowed edit roots
`[src/, electron/, desktop-ui/, tests/, openspec/]`, strict TDD active (runner: pytest),
delivery strategy single-pr (forecast 220–280 lines; actual 273).

## TDD Cycle Evidence

| Task | Phase | Result | Evidence |
|---|---|---|---|
| T1 analyze contract pin | RED→GREEN (already GREEN) | PASS | `sync_ytmusic_to_tidal_wrapper` patched; `sync_mock.assert_not_called()` passed immediately — backend analyze branch (`_run_ytmusic_sync`, `ytmusic_sync.py`) already calls only `analyze_ytmusic_against_tidal`. `pytest tests/unit/cli/test_ytmusic_sync.py` → `8 passed in 0.89s` |
| T2a non-tty fail-fast | RED | FAIL (expected) | `1 failed` — current code printed prompt and proceeded (no SystemExit); captured stdout shows the prompt text |
| T2b tty prompt | already GREEN | PASS | `1 passed in 0.73s` — prompt path already functional |
| T2c success write-back | RED | FAIL (expected) | `1 failed` — no `ytmusic:` block written back; reloaded config lacked the three keys |
| T2d setup failure | already GREEN | PASS | `1 passed in 0.76s` — existing `sys.exit("OAuth setup failed: …")` |
| T3 loader defaults+roundtrip | already GREEN | PASS | `7 passed in 0.14s` — `set_ytmusic`, default accessors, `save_config`/`load_config` already exist in `loader.py` (verified before writing tests); no loader change needed |
| T4 OAuth path (3 tests) | already GREEN | PASS | `10 passed in 0.75s` — `auth.py` already wraps the missing-creds `ValueError` as `RuntimeError`; tests assert `RuntimeError` per the flagged AC deviation |
| T5 ytmusic_setup.py impl | GREEN | PASS | `pytest tests/unit/cli/test_ytmusic_setup.py -v` → `4 passed in 0.80s` (all four T2 tests green after implementation) |
| T6 main.js G2a/G3b | n/a (no JS runner) | static verify | `node --check electron/main.js` → syntax OK; hunks match design snippets byte-for-byte (see §T9) |
| T7 app.js G1 | n/a (no JS runner) | static verify | `node --check desktop-ui/app.js` → syntax OK; capture-before-reset + `mode: ytMode` verified; grep confirms no post-reset `state.ytMode` consumers remain |
| T8 full suite | GREEN | PASS | `pytest` (repo root) → `297 passed in 27.16s` across 37 test files (list below) |
| T9 manual QA | static-only | see §T9 | JS hunks quoted; items 1–5 require a human Electron run |

## Completed tasks (persisted checkboxes flipped in `openspec/changes/fix-ytmusic-electron-e2e/tasks.md`)

All nine implementation-owned rows `T1`–`T9` are now `- [x]` (verified by re-reading the
artifact: `grep '^- \[[ x]\] T' tasks.md` shows `- [x]` on lines 25–28, 32–34, 38, 42).
The parent-owned row (`Start or reuse bounded review … <!-- sdd-owner: parent -->`) was
preserved byte-for-byte and is the only remaining unchecked row.

## Files changed

| File | Change | Lines |
|---|---|---|
| `tests/unit/cli/test_ytmusic_sync.py` | T1: pin analyze→sync-wrapper contract | +6/−1 |
| `tests/unit/cli/test_ytmusic_setup.py` | T2: NEW — 4 `run_oauth` tests | new, 132 |
| `tests/unit/config/test_loader.py` | T3: defaults + set_ytmusic roundtrip | +27 |
| `tests/unit/providers/test_ytmusic.py` | T4: OAuth path (RuntimeError, creds, no cleanup) | +55 |
| `src/spotify_to_tidal/cli/commands/ytmusic_setup.py` | T5: non-tty fail-fast + config write-back | +16 |
| `electron/main.js` | T6: G2a auth:start pre-validation; G3b envSnapshot truthfulness | +35/−3 |
| `desktop-ui/app.js` | T7: G1 capture `ytMode` before reset; `options.mode = ytMode` | +2/−1 |
| **Total** | | **273** (forecast 220–280 ✓) |

## Test commands run

- `pytest tests/unit/cli/test_ytmusic_sync.py -q` → 8 passed (T1)
- `pytest tests/unit/cli/test_ytmusic_setup.py::<each>` → RED×2 (a, c), GREEN×2 (b, d); after T5 → 4 passed
- `pytest tests/unit/config/test_loader.py -v` → 7 passed (T3)
- `pytest tests/unit/providers/test_ytmusic.py -v` → 10 passed (T4)
- `pytest` (repo root, pytest.ini `testpaths=tests`, `--maxfail=1 --disable-warnings`) → **297 passed in 27.16s** (T8)
- `node --check electron/main.js` / `node --check desktop-ui/app.js` → syntax OK (T6/T7)
- Test files exercised by T8 (37): `tests/unit/cli/{test_app,test_formatters,test_spotify_list,test_spotify_sync,test_tidal_copy,test_tidal_list,test_ytmusic_setup,test_ytmusic_sync}.py`; `tests/unit/config/test_loader.py`; `tests/unit/domain/{test_exports,test_junk_filter,test_spotify_tidal_matching,test_text,test_text_cache,test_yt_context,test_ytmusic_tidal_matching}.py`; `tests/unit/infrastructure/{test_cache,test_cache_bulk_load,test_rate_limiter,test_retry,test_session_paths}.py`; `tests/unit/providers/{test_spotify_auth,test_tidal_auth,test_tidal_patches,test_tidal_playlists,test_tidal_search,test_ytmusic,test_ytmusic_search,test_ytmusic_search_parallel}.py`; `tests/unit/scripts/test_reimport_not_found.py`; `tests/unit/services/{test_analyze_parallel,test_populate_cache,test_spotify_sync_service,test_sync_playlist_diff,test_tidal_copy_service,test_tidal_export_service,test_ytmusic_sync_service}.py`

## Deviations from design (recorded honestly)

1. **T2 `_make_ctx` helper** — design helper always builds `config=AppConfig()`. The design's
   own test-3 assertion requires pre-existing keys (`spotify`, `max_concurrency`) to survive the
   write-back; an empty `AppConfig` could never preserve them. Helper now mirrors
   `cli/app.py:_build_context`: `ctx.config = load_config(config_path)` when the file exists,
   else empty `AppConfig`.
2. **T2 test (b) tty-prompt** — passes a real tmp `config.yml` path instead of `None`: the T5
   write-back unconditionally calls `save_config(ctx.config, ctx.args.config)`, and the real CLI
   always has `args.config` (defaults to `"config.yml"`). Passing `None` made the post-GREEN test
   fail on `TypeError` from `open(None, "w")`.
3. **T2 test (c) oauth.json existence** — `setup_oauth` is mocked, so it never creates the token
   file; the mock now has a side effect writing `oauth.json` (emulating real `setup_oauth`
   behavior) so the `oauth.json exists` assertion and `chmod_private` exercise the real fs.
4. **T2 test (a) message assertion** — asserted on `exc_info.value.code` (the string passed to
   `sys.exit`) rather than capsys stderr: under `pytest.raises` the `SystemExit` is caught and
   CPython never prints the message to stderr in-process (it is printed only when the exception
   propagates out of a real process — which the design relies on for the UI/CI path).
5. **T3/T4 already GREEN** — `set_ytmusic`, default accessors, and the `RuntimeError` wrapping
   already exist; no implementation was required. The tasks/design anticipated this ("record
   observed"). T4 asserts `RuntimeError` (not the AC's `ValueError`) per the deliberate deviation
   note in tasks.md — auth.py is a non-goal.
6. **T1 already GREEN** — contract pin passes immediately (backend analyze already non-mutating),
   as the design predicted.

## Manual QA checklist (T9) — static verification, human runs required

Verified statically (code quoted below); **items 1–5 require a human run of the Electron app**
(per instruction, Electron was NOT launched).

- **G1 analyze preview (human run required):** app.js now captures the mode string before the
  reset. Hunk:
  ```js
    const reimportName = state.reimportName;
    const analyzeMode = state.ytMode === "analyze";
    const ytMode = state.ytMode; // G1: capturar el modo YT (string) antes del reset
    const shareFavorites = state.shareFavorites;
    ...
    options = {
      mode: ytMode,
      playlists: [...state.selected],
      ...(targetName ? { targetName } : {}),
    };
  ```
  grep confirms no consumer of `state.ytMode` after the reset (line 1314) except the button
  setter (1617) — the only post-reset read (1353→1354) now uses the captured const. Backend
  non-mutation pinned by T1 (`sync_mock.assert_not_called()`). Main.js mapping
  (`mode === "analyze"` → `--ytmusic-analyze`, `LM` analyze skip) unchanged and already correct.
  → needs human: click-through "Analizar primero", verify `--ytmusic-analyze` in log, no Tidal
  playlist created.
- **G2 missing creds (UI) (human run required):** main.js returns before any spawn. Hunk:
  ```js
    if (service === "ytmusic") {
      // G2: validar credenciales ANTES de spawnear. ...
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
  Commented-out `ytmusic:` block → parser skips `#` lines → no key → `yt = {}` → error. Error
  shape matches the existing `{ok:false, error}` contract consumed by `realAuth` (app.js:578)
  → `dockHint` shows `No se pudo conectar: ${res.error}`; no process spawned, no 5-min wait.
  Backend defense-in-depth pinned by T2a (SystemExit before any `input()`/`getpass()`).
  → needs human: click YT OAuth with block commented out.
- **G3 post-OAuth (human run required):** write-back hunk in `ytmusic_setup.py`:
  ```python
              chmod_private("oauth.json")
              # G3/CLI-4: persistir el bloque ytmusic ...
              ctx.config.set_ytmusic(
                  headers_file="oauth.json",
                  client_id=client_id,
                  client_secret=client_secret,
              )
              save_config(ctx.config, ctx.args.config)
  ```
  Pinned by T2c (reload → three keys present, unrelated keys preserved) and T3 roundtrip.
  envSnapshot truthfulness hunk:
  ```js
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
  Resolution mirrors backend `ytmusic_headers_file(default=".ytmusic_headers.json")`;
  `ytmusicOk: ytOk` return unchanged; renderer reads `envState.ytmusicOk` (app.js:548, 596).
  → needs human: full browser OAuth + sync + delete-oauth.json recheck.
- **UI-4 stale oauth.json (human run required):** with no `headers_file`, resolution points at
  `.ytmusic_headers.json`; a stale `oauth.json` alone → `ytOk` false. Statically confirmed.
- **CFG-2 regression (human run required):** `headers_file: my_headers.json` (real file, no
  oauth) → `ytOk = exists(my_headers.json) && (true)` → "Conectado" without creds. `run_browser_setup`
  (`--ytmusic-setup`) byte-identical to before; CLI TTY `--ytmusic-oauth` prompting pinned by
  T2b; `--ytmusic-analyze` export-only pinned by T1.

## Workload / PR boundary

Single PR (single-pr-default). Changed lines 273 (forecast 220–280). Each fix independently
revertible (G1: 2 app.js lines; G2: main.js guard + isatty exit; G3: write-back +
envSnapshot block). No schema/data/config-format migrations; `example_config.yml` untouched.
No git commit / git add performed (working tree left dirty for orchestrator).

## Remaining tasks

- `- [ ] Start or reuse bounded review of the applied change. <!-- sdd-owner: parent -->`
  (parent-owned — deferred lifecycle action)

## Risks

- JS hunks (G1/G2a/G3b) have no automated runner; mitigated by `node --check`, byte-level
  design-snippet comparison, and backend contract pins (T1/T2/T4). Residual: syntax/behavior
  slips visible only in the running app → covered by T9 human items 1–5.
- `save_config` full rewrite drops user comments in `config.yml` (spec-accepted; round-trip
  test T3 pins data-key preservation).
- T4 asserts `RuntimeError` where the AC text says `ValueError` (design-resolved deviation;
  auth.py is a non-goal) — verify must not treat as spec violation.
