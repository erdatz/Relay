//! Login de YouTube Music por webview embebido (adaptado de
//! zuno / JustAnotherMusicClient, Apache-2.0).
//!
//! En vez de OAuth2 (que exige un cliente Google Cloud emitido por el
//! publicador), este flujo abre una ventana con la página de login de Google
//! (`accounts.google.com/ServiceLogin?service=youtube`) en una partición de
//! datos propia. Cuando el usuario termina de iniciar sesión, Google redirige
//! a `music.youtube.com` y la app cosecha las cookies de sesión que el webview
//! ya guardó (`SAPISID`, `__Secure-3PAPISID`, etc.) con `cookies_for_url`.
//!
//! Es el mismo nivel de acceso que la conexión manual por cookie — incluye
//! escritura de playlists — pero sin copiar ni pegar nada. El motor Python
//! recibe la sesión como un bloque de headers estándar, igual que en el flujo
//! manual existente.
//!
//! La contraseña del usuario nunca pasa por la app: la página la recibe
//! Google directamente en el webview.

use std::collections::HashSet;
use std::time::Duration;

use tauri::{Manager, WebviewWindow};

/// Página de login de Google con `continue` a YouTube Music. Igual que zuno.
pub const YOUTUBE_LOGIN_URL: &str = "https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fmusic.youtube.com%2F";
/// Nombre de la ventana del webview de login.
pub const YOUTUBE_LOGIN_WINDOW: &str = "youtube-music-login";
/// Partición de datos propia del webview de login, para que su almacenamiento
/// no contamine (ni sea contaminado por) el de la ventana principal.
pub const YOUTUBE_LOGIN_DATA_DIR: &str = "youtube-login-webview";

const MUSIC_HOME: &str = "https://music.youtube.com/";
/// Cualquiera de estas cookies de autenticación basta para considerar la
/// sesión iniciada (mismo criterio que zuno).
const AUTH_COOKIE_NAMES: [&str; 3] = ["SAPISID", "__Secure-1PAPISID", "__Secure-3PAPISID"];
/// Tiempo máximo de espera al usuario (5 minutos, igual que zuno).
const LOGIN_POLL_SECONDS: u32 = 300;

#[derive(Debug, Clone)]
pub enum LoginError {
    /// El usuario cerró la ventana de login.
    Cancelled,
    /// Se agotó el tiempo de espera sin completar el login.
    TimedOut,
    /// Error normal con mensaje para el usuario.
    Message(String),
}

impl LoginError {
    pub fn message(self) -> String {
        match self {
            LoginError::Cancelled => "Inicio de sesión cancelado.".to_string(),
            LoginError::TimedOut => {
                "El inicio de sesión con Google agotó el tiempo de espera (5 minutos).".to_string()
            }
            LoginError::Message(msg) => msg,
        }
    }
}

/// Decide si las cookies cosechadas corresponden a una sesión autenticada de
/// YouTube Music y, de ser así, las serializa como valor del header `Cookie`.
///
/// Separada del acceso al webview para poder testear la lógica pura.
fn session_cookie_from_entries(
    cookies: &[(String, String)],
    on_music_page: bool,
) -> Option<String> {
    if !on_music_page {
        return None;
    }
    let names: HashSet<&str> = cookies.iter().map(|(name, _)| name.as_str()).collect();
    if !AUTH_COOKIE_NAMES.iter().any(|name| names.contains(name)) {
        return None;
    }
    Some(
        cookies
            .iter()
            .map(|(name, value)| format!("{name}={value}"))
            .collect::<Vec<_>>()
            .join("; "),
    )
}

/// Construye el bloque de headers que el motor Python ya entiende (mismo
/// formato que la conexión manual: ytmusicapi recalcula el `authorization`
/// por request, así que solo hacen falta la cookie y el authuser).
pub fn headers_block_from_cookie(cookie: &str) -> String {
    format!("cookie: {cookie}\nx-goog-authuser: 0")
}

/// Abre la ventana de login con su propia partición de datos.
fn build_login_window(app: &tauri::AppHandle) -> Result<WebviewWindow, LoginError> {
    if let Some(existing) = app.get_webview_window(YOUTUBE_LOGIN_WINDOW) {
        let _ = existing.close();
    }

    let blank_url: url::Url = "about:blank"
        .parse()
        .map_err(|e| LoginError::Message(format!("URL de login inválida: {e}")))?;
    let mut builder = tauri::WebviewWindowBuilder::new(
        app,
        YOUTUBE_LOGIN_WINDOW,
        tauri::WebviewUrl::External(blank_url),
    )
    .title("Iniciar sesión en YouTube Music")
    .visible(true)
    .inner_size(520.0, 760.0);

    // Partición de datos propia en Windows/Linux. En macOS el equivalente es
    // `data_store_identifier`, solo disponible en macOS 14+.
    #[cfg(not(target_os = "macos"))]
    {
        let data_dir = app
            .path()
            .app_local_data_dir()
            .map_err(|e| LoginError::Message(format!("Directorio de datos no disponible: {e}")))?
            .join(YOUTUBE_LOGIN_DATA_DIR);
        builder = builder.data_directory(data_dir);
    }

    builder
        .build()
        .map_err(|e| LoginError::Message(format!("No se pudo abrir el inicio de sesión: {e}")))
}

