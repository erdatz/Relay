//! Fachada IPC del shell (port de los handlers de `electron/main.js`):
//! mismo contrato de datos y mismos mensajes de error que el preload
//! expuso vía `window.relay`.
//!
//! División por responsabilidad (fase 5):
//!
//! * `commands` (este módulo) — la fachada IPC: `AppState`, structs de
//!   resultado y los comandos `#[tauri::command]` que no son sync.
//! * `sync` — la gestión de procesos de sync: rutas de jobs (st/yt/tt),
//!   el bucle de corrida con el pump del engine y el guard de proceso único.
//! * `parsers` — los parsers del contrato NDJSON shell↔engine
//!   (progress/summary/playlists).
//!
//! Nota Tauri v2: los comandos async con referencias en los inputs deben
//! devolver `Result`. El wrapper externo siempre devuelve `Ok(payload)`
//! para conservar el contrato del preload (la promesa resuelve con el
//! objeto `{ok: ...}`, nunca rechaza por un error de negocio).

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter, Manager, State};
use tokio::sync::watch;

use crate::config::{self, EnvContext, EnvSnapshot};
use crate::oauth::{GoogleOAuth, OAuthError};
use crate::parsers::{list_failure, parse_playlist_ndjson, ListResult};
use crate::python::{ChildHandle, Runner};
use crate::store::SecureStore;
use crate::sync::{process_busy, youtube_process_env};
use crate::tidal;
use crate::ytmusic_login;

// La fachada re-exporta los comandos de sync (el register_handler de
// lib.rs los referencia como commands::sync_start / commands::sync_cancel).
pub use crate::sync::{sync_cancel, sync_start, SyncExitPayload, SyncOptions, SyncRequest};

pub struct AppState {
    pub ctx: EnvContext,
    pub runner: Runner,
    pub store: Arc<dyn SecureStore>,
    pub oauth: GoogleOAuth,
    pub active_child: Arc<tokio::sync::Mutex<Option<Arc<ChildHandle>>>>,
    pub list_chain: Arc<tokio::sync::Mutex<()>>,
    pub list_running: Arc<AtomicBool>,
    pub oauth_cancel: Arc<tokio::sync::Mutex<Option<watch::Sender<bool>>>>,
}

// ---------------------------------------------------------------------------
// Resultados (mismo contrato que main.js)
// ---------------------------------------------------------------------------

#[derive(Serialize)]
pub struct SimpleResult {
    pub ok: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub detail: Option<String>,
}

#[derive(Serialize)]
pub struct LogoutResult {
    pub ok: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
    pub removed: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub warning: Option<String>,
}

#[derive(Serialize)]
pub struct OAuthStartResult {
    pub ok: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub cancelled: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub label: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub mode: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub code: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub developer_detail: Option<String>,
}

#[derive(Serialize)]
pub struct OpenExternalResult {
    pub ok: bool,
}

#[derive(Serialize)]
pub struct ExportResult {
    pub ok: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub opened_folder: Option<bool>,
}

#[derive(Serialize)]
pub struct NotFoundResult {
    pub lines: Vec<String>,
}

// ---------------------------------------------------------------------------
// Entrada
// ---------------------------------------------------------------------------

#[derive(Deserialize)]
pub struct AuthOptions {
    #[serde(default)]
    pub account: Option<String>,
}

// ---------------------------------------------------------------------------
// spotify:configure — credenciales de Spotify escritas desde la UI
// (el usuario nunca edita config.yml a mano).
// ---------------------------------------------------------------------------

#[tauri::command]
pub async fn spotify_configure(
    state: State<'_, AppState>,
    creds: crate::spotify_config::SpotifyCredentials,
) -> Result<SimpleResult, String> {
    Ok(spotify_configure_inner(&state, creds).await)
}

async fn spotify_configure_inner(
    state: &AppState,
    creds: crate::spotify_config::SpotifyCredentials,
) -> SimpleResult {
    let path = &state.ctx.config_path;
    let text = match std::fs::read_to_string(path) {
        Ok(text) => text,
        Err(e) => {
            return SimpleResult {
                ok: false,
                error: Some(format!("No se pudo leer config.yml: {e}")),
                detail: None,
            }
        }
    };
    match crate::spotify_config::apply_spotify_credentials(&text, &creds) {
        Ok(updated) => {
            if let Err(e) = std::fs::write(path, updated) {
                return SimpleResult {
                    ok: false,
                    error: Some(format!("No se pudo guardar config.yml: {e}")),
                    detail: None,
                };
            }
            SimpleResult {
                ok: true,
                error: None,
                detail: None,
            }
        }
        Err(e) => SimpleResult {
            ok: false,
            error: Some(crate::spotify_config::credentials_error_message(&e)),
            detail: None,
        },
    }
}

