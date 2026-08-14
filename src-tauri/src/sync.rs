//! Gestión de procesos de sync (extraída de ``commands.rs``): rutas de
//! jobs (st / yt / tt), el bucle de corrida con el pump de líneas del
//! engine, el contrato ``sync:exit`` y el guard de proceso único.
//!
//! Los comandos IPC y el estado viven en ``commands``; los parsers del
//! contrato NDJSON en ``parsers``.

use std::collections::HashMap;
use std::sync::atomic::Ordering;
use std::sync::{Arc, Mutex};
use std::time::Instant;

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter, State};

use crate::commands::AppState;
use crate::config;
use crate::parsers::{parse_ndjson, progress_line};
use crate::store::GoogleToken;
use crate::tidal;

// ---------------------------------------------------------------------------
// Entrada / salida del comando sync:start
// ---------------------------------------------------------------------------

// camelCase: el contrato histórico del renderer (app.js de Electron y
// SyncRequest.buildSyncOptions) envía playlistIds/playlistName/targetName.
#[derive(Deserialize)]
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

// ---------------------------------------------------------------------------
// Guard de proceso único
// ---------------------------------------------------------------------------

/// Mismo guard que main.js: un solo proceso activo a la vez, salvo la
/// cadena de listados de Tidal (dos cuentas en paralelo, encoladas).
pub fn process_busy(state: &AppState) -> bool {
    let busy = state
        .active_child
        .try_lock()
        .map(|g| g.is_some())
        .unwrap_or(true);
    busy && !state.list_running.load(Ordering::SeqCst)
}

// ---------------------------------------------------------------------------
// Entorno de YouTube (token oficial para las corridas yt)
// ---------------------------------------------------------------------------

/// Token oficial de YouTube, refrescándolo si hace falta (port de
/// `getOfficialYouTubeToken`). Devuelve `Ok(None)` si no hay sesión.
pub(crate) async fn get_official_youtube_token(
    state: &AppState,
) -> Result<Option<GoogleToken>, String> {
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

pub async fn youtube_process_env(state: &AppState) -> Result<HashMap<String, String>, String> {
    if !state.store.exists() {
        return Ok(HashMap::new());
    }
    let token = get_official_youtube_token(state).await?;
    Ok(token
        .filter(|t| !t.access_token.is_empty())
        .map(|t| HashMap::from([("RELAY_YOUTUBE_ACCESS_TOKEN".to_string(), t.access_token)]))
        .unwrap_or_default())
}

// ---------------------------------------------------------------------------
// sync:start / sync:cancel
// ---------------------------------------------------------------------------

#[tauri::command]
pub async fn sync_start(
    app: AppHandle,
    state: State<'_, AppState>,
    req: SyncRequest,
) -> Result<SyncResult, String> {
    Ok(sync_start_inner(app, &state, req).await)
}

pub async fn sync_start_inner(app: AppHandle, state: &AppState, req: SyncRequest) -> SyncResult {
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
                // Contrato NDJSON del engine: los eventos progress/summary
                // se reemiten a la UI en el formato legacy que el renderer
                // conoce (PROGRESS m t n / SUMMARY <json>); el texto humano
                // pasa tal cual.
                if let Some((event_type, value)) = parse_ndjson(&line) {
                    match event_type.as_str() {
                        "progress" => {
                            let _ = app.emit("sync:line", progress_line(&value));
                            return;
                        }
                        "summary" => {
                            let mut payload = value;
                            if let Some(map) = payload.as_object_mut() {
                                map.remove("type");
                            }
                            *slot.lock().unwrap() = Some(payload.clone());
                            let _ = app.emit("sync:line", format!("SUMMARY {payload}"));
                            return;
                        }
                        _ => {} // tipo desconocido: tratar como texto humano
                    }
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
pub async fn sync_cancel(state: State<'_, AppState>) -> Result<crate::commands::SimpleResult, String> {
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
    Ok(crate::commands::SimpleResult {
        ok: killed,
        error: None,
        detail: None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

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
}