/// Cosecha la cookie de sesión del webview, si el usuario ya está en
/// `music.youtube.com` con una sesión autenticada.
fn harvest_session_cookie(window: &WebviewWindow) -> Result<Option<String>, LoginError> {
    let cookie_url: url::Url = MUSIC_HOME
        .parse()
        .map_err(|e| LoginError::Message(format!("URL de cookies inválida: {e}")))?;

    #[cfg(target_os = "macos")]
    let entries = {
        let cookies = window.cookies().map_err(|e| {
            LoginError::Message(format!("No se pudo leer la sesión de YouTube Music: {e}"))
        })?;
        cookies
            .into_iter()
            .map(|c| (c.name().to_string(), c.value().to_string()))
            .collect::<Vec<_>>()
    };
    #[cfg(not(target_os = "macos"))]
    let entries = {
        let cookies = window.cookies_for_url(cookie_url).map_err(|e| {
            LoginError::Message(format!("No se pudo leer la sesión de YouTube Music: {e}"))
        })?;
        cookies
            .into_iter()
            .map(|c| (c.name().to_string(), c.value().to_string()))
            .collect::<Vec<_>>()
    };

    let on_music_page = window
        .url()
        .ok()
        .and_then(|u| u.domain().map(|d| d == "music.youtube.com"))
        .unwrap_or(false);
    Ok(session_cookie_from_entries(&entries, on_music_page))
}

/// Flujo completo: abre la ventana de login, espera a que el usuario se
/// autentique (hasta 5 minutos) y devuelve la cookie de sesión como header.
/// Cerrar la ventana cancela el flujo.
pub async fn run_login_flow(app: tauri::AppHandle) -> Result<String, LoginError> {
    let window = build_login_window(&app)?;

    let login_url: url::Url = YOUTUBE_LOGIN_URL
        .parse()
        .map_err(|e| LoginError::Message(format!("URL de login inválida: {e}")))?;
    window
        .navigate(login_url)
        .map_err(|e| LoginError::Message(format!("No se pudo navegar al login de Google: {e}")))?;

    for _poll in 1..=LOGIN_POLL_SECONDS {
        if let Some(cookie) = harvest_session_cookie(&window)? {
            let _ = window.close();
            return Ok(cookie);
        }
        if app.get_webview_window(YOUTUBE_LOGIN_WINDOW).is_none() {
            // El usuario cerró la ventana: cancelación.
            return Err(LoginError::Cancelled);
        }
        tokio::time::sleep(Duration::from_secs(1)).await;
    }

    let _ = window.close();
    Err(LoginError::TimedOut)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn session_requiere_pagina_de_music() {
        let cookies = vec![
            ("SAPISID".to_string(), "abc".to_string()),
            ("__Secure-3PAPISID".to_string(), "def".to_string()),
        ];
        assert_eq!(session_cookie_from_entries(&cookies, false), None);
    }

    #[test]
    fn session_requiere_cookie_de_auth() {
        let cookies = vec![("SID".to_string(), "abc".to_string())];
        assert_eq!(session_cookie_from_entries(&cookies, true), None);
        assert_eq!(session_cookie_from_entries(&[], true), None);
    }

    #[test]
    fn session_serializa_cookies_como_header() {
        let cookies = vec![
            ("SAPISID".to_string(), "abc".to_string()),
            ("SID".to_string(), "xyz".to_string()),
        ];
        let header = session_cookie_from_entries(&cookies, true).expect("sesión válida");
        assert_eq!(header, "SAPISID=abc; SID=xyz");
    }

    #[test]
    fn session_acepta_cualquier_cookie_de_auth() {
        let cookies = vec![("__Secure-1PAPISID".to_string(), "abc".to_string())];
        assert!(session_cookie_from_entries(&cookies, true).is_some());
    }

    #[test]
    fn headers_block_mantiene_formato_del_motor() {
        let block = headers_block_from_cookie("SAPISID=abc; SID=xyz");
        assert!(block.starts_with("cookie: SAPISID=abc; SID=xyz\n"));
        assert!(block.to_lowercase().contains("x-goog-authuser: 0"));
    }
}