// ---------------------------------------------------------------------------
// env:check
// ---------------------------------------------------------------------------

/// La lógica de `env:check` (la usan el comando y el modo smoke QA).
pub async fn env_snapshot_for_state(state: &AppState) -> EnvSnapshot {
    let oauth_config = config::google_oauth_config(&state.ctx.project_root, &state.ctx.resources_dir);
    let sessions = config::session_checks(&state.ctx);
    let not_found = config::latest_not_found(&state.ctx.project_root);
    let official_yt_ok = state.store.exists();

    let mut snapshot = config::env_snapshot(
        &state.ctx,
        oauth_config.as_ref(),
        &sessions,
        not_found,
        official_yt_ok,
        state.runner.python_ok(),
        state.runner.engine_display(),
    );

    if snapshot.ytmusic_mode.as_deref() == Some("official") {
        match crate::sync::get_official_youtube_token(state).await {
            Ok(_) => {}
            Err(message) => {
                snapshot.ytmusic_ok = false;
                snapshot.ytmusic_mode = None;
                snapshot.ytmusic_needs_reconnect = Some(true);
                snapshot.ytmusic_error = Some(message);
            }
        }
    }
    snapshot
}

#[tauri::command]
pub async fn env_check(app: AppHandle, state: State<'_, AppState>) -> Result<EnvSnapshot, String> {
    let _ = &app;
    Ok(env_snapshot_for_state(&state).await)
}

// ---------------------------------------------------------------------------
// auth:start / auth:logout
// ---------------------------------------------------------------------------

#[tauri::command]
pub async fn auth_start(
    app: AppHandle,
    state: State<'_, AppState>,
    service: String,
    options: Option<AuthOptions>,
) -> Result<SimpleResult, String> {
    Ok(auth_start_inner(app, &state, service, options).await)
}

async fn auth_start_inner(
    app: AppHandle,
    state: &AppState,
    service: String,
    options: Option<AuthOptions>,
) -> SimpleResult {
    if process_busy(state) {
        return busy_result();
    }
    let (module, args) = match service.as_str() {
        "spotify" => {
            let mut args = vec!["spotify".to_string()];
            if let Some(account) = options.as_ref().and_then(|o| o.account.as_deref()) {
                if let Some(cache) = crate::spotify::cache_file_for_account(Some(account)) {
                    // Cuenta source/target del flujo SS: cache propio.
                    args.push("--cache-file".to_string());
                    args.push(cache.to_string());
                }
            }
            ("spotify_to_tidal.scripts.auth_desktop", args)
        }
        "tidal" => (
            "spotify_to_tidal.scripts.auth_desktop",
            vec![
                "tidal".to_string(),
                "--session-file".to_string(),
                tidal::session_file_for_account(options.as_ref().and_then(|o| o.account.as_deref()))
                    .to_string(),
            ],
        ),
        _ => {
            return SimpleResult {
                ok: false,
                error: Some("Servicio desconocido".to_string()),
                detail: None,
            }
        }
    };

    let last_slot: Arc<std::sync::Mutex<Option<String>>> = Arc::new(std::sync::Mutex::new(None));
    let on_line = {
        let app = app.clone();
        let slot = last_slot.clone();
        Arc::new(move |line: String| {
            if line.contains("AUTH_OK") {
                return;
            }
            *slot.lock().unwrap() = Some(line.clone());
            let _ = app.emit("auth:line", &line);
        })
    };

    let args = state.runner.module_args(module, &args);
    let result = state
        .runner
        .run(
            &args,
            &HashMap::new(),
            5 * 60 * 1000,
            &state.active_child,
            on_line,
        )
        .await;

    let detail = last_slot.lock().unwrap().clone();
    if result.ok {
        SimpleResult {
            ok: true,
            error: None,
            detail: None,
        }
    } else {
        SimpleResult {
            ok: false,
            error: Some(
                result
                    .error
                    .unwrap_or_else(|| format!("El proceso terminó con código {}", result.code)),
            ),
            detail,
        }
    }
}

