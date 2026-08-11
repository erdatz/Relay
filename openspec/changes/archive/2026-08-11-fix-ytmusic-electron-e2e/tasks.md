# Tasks

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~220–280 (tests ~170, ytmusic_setup.py ~15, main.js ~40, app.js ~5) |
| 400-line budget risk | Low |
| Chained PRs recommended | No |
| Suggested split | single PR |
| Delivery strategy | single-pr |
| Chain strategy | size-exception |

Decision needed before apply: No
Chained PRs recommended: No
Chain strategy: size-exception
400-line budget risk: Low

> Strict TDD ordering rule: backend tests RED first (T1–T4), then implementation
> GREEN (T5–T7), then full-suite GREEN (T8), then manual QA (T9). JS hunks (T6–T7)
> have no test runner — verified via T8 (backend contract pins) + T9 (manual QA).

## RED — backend tests first (must be observed failing before the fix)

- [x] T1: Extend `tests/unit/cli/test_ytmusic_sync.py::test_analyze_job_emits_single_summary`: patch `spotify_to_tidal.cli.commands.ytmusic_sync.sync_ytmusic_to_tidal_wrapper` before `run_analyze_or_sync(...)`, keep existing mocks/assertions, add `sync_mock.assert_not_called()`; run `pytest tests/unit/cli/test_ytmusic_sync.py` and confirm the RED state per design — if the assertion passes immediately because the backend is already non-mutating, record that observation and proceed (the contract is pinned). <!-- sdd-owner: implementation -->
- [x] T2: Create `tests/unit/cli/test_ytmusic_setup.py` with `_make_ctx(config_path, client_id, client_secret)` helper (SimpleNamespace over `AppConfig`) and 4 tests: (1) `test_run_oauth_non_tty_missing_creds_fails_fast` — isatty→False, no creds, `pytest.raises(SystemExit)` non-zero code, stderr names client_id/client_secret/config.yml, `input`/`getpass`/`ytmusicapi.setup_oauth` never called; (2) `test_run_oauth_tty_missing_creds_prompts` — isatty→True, mocked input/getpass, setup_oauth called with client_id="cid", client_secret="csec", filepath="oauth.json", open_browser=True; (3) `test_run_oauth_success_writes_oauth_and_config` — creds present, tmp config pre-seeded with `spotify`/`max_concurrency`, setup_oauth mocked, `monkeypatch.chdir(tmp_path)`, assert setup_oauth call, `oauth.json` exists, reloaded config has `ytmusic_headers_file()=="oauth.json"`, `ytmusic_client_id()=="cid"`, `ytmusic_client_secret()=="csec"`, unrelated keys preserved; (4) `test_run_oauth_setup_failure_exits` — setup_oauth raises, SystemExit with "OAuth setup failed", config file unchanged (no write-back). <!-- sdd-owner: implementation -->
- [x] T3: Extend `tests/unit/config/test_loader.py`: (1) `test_ytmusic_accessors_default_when_block_absent` — `AppConfig()` (and `AppConfig({"spotify": {}})`) → `ytmusic_headers_file() == ".ytmusic_headers.json"`, `ytmusic_client_id()`/`ytmusic_client_secret()` are None; (2) `test_set_ytmusic_merge_and_save_roundtrip` — config with pre-existing spotify/max_concurrency keys, `set_ytmusic(headers_file="oauth.json", client_id="cid", client_secret="csec")`, `save_config` to tmp, `load_config` → three accessors return written values, unrelated keys preserved. <!-- sdd-owner: implementation -->
- [x] T4: Extend `tests/unit/providers/test_ytmusic.py` (OAuth path): (1) `test_open_ytmusic_session_oauth_missing_creds_raises` — `Path.exists`→True, no creds, assert `RuntimeError` (see deviation note) whose message contains client_id/client_secret/config.yml; (2) `test_open_ytmusic_session_oauth_with_creds_builds_credentials` — `Path.exists`→True, YTMusic/OAuthCredentials mocked, `OAuthCredentials.assert_called_once_with("cid","csec")` and `YTMusic` called with `"oauth.json", user=None, oauth_credentials=OAuthCredentials.return_value`; (3) `test_open_ytmusic_session_oauth_skips_header_cleanup` — `clean_ytmusic_headers_file.assert_not_called()` for the oauth path. <!-- sdd-owner: implementation -->

## GREEN — implementation

