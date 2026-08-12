//! Los 14 comandos IPC del shell (port de los handlers de
//! `electron/main.js`): mismo contrato de datos y mismos mensajes de
//! error que el preload expuso vía `window.relay`.
//!
//! Nota Tauri v2: los comandos async con referencias en los inputs deben
//! devolver `Result`. El wrapper externo siempre devuelve `Ok(payload)`
//! para conservar el contrato del preload (la promesa resuelve con el
//! objeto `{ok: ...}`, nunca rechaza por un error de negocio).

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Instant;

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter, State};
use tokio::sync::watch;

use crate::config::{self, EnvContext, EnvSnapshot};
use crate::oauth::{GoogleOAuth, OAuthError};
use crate::python::{ChildHandle, Runner};
use crate::store::{GoogleToken, SecureStore};
use crate::tidal;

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
pub struct PlaylistItem {
    pub id: String,
    pub count: u32,
    pub name: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub liked: Option<bool>,
    // camelCase: mismo contrato que la salida del snapshot (tidal.rs) y
    // que los items del DemoAdapter (isFavorites).
    #[serde(rename = "isFavorites", skip_serializing_if = "Option::is_none")]
    pub is_favorites: Option<bool>,
}

#[derive(Serialize)]
pub struct ListResult {
    pub ok: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub items: Option<Vec<PlaylistItem>>,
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
pub struct SyncResult {
    pub ok: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
}

#[derive(Serialize, Clone)]
pub struct SyncExitPayload {
    pub ok: bool,
    pub code: i32,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub summary: Option<serde_json::Value>,
    pub elapsed: u64,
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

#[derive(Deserialize)]
// camelCase: el contrato histórico del renderer (app.js de Electron y
// SyncRequest.buildSyncOptions) envía playlistIds/playlistName/targetName.
#[serde(rename_all = "camelCase")]
pub struct SyncOptions {
    #[serde(default)]
    pub mode: Option<String>,
    #[serde(default)]
    pub playlist_ids: Option<Vec<String>>,
    #[serde(default)]
    pub uri: Option<String>,
    #[serde(default)]
    pub playlist_name: Option<String>,
    #[serde(default)]
    pub playlists: Option<Vec<String>>,
    #[serde(default)]
    pub target_name: Option<String>,
    #[serde(default)]
    pub source: Option<String>,
}

#[derive(Deserialize)]
pub struct SyncRequest {
    pub route: String,
    pub options: SyncOptions,
}

// ---------------------------------------------------------------------------
// Guard de proceso único
// ---------------------------------------------------------------------------

/// Mismo guard que main.js: un solo proceso activo a la vez, salvo la
/// cadena de listados de Tidal (dos cuentas en paralelo, encoladas).
fn process_busy(state: &AppState) -> bool {
    let busy = state
        .active_child
        .try_lock()
        .map(|g| g.is_some())
        .unwrap_or(true);
    busy && !state.list_running.load(Ordering::SeqCst)
}

fn busy_result() -> SimpleResult {
    SimpleResult {
        ok: false,
        error: Some("Ya hay un proceso en curso".to_string()),
        detail: None,
    }
}

// ---------------------------------------------------------------------------
// env:check
// ---------------------------------------------------------------------------

/// Token oficial de YouTube, refrescándolo si hace falta (port de
/// `getOfficialYouTubeToken`). Devuelve `Ok(None)` si no hay sesión.
async fn get_official_youtube_token(state: &AppState) -> Result<Option<GoogleToken>, String> {
    let token = match state.store.load() {
        Ok(Some(token)) => token,
        Ok(None) => return Ok(None),
        Err(e) => return Err(e),
    };
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0);
    if !token.access_token.is_empty() && token.expires_at > now + 2 * 60 * 1000 {
        return Ok(Some(token));
    }
    let Some(refresh_token) = token.refresh_token.clone() else {
        return Err("La sesión de Google venció. Vuelve a conectar tu cuenta.".to_string());
    };
    let client = config::google_oauth_config(&state.ctx.project_root, &state.ctx.resources_dir).ok_or_else(|| {
        "Esta versión de Relay no incluye la configuración OAuth de Google.".to_string()
    })?;
    let refreshed = state
        .oauth
        .refresh_access_token(&client, &refresh_token, now)
        .await
        .map_err(|e| format!("No pudimos renovar la sesión de Google: {}", e.message()))?;
    let next = GoogleToken {
        access_token: refreshed.access_token,
        refresh_token: Some(refreshed.refresh_token.unwrap_or(refresh_token)),
        expires_at: refreshed.expires_at,
        token_type: refreshed.token_type,
        scope: refreshed.scope,
        id_token: refreshed.id_token,
        provider: token.provider,
        account_label: token.account_label,
    };
    state.store.save(&next).map_err(|e| e.to_string())?;
    Ok(Some(next))
}

async fn youtube_process_env(state: &AppState) -> Result<HashMap<String, String>, String> {
    if !state.store.exists() {
        return Ok(HashMap::new());
    }
    let token = get_official_youtube_token(state).await?;
    Ok(token
        .filter(|t| !t.access_token.is_empty())
        .map(|t| HashMap::from([("RELAY_YOUTUBE_ACCESS_TOKEN".to_string(), t.access_token)]))
        .unwrap_or_default())
}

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
        match get_official_youtube_token(state).await {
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
        "spotify" => (
            "spotify_to_tidal.scripts.auth_desktop",
            vec!["spotify".to_string()],
        ),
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

    let last_slot: Arc<Mutex<Option<String>>> = Arc::new(Mutex::new(None));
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
            let mut yt_headers = ".ytmusic_headers.json".to_string();
            if let Ok(text) = std::fs::read_to_string(&state.ctx.config_path) {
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
            files.push(".ytmusic_headers.json".to_string());
            files.push("oauth.json".to_string());
            // Contencion: el headers_file custom debe ser relativo al
            // proyecto, sin traversal, y nunca config.yml ni archivos de
            // sesión (evita borrar config.yml con un headers_file malo).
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
                files.push(yt_headers);
            }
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

#[tauri::command]
pub async fn ytmusic_setup(
    app: AppHandle,
    state: State<'_, AppState>,
    headers_raw: String,
) -> Result<SimpleResult, String> {
    Ok(ytmusic_setup_inner(app, &state, headers_raw).await)
}

async fn ytmusic_setup_inner(app: AppHandle, state: &AppState, headers_raw: String) -> SimpleResult {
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

    let auth_ok = Arc::new(AtomicBool::new(false));
    let last_slot: Arc<Mutex<Option<String>>> = Arc::new(Mutex::new(None));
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
// shell:openExternal (solo music.youtube.com)
// ---------------------------------------------------------------------------

#[tauri::command]
pub async fn open_external(
    _state: State<'_, AppState>,
    url: String,
) -> Result<OpenExternalResult, String> {
    let parsed = url::Url::parse(&url).ok();
    let allowed = parsed
        .as_ref()
        .map(|u| u.scheme() == "https" && u.host_str() == Some("music.youtube.com"))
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
// sync:start / sync:cancel
// ---------------------------------------------------------------------------

fn parse_summary_line(line: &str) -> Option<serde_json::Value> {
    let rest = line.strip_prefix("SUMMARY ")?;
    serde_json::from_str(rest).ok()
}

#[tauri::command]
pub async fn sync_start(
    app: AppHandle,
    state: State<'_, AppState>,
    req: SyncRequest,
) -> Result<SyncResult, String> {
    Ok(sync_start_inner(app, &state, req).await)
}

async fn sync_start_inner(app: AppHandle, state: &AppState, req: SyncRequest) -> SyncResult {
    if process_busy(state) {
        return SyncResult {
            ok: false,
            error: Some("Ya hay un proceso en curso".to_string()),
        };
    }
    let options = req.options;
    let mut jobs: Vec<(String, Vec<String>)> = Vec::new();

    match req.route.as_str() {
        "st" => {
            let mode = options.mode.as_deref().unwrap_or("");
            if mode == "reimport" {
                // F1a: reimport de "songs not found".
                let Some(not_found_file) = config::latest_not_found(&state.ctx.project_root) else {
                    return SyncResult {
                        ok: false,
                        error: Some("No hay archivo de canciones no encontradas".to_string()),
                    };
                };
                let mut args = vec!["--input".to_string(), not_found_file.display().to_string()];
                if let Some(name) = options.playlist_name.as_deref().map(str::trim) {
                    if !name.is_empty() {
                        args.push("--playlist".to_string());
                        args.push(name.to_string());
                    }
                }
                jobs.push(("spotify_to_tidal.scripts.reimport_not_found".to_string(), args));
            } else if mode == "playlists" {
                // F1b: N playlists específicas por id.
                let ids = options.playlist_ids.unwrap_or_default();
                if ids.is_empty() {
                    return SyncResult {
                        ok: false,
                        error: Some("Lista de playlists inválida".to_string()),
                    };
                }
                let mut args = vec!["--spotify-playlists".to_string()];
                args.extend(ids);
                jobs.push(("spotify_to_tidal".to_string(), args));
            } else if mode == "uri" {
                let uri = options.uri.clone().unwrap_or_default();
                if uri.is_empty() {
                    return SyncResult {
                        ok: false,
                        error: Some("Falta la URI a sincronizar".to_string()),
                    };
                }
                jobs.push((
                    "spotify_to_tidal".to_string(),
                    vec!["--uri".to_string(), uri],
                ));
            } else if mode == "favorites" {
                jobs.push((
                    "spotify_to_tidal".to_string(),
                    vec!["--sync-favorites".to_string()],
                ));
            } else if mode.is_empty() || mode == "all" {
                // Sin modo o "all" (Todo): la biblioteca entera, default del CLI.
                jobs.push(("spotify_to_tidal".to_string(), Vec::new()));
            } else {
                // Fail closed: un modo desconocido no dispara el sync completo.
                return SyncResult {
                    ok: false,
                    error: Some(format!("Modo de sincronización desconocido: {mode}")),
                };
            }
        }
        "yt" => {
            let playlists = options.playlists.clone().unwrap_or_default();
            if playlists.is_empty() {
                return SyncResult {
                    ok: false,
                    error: Some("Lista de playlists inválida".to_string()),
                };
            }
            let analyze = options.mode.as_deref() == Some("analyze");
            let flag = if analyze {
                "--ytmusic-analyze"
            } else {
                "--ytmusic-sync"
            };
            let mut target_args: Vec<String> = Vec::new();
            if let Some(name) = options.target_name.as_deref().map(str::trim) {
                if !name.is_empty() {
                    target_args.push("--ytmusic-target-name".to_string());
                    target_args.push(name.to_string());
                }
            }
            for id in playlists {
                if id.is_empty() {
                    continue;
                }
                if id == "LM" && !analyze {
                    let mut args = vec!["--ytmusic-liked".to_string()];
                    args.extend(target_args.clone());
                    jobs.push(("spotify_to_tidal".to_string(), args));
                } else {
                    let mut args = vec![flag.to_string(), id];
                    args.extend(target_args.clone());
                    jobs.push(("spotify_to_tidal".to_string(), args));
                }
            }
        }
        "tt" => {
            if options.mode.as_deref() == Some("favorites-export") {
                // F2b: favoritos → playlist compartible (.session.yml).
                let name = options.playlist_name.clone().unwrap_or_default();
                let name = name.trim().to_string();
                if name.is_empty() {
                    return SyncResult {
                        ok: false,
                        error: Some("Falta el nombre de la playlist".to_string()),
                    };
                }
                jobs.push((
                    "spotify_to_tidal".to_string(),
                    vec!["--tidal-favorites-to-playlist".to_string(), name],
                ));
            } else {
                // REQ-106/D7: copia ENTRE DOS CUENTAS.
                let source = options
                    .source
                    .clone()
                    .unwrap_or_else(|| tidal::FAVORITES_SENTINEL.to_string());
                let args = tidal::build_tidal_copy_args(&source, options.target_name.as_deref());
                jobs.push(("spotify_to_tidal".to_string(), args));
            }
        }
        _ => {
            return SyncResult {
                ok: false,
                error: Some("Ruta desconocida".to_string()),
            };
        }
    }

    if jobs.is_empty() {
        return SyncResult {
            ok: false,
            error: Some("No hay nada que sincronizar".to_string()),
        };
    }

    let started_at = Instant::now();
    let elapsed_seconds = || started_at.elapsed().as_secs();
    let mut last_summary: Option<serde_json::Value> = None;

    for (i, (module, args)) in jobs.iter().enumerate() {
        if jobs.len() > 1 {
            let _ = app.emit("sync:line", format!("[{}/{}]", i + 1, jobs.len()));
        }
        let extra_env = if req.route == "yt" {
            // A batch can run for hours. Refresh between playlists instead of
            // reusing the access token captured before the first job.
            match youtube_process_env(state).await {
                Ok(env) => env,
                Err(message) => {
                    let payload = SyncExitPayload {
                        ok: false,
                        code: -1,
                        error: Some(message.clone()),
                        summary: last_summary.clone(),
                        elapsed: elapsed_seconds(),
                    };
                    let _ = app.emit("sync:exit", &payload);
                    return SyncResult {
                        ok: false,
                        error: Some(message),
                    };
                }
            }
        } else {
            HashMap::new()
        };

        let summary_slot: Arc<Mutex<Option<serde_json::Value>>> = Arc::new(Mutex::new(None));
        let on_line = {
            let app = app.clone();
            let slot = summary_slot.clone();
            Arc::new(move |line: String| {
                if let Some(summary) = parse_summary_line(&line) {
                    *slot.lock().unwrap() = Some(summary);
                }
                let _ = app.emit("sync:line", &line);
            })
        };
        let args = state.runner.module_args(module, args);
        let result = state
            .runner
            .run(&args, &extra_env, 0, &state.active_child, on_line)
            .await;
        // El último SUMMARY del job alimenta el payload de sync:exit.
        if let Some(summary) = summary_slot.lock().unwrap().take() {
            last_summary = Some(summary);
        }

        if !result.ok {
            let payload = SyncExitPayload {
                ok: false,
                code: result.code,
                error: Some(
                    result.error.unwrap_or_else(|| {
                        format!("El proceso terminó con código {}", result.code)
                    }),
                ),
                summary: last_summary.clone(),
                elapsed: elapsed_seconds(),
            };
            let _ = app.emit("sync:exit", &payload);
            return SyncResult {
                ok: false,
                error: None,
            };
        }
    }

    let payload = SyncExitPayload {
        ok: true,
        code: 0,
        error: None,
        summary: last_summary.clone(),
        elapsed: elapsed_seconds(),
    };
    let _ = app.emit("sync:exit", &payload);
    SyncResult {
        ok: true,
        error: None,
    }
}

#[tauri::command]
pub async fn sync_cancel(state: State<'_, AppState>) -> Result<SimpleResult, String> {
    let killed = state
        .active_child
        .lock()
        .await
        .as_ref()
        .map(|handle| {
            handle.kill();
            true
        })
        .unwrap_or(false);
    Ok(SimpleResult {
        ok: killed,
        error: None,
        detail: None,
    })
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

/// `PLAYLIST_RE` de main.js: `^\s*(★| )\s+(\S+)\s+(\d+)\s+tracks?\s+(.+)$`.
fn playlist_re() -> regex::Regex {
    regex::Regex::new(r"^\s*([★ ])\s+(\S+)\s+(\d+)\s+tracks?\s+(.+)$").expect("regex estática")
}

fn parse_playlist_lines(lines: &[String], star_means_liked: bool) -> Vec<PlaylistItem> {
    let re = playlist_re();
    lines
        .iter()
        .filter_map(|line| {
            let caps = re.captures(line)?;
            let starred = caps.get(1).map(|m| m.as_str() == "★").unwrap_or(false);
            let id = caps.get(2).map(|m| m.as_str().to_string()).unwrap_or_default();
            let count: u32 = caps.get(3).and_then(|m| m.as_str().parse().ok()).unwrap_or(0);
            let name = caps.get(4).map(|m| m.as_str().trim().to_string()).unwrap_or_default();
            if star_means_liked {
                Some(PlaylistItem {
                    id,
                    count,
                    name,
                    liked: Some(starred),
                    is_favorites: None,
                })
            } else {
                let is_favorites = starred;
                Some(PlaylistItem {
                    id: if is_favorites { "favorites".to_string() } else { id },
                    count,
                    name: if is_favorites { "Mis favoritos".to_string() } else { name },
                    liked: None,
                    is_favorites: Some(is_favorites),
                })
            }
        })
        .collect()
}

fn list_failure(lines: &[String], result: &crate::python::RunResult) -> ListResult {
    let re = playlist_re();
    let detail = lines
        .iter()
        .find(|l| !l.trim().is_empty() && !re.is_match(l))
        .cloned()
        .or_else(|| result.error.clone());
    ListResult {
        ok: false,
        error: Some(detail.unwrap_or_else(|| format!("Código {}", result.code))),
        items: None,
    }
}

async fn run_list(
    state: &AppState,
    args: &[String],
    extra_env: HashMap<String, String>,
    timeout_ms: u64,
) -> (crate::python::RunResult, Vec<String>) {
    let lines: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));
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
) -> Result<ListResult, String> {
    let _ = &app;
    if process_busy(&state) {
        return Ok(ListResult {
            ok: false,
            error: Some("Ya hay un proceso en curso".to_string()),
            items: None,
        });
    }
    let args = state.runner.module_args("spotify_to_tidal", &["--spotify-list".to_string()]);
    let (result, lines) = run_list(&state, &args, HashMap::new(), 3 * 60 * 1000).await;
    if !result.ok {
        return Ok(list_failure(&lines, &result));
    }
    Ok(ListResult {
        ok: true,
        error: None,
        items: Some(parse_playlist_lines(&lines, false)),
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
        items: Some(parse_playlist_lines(&lines, true)),
    })
}

#[tauri::command]
pub async fn list_tidal_playlists(
    app: AppHandle,
    state: State<'_, AppState>,
    account: String,
) -> Result<ListResult, String> {
    let _ = &app;
    if account != "source" && account != "target" {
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
        items: Some(parse_playlist_lines(&lines, false)),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn playlist_re_parses_star_and_plain_lines() {
        let lines = vec![
            "★ LM 42 tracks Me gusta".to_string(),
            "  PL123 7 tracks Mi playlist".to_string(),
            "   PL9  3 track Sencillo".to_string(),
        ];
        let yt = parse_playlist_lines(&lines, true);
        assert_eq!(yt.len(), 3);
        assert_eq!(yt[0].id, "LM");
        assert_eq!(yt[0].count, 42);
        assert_eq!(yt[0].liked, Some(true));
        assert_eq!(yt[1].liked, Some(false));

        let tt = parse_playlist_lines(&lines, false);
        assert_eq!(tt[0].id, "favorites");
        assert_eq!(tt[0].name, "Mis favoritos");
        assert_eq!(tt[0].is_favorites, Some(true));
        assert_eq!(tt[1].is_favorites, Some(false));
        assert_eq!(tt[2].count, 3);
        assert_eq!(tt[2].name, "Sencillo");
    }

    #[test]
    fn playlist_re_ignores_non_listing_lines() {
        let lines = vec!["un error del CLI".to_string()];
        assert!(parse_playlist_lines(&lines, false).is_empty());
    }

    #[test]
    fn summary_line_parses_json_payload() {
        let summary = parse_summary_line(r#"SUMMARY {"matched":5,"total":10}"#).unwrap();
        assert_eq!(summary["matched"], 5);
        assert!(parse_summary_line("una línea normal").is_none());
    }

    #[test]
    fn sync_options_deserialize_camel_case_keys() {
        // Contrato histórico del renderer: playlistIds/playlistName/targetName.
        let req: SyncRequest = serde_json::from_str(
            r#"{"route":"st","options":{"mode":"playlists","playlistIds":["a","b"],"playlistName":"X","targetName":"Y","uri":"spotify:playlist:1"}}"#,
        )
        .unwrap();
        assert_eq!(req.route, "st");
        assert_eq!(req.options.mode.as_deref(), Some("playlists"));
        assert_eq!(
            req.options.playlist_ids.as_deref(),
            Some(&["a".to_string(), "b".to_string()][..])
        );
        assert_eq!(req.options.playlist_name.as_deref(), Some("X"));
        assert_eq!(req.options.target_name.as_deref(), Some("Y"));
        assert_eq!(req.options.uri.as_deref(), Some("spotify:playlist:1"));
    }

    #[test]
    fn playlist_item_serializes_is_favorites_camel_case() {
        // El renderer lee p.isFavorites (igual que el DemoAdapter).
        let item = PlaylistItem {
            id: "favorites".to_string(),
            count: 5,
            name: "Mis favoritos".to_string(),
            liked: None,
            is_favorites: Some(true),
        };
        let json = serde_json::to_string(&item).unwrap();
        assert!(json.contains("\"isFavorites\":true"), "got {json}");
    }
}