#[tauri::command]
pub async fn auth_logout(
    app: AppHandle,
    state: State<'_, AppState>,
    service: String,
    options: Option<AuthOptions>,
) -> Result<LogoutResult, String> {
    Ok(auth_logout_inner(app, &state, service, options).await)
}

async fn auth_logout_inner(
    app: AppHandle,
    state: &AppState,
    service: String,
    options: Option<AuthOptions>,
) -> LogoutResult {
    let account = options.as_ref().and_then(|o| o.account.as_deref());
    let mut files: Vec<String> = Vec::new();
    let mut official_removed = false;
    let mut revoke_warning: Option<String> = None;

    match service.as_str() {
        "spotify" => {
            // spotipy cachea el token en .cache-<usuario>; el .cache.db de
            // match-failures empieza por ".cache." (sin guion) y no se toca.
            for base in [&state.ctx.project_root, &state.ctx.session_dir] {
                if let Ok(entries) = std::fs::read_dir(base) {
                    for entry in entries.flatten() {
                        let name = entry.file_name().to_string_lossy().into_owned();
                        if name.starts_with(".cache-") {
                            files.push(entry.path().display().to_string());
                        }
                    }
                }
            }
        }
        "tidal" => {
            let name = tidal::session_file_for_account(account).to_string();
            files.push(state.ctx.project_root.join(&name).display().to_string());
            files.push(state.ctx.session_dir.join(&name).display().to_string());
        }
        "ytmusic" => {
            if let Some(sender) = state.oauth_cancel.lock().await.as_ref() {
                let _ = sender.send(true);
            }
            if state.store.exists() {
                if let Ok(Some(token)) = state.store.load() {
                    let revoke_token = token
                        .refresh_token
                        .clone()
                        .unwrap_or_else(|| token.access_token.clone());
                    if !revoke_token.is_empty() {
                        if let Err(e) = state.oauth.revoke_token(&revoke_token).await {
                            revoke_warning = Some(e.message());
                        }
                    }
                }
                if let Err(e) = state.store.remove() {
                    return LogoutResult {
                        ok: false,
                        error: Some(e),
                        removed: Vec::new(),
                        warning: revoke_warning,
                    };
                }
                official_removed = true;
            }
            // G3 fix: logout también debe borrar el headers_file resuelto
            // por config.yml (puede ser custom), no solo los dos fijos.
            // Las rutas SIEMPRE se resuelven contra project_root (el engine
            // escribe y env_check lee ahí, python.rs fija current_dir):
            // resolverlas contra el cwd del proceso las haría invisibles en
            // dev (cargo arranca desde src-tauri) y en el instalador.
            files = ytmusic_logout_files(&state.ctx.project_root, &state.ctx.config_path);
        }
        _ => {
            return LogoutResult {
                ok: false,
                error: Some("Servicio desconocido".to_string()),
                removed: Vec::new(),
                warning: revoke_warning,
            }
        }
    }

    let mut removed: Vec<String> = Vec::new();
    if official_removed {
        removed.push("Sesión de Google cifrada".to_string());
    }
    for f in files {
        let full = PathBuf::from(&f);
        if full.is_file() {
            match std::fs::remove_file(&full) {
                Ok(()) => removed.push(f),
                Err(e) => {
                    return LogoutResult {
                        ok: false,
                        error: Some(format!("No se pudo borrar {f}: {e}")),
                        removed,
                        warning: revoke_warning,
                    };
                }
            }
        }
    }
    let _ = &app;
    LogoutResult {
        ok: true,
        error: None,
        removed,
        warning: revoke_warning,
    }
}