- [x] T5: Implement `src/spotify_to_tidal/cli/commands/ytmusic_setup.py`: insert non-tty fail-fast inside the missing-creds branch of `run_oauth` (after client_id/client_secret reads, before any print/input/getpass): `if not sys.stdin.isatty(): sys.exit("YouTube Music OAuth needs client_id/client_secret in config.yml (ytmusic section). No interactive prompt available.")`; add config write-back after `chmod_private("oauth.json")`: `ctx.config.set_ytmusic(headers_file="oauth.json", client_id=client_id, client_secret=client_secret)` + `save_config(ctx.config, ctx.args.config)` with module-top `from ...config import save_config`; keep TTY prompt path and completion prints verbatim; setup-failure exit unchanged. <!-- sdd-owner: implementation -->
- [x] T6: Implement `electron/main.js`: (G2) inside `ipcMain.handle("auth:start", ...)` for `service === "ytmusic"`, after the unknown-service guard and before `runPython`, parse `config.yml` via `parseConfigYml` (commented block → missing) and return `{ok:false, error:"Falta client_id/client_secret en config.yml (sección ytmusic). Añade ambos valores al bloque ytmusic y reintenta."}` when client_id/client_secret are missing/empty/placeholder — no process spawned; (G3) replace the `envSnapshot` yt block: hoist shared `cfg`, resolve `ytmusic.headers_file || ".ytmusic_headers.json"` relative to PROJECT_ROOT, `ytmusicOk = fs.existsSync(path.join(PROJECT_ROOT, ytHeaders)) && (!ytHeaders.includes("oauth.json") || ytCreds)` where ytCreds requires non-placeholder client_id/client_secret; return `ytmusicOk` in envSnapshot unchanged. <!-- sdd-owner: implementation -->
- [x] T7: Implement `desktop-ui/app.js` G1 fix in `startSyncReal`: capture `const ytMode = state.ytMode;` in the one-shot capture block (before the reset at state.ytMode = "sync"); build the yt `options` with `mode: ytMode` (was `state.ytMode`); `analyzeMode` boolean keeps driving `lastJobKind`/title — no other changes. <!-- sdd-owner: implementation -->

## GREEN — full-suite verification

- [x] T8: Run the full backend suite `pytest` from repo root — all tests pass (new T1–T4 tests plus all existing tests stay green); record evidence (command, pass count, run duration) in the apply summary. <!-- sdd-owner: implementation -->

## Manual QA — JS side (no JS runner)

- [x] T9: Execute the design's "Manual QA checklist" against the running app: (1) G1 — "Analizar primero" logs `--ytmusic-analyze` per playlist, title "Analizando", exports only, no Tidal playlist created/modified; (2) G2 — `ytmusic:` block commented out → immediate dock-hint error naming client_id/client_secret/config.yml, button back to "Conectar", no child spawn, no 5-min wait; (3) G3 — real creds → UI OAuth writes `oauth.json` + `ytmusic:` block (3 keys), env shows "Conectado", sync succeeds with zero manual edits; delete `oauth.json` → "Conectado" disappears; (4) stale `oauth.json` without config → indicator stays disconnected; (5) regression — `ytmusic.headers_file: my_headers.json` (real file) stays "Conectado" without creds, `--ytmusic-setup` browser-header flow unchanged, CLI TTY `--ytmusic-oauth` still prompts, CLI `--ytmusic-analyze` still exports only. Record results per item. <!-- sdd-owner: implementation -->

## Notes

- **Deliberate AC deviation (T4.1)**: spec AC says `ValueError`, but `providers/ytmusic/auth.py:196-198` raises `ValueError` inside its try and re-wraps it as `RuntimeError("Error opening YouTube Music session: ...")`. auth.py is a non-goal ("no OAuth runtime changes"), so T4 asserts the observable `RuntimeError` with the actionable message. Verify must NOT treat this as a spec violation — design-resolved deviation, flagged deliberately.
- **Ordering rule**: T1–T4 (RED) strictly precede T5–T7 (GREEN). T6–T7 are JS hunks with no runner; they rely on T8 (backend contract pins via T1/T2/T4) + T9 (manual QA). T1 is a contract pin — per design the backend is already non-mutating, so record whether it passes immediately.
- **Rollback**: G1/G2/G3 hunks independently revertible (app.js 2-line capture/mode; main.js auth:start guard + envSnapshot block; ytmusic_setup.py isatty guard + write-back). No schema/data migrations.
- **Accepted loss**: `save_config` full rewrite drops user comments in config.yml (spec-accepted; round-trip test T3 pins data-key preservation).

## Post-apply review (parent-owned)

- [x] Start or reuse bounded review of the applied change. <!-- sdd-owner: parent --> — CLOSED 2026-08-11: RDD lineage review-f4595cdb4eedf9d9 FINALIZE approved (validate post-apply + pre-commit ALLOW); candidate committed by user as e58b7db (17 files). [Archive-time stale-checkbox reconciliation — parent-instructed, backed by apply-progress + verify-report.]