/// Archivos de sesión de YouTube Music que el logout debe borrar, SIEMPRE
/// resueltos contra `project_root`: el engine escribe los headers ahí
/// (python.rs fija `current_dir = project_root`) y env_check los lee con
/// `project_root.join(...)` (config.rs). Resolverlos contra el cwd del
/// proceso los haría invisibles en dev (cargo arranca desde src-tauri) y
/// en el instalador.
///
/// Incluye los dos fijos (`.ytmusic_headers.json`, `oauth.json`) y, si
/// config.yml define un `headers_file` custom seguro, ese también.
/// Contención: el custom debe ser relativo, sin traversal, y nunca
/// config.yml ni archivos de sesión (evita borrar config.yml con un
/// headers_file malo). Un custom absoluto no se borra (decisión
/// intencional: no sabemos qué archivo es).
fn ytmusic_logout_files(project_root: &Path, config_path: &Path) -> Vec<String> {
    let mut files = vec![
        project_root.join(".ytmusic_headers.json").display().to_string(),
        project_root.join("oauth.json").display().to_string(),
    ];
    let mut yt_headers = ".ytmusic_headers.json".to_string();
    if let Ok(text) = std::fs::read_to_string(config_path) {
        if let Ok(value) = serde_yaml::from_str::<serde_yaml::Value>(&text) {
            if let Some(raw) = value
                .get("ytmusic")
                .and_then(|v| v.get("headers_file"))
                .and_then(|v| v.as_str())
                .map(|s| s.trim().to_string())
                .filter(|s| !s.is_empty())
            {
                yt_headers = raw;
            }
        }
    }
    let base_name = yt_headers
        .rsplit(['/', '\\'])
        .next()
        .unwrap_or(&yt_headers)
        .to_lowercase()
        .trim_end_matches(['.', ' '])
        .to_string();
    let is_safe_custom = base_name != ".ytmusic_headers.json"
        && base_name != "oauth.json"
        && !PathBuf::from(&yt_headers).is_absolute()
        && !yt_headers.contains("..")
        && base_name != "config.yml"
        && !base_name.starts_with(".session");
    if is_safe_custom {
        files.push(project_root.join(yt_headers).display().to_string());
    }
    files
}

fn busy_result() -> SimpleResult {
    SimpleResult {
        ok: false,
        error: Some("Ya hay un proceso en curso".to_string()),
        detail: None,
    }
}

// ---------------------------------------------------------------------------
// ytmusic:oauth-start / oauth-cancel / setup
// ---------------------------------------------------------------------------

#[tauri::command]
pub async fn ytmusic_oauth_start(
    app: AppHandle,
    state: State<'_, AppState>,
) -> Result<OAuthStartResult, String> {
    Ok(ytmusic_oauth_start_inner(app, &state).await)
}

async fn ytmusic_oauth_start_inner(app: AppHandle, state: &AppState) -> OAuthStartResult {
    if process_busy(state) {
        return OAuthStartResult {
            ok: false,
            error: Some("Ya hay un proceso en curso".to_string()),
            cancelled: None,
            label: None,
            mode: None,
            code: None,
            developer_detail: None,
        };
    }
    if state.oauth_cancel.lock().await.is_some() {
        return OAuthStartResult {
            ok: false,
            error: Some("Ya hay una conexión de Google en curso".to_string()),
            cancelled: None,
            label: None,
            mode: None,
            code: None,
            developer_detail: None,
        };
    }
    let Some(client) = config::google_oauth_config(&state.ctx.project_root, &state.ctx.resources_dir) else {
        return OAuthStartResult {
            ok: false,
            code: Some("oauth_not_configured".to_string()),
            error: Some(
                "Esta instalación todavía no tiene habilitada la conexión con Google. \
                 Usá la conexión manual o contactá al soporte de Relay."
                    .to_string(),
            ),
            developer_detail: Some(
                "Falta google-oauth-client.json en los recursos de la aplicación.".to_string(),
            ),
            cancelled: None,
            label: None,
            mode: None,
        };
    };

    let (cancel_tx, cancel_rx) = watch::channel(false);
    *state.oauth_cancel.lock().await = Some(cancel_tx.clone());

    let open_external = move |url: String| {
        let _ = tauri::async_runtime::spawn_blocking(move || {
            let _ = webbrowser::open(&url);
        });
    };

    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0);
    let flow = state
        .oauth
        .start_desktop_authorization(&client, open_external, 5 * 60 * 1000, cancel_rx, now)
        .await;

    *state.oauth_cancel.lock().await = None;
    let _ = &app;

    let mut token = match flow {
        Ok(token) => token,
        Err(OAuthError::Aborted) => {
            return OAuthStartResult {
                ok: false,
                cancelled: Some(true),
                label: None,
                mode: None,
                error: None,
                code: None,
                developer_detail: None,
            }
        }
        Err(e) => {
            return OAuthStartResult {
                ok: false,
                cancelled: None,
                label: None,
                mode: None,
                error: Some(e.message()),
                code: None,
                developer_detail: None,
            }
        }
    };
    if token.refresh_token.is_none() {
        return OAuthStartResult {
            ok: false,
            cancelled: None,
            label: None,
            mode: None,
            error: Some("Google no devolvió una sesión renovable. Inténtalo otra vez.".to_string()),
            code: None,
            developer_detail: None,
        };
    }
    token.provider = Some("youtube-data-api".to_string());
    token.account_label = state.oauth.fetch_account_label(&token.access_token).await.ok().flatten();
    if let Err(e) = state.store.save(&token) {
        return OAuthStartResult {
            ok: false,
            cancelled: None,
            label: None,
            mode: None,
            error: Some(e),
            code: None,
            developer_detail: None,
        };
    }
    OAuthStartResult {
        ok: true,
        cancelled: None,
        label: token
            .account_label
            .clone()
            .or(Some("Cuenta de Google".to_string())),
        mode: Some("official".to_string()),
        error: None,
        code: None,
        developer_detail: None,
    }
}

#[tauri::command]
pub async fn ytmusic_oauth_cancel(
    state: State<'_, AppState>,
) -> Result<SimpleResult, String> {
    let cancelled = state
        .oauth_cancel
        .lock()
        .await
        .as_ref()
        .map(|sender| sender.send(true).is_ok())
        .unwrap_or(false);
    Ok(SimpleResult {
        ok: cancelled,
        error: None,
        detail: None,
    })
}

// ---------------------------------------------------------------------------
// ytmusic:login-start / login-cancel (webview de Google, método de zuno)
// ---------------------------------------------------------------------------

#[tauri::command]
pub async fn ytmusic_login_start(
    app: AppHandle,
    state: State<'_, AppState>,
) -> Result<OAuthStartResult, String> {
    Ok(ytmusic_login_start_inner(app, &state).await)
}

async fn ytmusic_login_start_inner(app: AppHandle, state: &AppState) -> OAuthStartResult {
    if process_busy(state) {
        return OAuthStartResult {
            ok: false,
            error: Some("Ya hay un proceso en curso".to_string()),
            cancelled: None,
            label: None,
            mode: None,
            code: None,
            developer_detail: None,
        };
    }
    if app.get_webview_window(ytmusic_login::YOUTUBE_LOGIN_WINDOW).is_some() {
        return OAuthStartResult {
            ok: false,
            error: Some("Ya hay una conexión de Google en curso".to_string()),
            cancelled: None,
            label: None,
            mode: None,
            code: None,
            developer_detail: None,
        };
    }

    let cookie = match ytmusic_login::run_login_flow(app.clone()).await {
        Ok(cookie) => cookie,
        Err(ytmusic_login::LoginError::Cancelled) => {
            return OAuthStartResult {
                ok: false,
                cancelled: Some(true),
                label: None,
                mode: None,
                error: None,
                code: None,
                developer_detail: None,
            }
        }
        Err(e) => {
            return OAuthStartResult {
                ok: false,
                cancelled: None,
                label: None,
                mode: None,
                error: Some(e.message()),
                code: None,
                developer_detail: None,
            }
        }
    };

    // La sesión por webview reemplaza cualquier OAuth oficial previo: sin
    // token en el keyring, el motor usa el headers file como única vía de
    // autenticación (de lo contrario el token de solo lectura lo sombrearía).
    if let Err(e) = state.store.remove() {
        // No es fatal; se reporta para diagnóstico.
        eprintln!("[relay][warn] no se pudo limpiar el token OAuth previo: {e}");
    }

    let block = ytmusic_login::headers_block_from_cookie(&cookie);
    let verified = verify_ytmusic_headers(app, state, block).await;
    if verified.ok {
        OAuthStartResult {
            ok: true,
            cancelled: None,
            label: Some("Cuenta de Google".to_string()),
            mode: Some("manual".to_string()),
            error: None,
            code: None,
            developer_detail: None,
        }
    } else {
        OAuthStartResult {
            ok: false,
            cancelled: None,
            label: None,
            mode: None,
            error: verified.error,
            code: None,
            developer_detail: verified.detail,
        }
    }
}

#[tauri::command]
pub async fn ytmusic_login_cancel(app: AppHandle) -> Result<SimpleResult, String> {
    let closed = app
        .get_webview_window(ytmusic_login::YOUTUBE_LOGIN_WINDOW)
        .map(|window| {
            let _ = window.close();
            true
        })
        .unwrap_or(false);
    Ok(SimpleResult {
        ok: closed,
        error: None,
        detail: None,
    })
}

#[tauri::command]
pub async fn ytmusic_setup(
    app: AppHandle,
    state: State<'_, AppState>,
    headers_raw: String,
) -> Result<SimpleResult, String> {
    Ok(ytmusic_setup_inner(app, &state, headers_raw).await)
}

async fn ytmusic_setup_inner(app: AppHandle, state: &AppState, headers_raw: String) -> SimpleResult {
    verify_ytmusic_headers(app, state, headers_raw).await
}

/// Pipeline compartido de la sesión por headers: saneo del bloque, guardado
/// en `session_dir/ytmusic-headers.txt` y verificación real contra YouTube
/// Music vía `scripts/ytmusic_browser_setup.py` (contrato `AUTH_OK ytmusic`).
/// Lo usan la conexión manual y el login por webview.
async fn verify_ytmusic_headers(
    app: AppHandle,
    state: &AppState,
    headers_raw: String,
) -> SimpleResult {
    if process_busy(state) {
        return busy_result();
    }
    if headers_raw.trim().is_empty() {
        return SimpleResult {
            ok: false,
            error: Some("Pegá el bloque de request headers para continuar.".to_string()),
            detail: None,
        };
    }
    // Sanity check rápido (sin spawn): el bloque debe incluir la Cookie de
    // la sesión; X-Goog-AuthUser no se exige (algunos navegadores no lo
    // envían y ytmusicapi solo requiere que el header exista).
    let mut headers_raw = headers_raw;
    if !headers_raw.to_lowercase().contains("cookie:") {
        return SimpleResult {
            ok: false,
            error: Some(
                "El bloque pegado no parece incluir la Cookie de la sesión. \
                 Revisá los pasos: deben ser los request headers completos de music.youtube.com."
                    .to_string(),
            ),
            detail: None,
        };
    }
    if !headers_raw.to_lowercase().contains("x-goog-authuser") {
        headers_raw = format!("{}\nX-Goog-AuthUser: 0", headers_raw.trim_end());
    }
    let headers_path = state.ctx.session_dir.join("ytmusic-headers.txt");
    if let Err(e) = std::fs::create_dir_all(&state.ctx.session_dir)
        .and_then(|_| std::fs::write(&headers_path, &headers_raw))
    {
        return SimpleResult {
            ok: false,
            error: Some(format!("No se pudo guardar el bloque: {e}")),
            detail: None,
        };
    }

    let auth_ok = Arc::new(std::sync::atomic::AtomicBool::new(false));
    let last_slot: Arc<std::sync::Mutex<Option<String>>> = Arc::new(std::sync::Mutex::new(None));
    let on_line = {
        let app = app.clone();
        let auth_ok = auth_ok.clone();
        let slot = last_slot.clone();
        Arc::new(move |line: String| {
            if line.contains("AUTH_OK") && line.contains("ytmusic") {
                auth_ok.store(true, Ordering::SeqCst);
                return;
            }
            *slot.lock().unwrap() = Some(line.clone());
            let _ = app.emit("auth:line", &line);
        })
    };
    let args = state.runner.module_args(
        "spotify_to_tidal.scripts.ytmusic_browser_setup",
        &[
            "--headers-in".to_string(),
            headers_path.display().to_string(),
            "--config".to_string(),
            state.ctx.config_path.display().to_string(),
        ],
    );
    let result = state
        .runner
        .run(
            &args,
            &HashMap::new(),
            60_000,
            &state.active_child,
            on_line,
        )
        .await;

    if result.ok && auth_ok.load(Ordering::SeqCst) {
        SimpleResult {
            ok: true,
            error: None,
            detail: None,
        }
    } else {
        SimpleResult {
            ok: false,
            error: Some(
                result.error.unwrap_or_else(|| {
                    format!(
                        "No se pudo verificar la sesión de YouTube Music (código {})",
                        result.code
                    )
                }),
            ),
            detail: last_slot.lock().unwrap().clone(),
        }
    }
}

// ---------------------------------------------------------------------------
// shell:openExternal (solo music.youtube.com y developer.spotify.com)
// ---------------------------------------------------------------------------

#[tauri::command]
pub async fn open_external(
    _state: State<'_, AppState>,
    url: String,
) -> Result<OpenExternalResult, String> {
    let parsed = url::Url::parse(&url).ok();
    let allowed = parsed
        .as_ref()
        .map(|u| {
            u.scheme() == "https"
                && (u.host_str() == Some("music.youtube.com")
                    || u.host_str() == Some("developer.spotify.com"))
        })
        .unwrap_or(false);
    if !allowed {
        return Ok(OpenExternalResult { ok: false });
    }
    let opened = match tauri::async_runtime::spawn_blocking(move || webbrowser::open(&url)).await {
        Ok(Ok(())) => true,
        _ => false,
    };
    Ok(OpenExternalResult { ok: opened })
}

// ---------------------------------------------------------------------------
// export:open / files:notFound
// ---------------------------------------------------------------------------

#[tauri::command]
pub async fn export_open(state: State<'_, AppState>) -> Result<ExportResult, String> {
    if let Some(file) = config::latest_not_found(&state.ctx.project_root) {
        let opened = match tauri::async_runtime::spawn_blocking(move || {
            // Abre el archivo con la app del sistema (shell.openPath).
            webbrowser::open(&file.display().to_string())
        })
        .await
        {
            Ok(Ok(())) => true,
            _ => false,
        };
        if !opened {
            return Ok(ExportResult {
                ok: false,
                error: Some("No se pudo abrir el archivo".to_string()),
                opened_folder: None,
            });
        }
        return Ok(ExportResult {
            ok: true,
            error: None,
            opened_folder: None,
        });
    }
    let root = state.ctx.project_root.display().to_string();
    let _ = tauri::async_runtime::spawn_blocking(move || webbrowser::open(&root)).await;
    Ok(ExportResult {
        ok: true,
        error: None,
        opened_folder: Some(true),
    })
}

#[tauri::command]
pub fn files_not_found(state: State<'_, AppState>) -> NotFoundResult {
    let Some(file) = config::latest_not_found(&state.ctx.project_root) else {
        return NotFoundResult { lines: Vec::new() };
    };
    let lines = std::fs::read_to_string(&file)
        .map(|text| {
            text.lines()
                .map(|l| l.trim_end_matches('\r').to_string())
                .filter(|l| !l.is_empty())
                .take(50)
                .collect()
        })
        .unwrap_or_default();
    NotFoundResult { lines }
}

// ---------------------------------------------------------------------------
// list:spotify / list:ytmusic / list:tidal-playlists
// ---------------------------------------------------------------------------

async fn run_list(
    state: &AppState,
    args: &[String],
    extra_env: HashMap<String, String>,
    timeout_ms: u64,
) -> (crate::python::RunResult, Vec<String>) {
    let lines: Arc<std::sync::Mutex<Vec<String>>> = Arc::new(std::sync::Mutex::new(Vec::new()));
    let on_line = {
        let lines = lines.clone();
        Arc::new(move |line: String| lines.lock().unwrap().push(line))
    };
    let result = state
        .runner
        .run(args, &extra_env, timeout_ms, &state.active_child, on_line)
        .await;
    let lines = lines.lock().unwrap().clone();
    (result, lines)
}

#[tauri::command]
pub async fn list_spotify(
    app: AppHandle,
    state: State<'_, AppState>,
    account: Option<String>,
) -> Result<ListResult, String> {
    let _ = &app;
    if process_busy(&state) {
        return Ok(ListResult {
            ok: false,
            error: Some("Ya hay un proceso en curso".to_string()),
            items: None,
        });
    }
    // account: None = cuenta única (flujos st/ts/sy); "source"/"target" =
    // cuentas del flujo SS (cache propio + favoritos primero).
    let args = state
        .runner
        .module_args("spotify_to_tidal", &crate::spotify::build_spotify_list_args(account.as_deref()));
    let (result, lines) = run_list(&state, &args, HashMap::new(), 3 * 60 * 1000).await;
    if !result.ok {
        return Ok(list_failure(&lines, &result));
    }
    Ok(ListResult {
        ok: true,
        error: None,
        items: Some(parse_playlist_ndjson(&lines)),
    })
}

#[tauri::command]
pub async fn list_ytmusic(
    app: AppHandle,
    state: State<'_, AppState>,
) -> Result<ListResult, String> {
    let _ = &app;
    if process_busy(&state) {
        return Ok(ListResult {
            ok: false,
            error: Some("Ya hay un proceso en curso".to_string()),
            items: None,
        });
    }
    let extra_env = match youtube_process_env(&state).await {
        Ok(env) => env,
        Err(message) => {
            return Ok(ListResult {
                ok: false,
                error: Some(message),
                items: None,
            })
        }
    };
    let args = state.runner.module_args("spotify_to_tidal", &["--ytmusic-list".to_string()]);
    let (result, lines) = run_list(&state, &args, extra_env, 3 * 60 * 1000).await;
    if !result.ok {
        return Ok(list_failure(&lines, &result));
    }
    Ok(ListResult {
        ok: true,
        error: None,
        items: Some(parse_playlist_ndjson(&lines)),
    })
}

#[tauri::command]
pub async fn list_tidal_playlists(
    app: AppHandle,
    state: State<'_, AppState>,
    account: String,
) -> Result<ListResult, String> {
    let _ = &app;
    if account != "source" && account != "target" && account != "single" {
        return Ok(ListResult {
            ok: false,
            error: Some("Cuenta inválida".to_string()),
            items: None,
        });
    }
    if process_busy(&state) {
        return Ok(ListResult {
            ok: false,
            error: Some("Ya hay un proceso en curso".to_string()),
            items: None,
        });
    }
    // Cadena de listados: source y target se encolan (Promise.all en la UI).
    let _chain = state.list_chain.lock().await;
    state.list_running.store(true, Ordering::SeqCst);
    let args = state
        .runner
        .module_args("spotify_to_tidal", &tidal::build_tidal_list_args(Some(&account)));
    let (result, lines) = run_list(&state, &args, HashMap::new(), 3 * 60 * 1000).await;
    state.list_running.store(false, Ordering::SeqCst);
    if !result.ok {
        return Ok(list_failure(&lines, &result));
    }
    Ok(ListResult {
        ok: true,
        error: None,
        items: Some(parse_playlist_ndjson(&lines)),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn write_config(dir: &std::path::Path, text: &str) -> std::path::PathBuf {
        let config = dir.join("config.yml");
        std::fs::write(&config, text).unwrap();
        config
    }

    #[test]
    fn ytmusic_logout_files_always_resolve_against_project_root() {
        let dir = tempfile::tempdir().unwrap();
        let config = write_config(dir.path(), "ytmusic:\n  headers_file: mi_headers.json\n");
        let files = ytmusic_logout_files(dir.path(), &config);

        let expected = [
            dir.path().join(".ytmusic_headers.json"),
            dir.path().join("oauth.json"),
            dir.path().join("mi_headers.json"),
        ];
        for path in expected {
            let rendered = path.display().to_string();
            assert!(
                files.iter().any(|f| f == &rendered),
                "falta {rendered} en {files:?}"
            );
        }
        // Ninguna ruta puede depender del cwd del proceso: todas absolutas.
        for f in &files {
            assert!(PathBuf::from(f).is_absolute(), "ruta relativa: {f}");
        }
    }

    #[test]
    fn ytmusic_logout_defaults_when_no_config_or_no_headers_file() {
        let dir = tempfile::tempdir().unwrap();
        // Sin config.yml: solo los dos fijos, contra project_root.
        let files = ytmusic_logout_files(dir.path(), &dir.path().join("config.yml"));
        assert_eq!(files.len(), 2);
        assert!(files.iter().all(|f| PathBuf::from(f).is_absolute()));

        // Con headers_file pero sin sección ytmusic: mismos dos fijos.
        let config = write_config(dir.path(), "tidal:\n  quality: hifi\n");
        let files = ytmusic_logout_files(dir.path(), &config);
        assert_eq!(files.len(), 2);
    }

    #[test]
    fn ytmusic_logout_rejects_unsafe_custom_headers() {
        // Traversal, absoluto, config.yml y archivos de sesión nunca se borran.
        let unsafe_names = [
            "../config.yml",
            "config.yml",
            ".session.yml",
            ".session_source.yml",
            "a/../../b.json",
        ];
        for bad in unsafe_names {
            let dir = tempfile::tempdir().unwrap();
            let config = write_config(
                dir.path(),
                &format!("ytmusic:\n  headers_file: {bad}\n"),
            );
            let files = ytmusic_logout_files(dir.path(), &config);
            assert_eq!(
                files.len(),
                2,
                "headers_file {bad:?} no debe agregarse: {files:?}"
            );
        }

        // Absoluto (ventana de Windows): se respeta la contención.
        let dir = tempfile::tempdir().unwrap();
        let config = write_config(dir.path(), "ytmusic:\n  headers_file: C:/x/h.json\n");
        let files = ytmusic_logout_files(dir.path(), &config);
        assert_eq!(files.len(), 2, "ruta absoluta no debe borrarse: {files:?}");
    }
}
