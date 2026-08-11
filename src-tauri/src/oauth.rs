//! OAuth Desktop de Google para YouTube (port de `electron/youtube-oauth.js`).
//!
//! Navegador del sistema + Authorization Code/PKCE + callback loopback en
//! 127.0.0.1. El renderer nunca recibe tokens ni credenciales del publicador.

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};

use base64::Engine as _;
use rand::RngCore;
use serde_json::Value;
use sha2::{Digest, Sha256};
use tokio::sync::{oneshot, watch};

use crate::store::GoogleToken;

pub const AUTHORIZATION_ENDPOINT: &str = "https://accounts.google.com/o/oauth2/v2/auth";
pub const TOKEN_ENDPOINT: &str = "https://oauth2.googleapis.com/token";
pub const REVOKE_ENDPOINT: &str = "https://oauth2.googleapis.com/revoke";
pub const CHANNELS_ENDPOINT: &str = "https://www.googleapis.com/youtube/v3/channels";
pub const YOUTUBE_READONLY_SCOPE: &str = "https://www.googleapis.com/auth/youtube.readonly";

const REDIRECT_PATH: &str = "/oauth2/callback";

#[derive(Debug, Clone)]
pub enum OAuthError {
    /// AbortError (cancelación del usuario).
    Aborted,
    /// TimeoutError.
    TimedOut,
    /// Error normal con mensaje para el usuario.
    Message(String),
}

impl OAuthError {
    pub fn message(self) -> String {
        match self {
            OAuthError::Aborted => "Autorización cancelada.".to_string(),
            OAuthError::TimedOut => {
                "La autorización de Google agotó el tiempo de espera.".to_string()
            }
            OAuthError::Message(msg) => msg,
        }
    }
}

/// Configuración de cliente resuelta (env o archivo del publicador).
#[derive(Debug, Clone, PartialEq)]
pub struct OAuthConfig {
    pub client_id: String,
    pub client_secret: Option<String>,
    pub source: String,
}

/// Endpoints inyectables (los tests apuntan a servidores locales).
#[derive(Debug, Clone)]
pub struct OAuthEndpoints {
    pub authorization: String,
    pub token: String,
    pub revoke: String,
    pub channels: String,
}

impl Default for OAuthEndpoints {
    fn default() -> Self {
        Self {
            authorization: AUTHORIZATION_ENDPOINT.to_string(),
            token: TOKEN_ENDPOINT.to_string(),
            revoke: REVOKE_ENDPOINT.to_string(),
            channels: CHANNELS_ENDPOINT.to_string(),
        }
    }
}

/// `code_challenge = base64url(sha256(verifier))`, como `crypto` de Node.
pub fn code_challenge_for_verifier(verifier: &str) -> String {
    let digest = Sha256::digest(verifier.as_bytes());
    base64::engine::general_purpose::URL_SAFE_NO_PAD.encode(digest)
}

fn random_urlsafe(bytes: usize) -> String {
    let mut buf = vec![0u8; bytes];
    rand::rng().fill_bytes(&mut buf);
    base64::engine::general_purpose::URL_SAFE_NO_PAD.encode(buf)
}

/// Misma URL que `buildAuthorizationUrl` de Node.
pub fn build_authorization_url(
    client_id: &str,
    redirect_uri: &str,
    state: &str,
    code_challenge: &str,
) -> String {
    let mut url = url::Url::parse(AUTHORIZATION_ENDPOINT).expect("endpoint estático");
    {
        let mut pairs = url.query_pairs_mut();
        pairs.append_pair("client_id", client_id);
        pairs.append_pair("redirect_uri", redirect_uri);
        pairs.append_pair("response_type", "code");
        pairs.append_pair("scope", YOUTUBE_READONLY_SCOPE);
        pairs.append_pair("access_type", "offline");
        pairs.append_pair("prompt", "consent");
        pairs.append_pair("include_granted_scopes", "false");
        pairs.append_pair("state", state);
        pairs.append_pair("code_challenge", code_challenge);
        pairs.append_pair("code_challenge_method", "S256");
    }
    url.to_string()
}

/// Valida el callback de Google: origin+path, state, error, code.
pub fn read_authorization_response(
    callback_url: &str,
    redirect_uri: &str,
    state: &str,
) -> Result<String, OAuthError> {
    let actual = url::Url::parse(callback_url)
        .map_err(|_| OAuthError::Message("El callback de Google no coincide con el esperado.".into()))?;
    let expected = url::Url::parse(redirect_uri).expect("redirect_uri válido");
    if actual.origin() != expected.origin() || actual.path() != expected.path() {
        return Err(OAuthError::Message(
            "El callback de Google no coincide con el esperado.".into(),
        ));
    }
    let get = |key: &str| {
        actual
            .query_pairs()
            .find(|(k, _)| k == key)
            .map(|(_, v)| v.into_owned())
    };
    if get("state").as_deref() != Some(state) {
        return Err(OAuthError::Message(
            "El estado de seguridad de Google no coincide.".into(),
        ));
    }
    if let Some(oauth_error) = get("error") {
        if oauth_error == "access_denied" {
            return Err(OAuthError::Message("Cancelaste el acceso en Google.".into()));
        }
        return Err(OAuthError::Message(format!(
            "Google rechazó la autorización: {oauth_error}"
        )));
    }
    let code = get("code").ok_or_else(|| {
        OAuthError::Message("Google no devolvió un código de autorización.".into())
    })?;
    Ok(code)
}

/// Configuración del cliente: env primero, luego los archivos candidatos
/// (solo forma Desktop: `installed` o plano; un `web` client se rechaza).
pub fn resolve_client_config(
    env: &std::collections::HashMap<String, String>,
    candidate_files: &[PathBuf],
    read_file: impl Fn(&Path) -> std::io::Result<String>,
) -> Option<OAuthConfig> {
    let env_client_id = env
        .get("RELAY_GOOGLE_CLIENT_ID")
        .map(|v| v.trim().to_string())
        .unwrap_or_default();
    if !env_client_id.is_empty() {
        return Some(OAuthConfig {
            client_id: env_client_id,
            client_secret: env
                .get("RELAY_GOOGLE_CLIENT_SECRET")
                .map(|v| v.trim().to_string())
                .filter(|s| !s.is_empty()),
            source: "environment".to_string(),
        });
    }
    for file in candidate_files {
        let text = match read_file(file) {
            Ok(text) => text,
            Err(_) => continue,
        };
        let parsed: Value = match serde_json::from_str(&text) {
            Ok(v) => v,
            Err(_) => continue,
        };
        // A web client cannot use a dynamic loopback redirect. Accept only
        // the downloaded Desktop shape, or a deliberately flat config.
        let values = parsed
            .get("installed")
            .or_else(|| if parsed.get("web").is_some() { None } else { Some(&parsed) });
        let Some(values) = values else { continue };
        let client_id = values
            .get("client_id")
            .or_else(|| values.get("clientId"))
            .and_then(|v| v.as_str())
            .map(|s| s.trim().to_string())
            .unwrap_or_default();
        if client_id.is_empty() {
            continue;
        }
        return Some(OAuthConfig {
            client_id,
            client_secret: values
                .get("client_secret")
                .or_else(|| values.get("clientSecret"))
                .and_then(|v| v.as_str())
                .map(|s| s.trim().to_string())
                .filter(|s| !s.is_empty()),
            source: file.display().to_string(),
        });
    }
    None
}

/// Lee el payload JSON; mismo fallback de mensaje que `readJsonResponse`.
async fn read_json_response(
    response: reqwest::Response,
    fallback_message: &str,
) -> Result<Value, OAuthError> {
    let status = response.status();
    let payload: Value = response.json().await.unwrap_or(Value::Null);
    if !status.is_success() {
        let detail = payload
            .get("error_description")
            .or_else(|| payload.get("error"))
            .and_then(|v| v.as_str())
            .unwrap_or(fallback_message);
        return Err(OAuthError::Message(detail.to_string()));
    }
    Ok(payload)
}

#[derive(Clone)]
pub struct GoogleOAuth {
    pub client: reqwest::Client,
    pub endpoints: OAuthEndpoints,
}

impl GoogleOAuth {
    pub fn new() -> Self {
        Self {
            client: reqwest::Client::builder()
                .timeout(std::time::Duration::from_secs(30))
                .build()
                .expect("reqwest client"),
            endpoints: OAuthEndpoints::default(),
        }
    }

    pub async fn exchange_authorization_code(
        &self,
        client: &OAuthConfig,
        code: &str,
        code_verifier: &str,
        redirect_uri: &str,
        now: u64,
    ) -> Result<GoogleToken, OAuthError> {
        let mut params: Vec<(&str, String)> = vec![
            ("client_id", client.client_id.clone()),
            ("code", code.to_string()),
            ("code_verifier", code_verifier.to_string()),
            ("grant_type", "authorization_code".to_string()),
            ("redirect_uri", redirect_uri.to_string()),
        ];
        if let Some(secret) = &client.client_secret {
            params.push(("client_secret", secret.clone()));
        }
        let response = self
            .client
            .post(&self.endpoints.token)
            .form(&params)
            .send()
            .await
            .map_err(|e| OAuthError::Message(e.to_string()))?;
        let payload = read_json_response(response, "Google no pudo crear la sesión.").await?;
        Ok(token_from_payload(payload, None, now))
    }

    pub async fn refresh_access_token(
        &self,
        client: &OAuthConfig,
        refresh_token: &str,
        now: u64,
    ) -> Result<GoogleToken, OAuthError> {
        let mut params: Vec<(&str, String)> = vec![
            ("client_id", client.client_id.clone()),
            ("refresh_token", refresh_token.to_string()),
            ("grant_type", "refresh_token".to_string()),
        ];
        if let Some(secret) = &client.client_secret {
            params.push(("client_secret", secret.clone()));
        }
        let response = self
            .client
            .post(&self.endpoints.token)
            .form(&params)
            .send()
            .await
            .map_err(|e| OAuthError::Message(e.to_string()))?;
        let payload = read_json_response(response, "Google no pudo renovar la sesión.").await?;
        Ok(token_from_payload(payload, Some(refresh_token), now))
    }

    pub async fn revoke_token(&self, token: &str) -> Result<(), OAuthError> {
        let response = self
            .client
            .post(&self.endpoints.revoke)
            .form(&[("token", token)])
            .send()
            .await
            .map_err(|e| OAuthError::Message(e.to_string()))?;
        if response.status().is_success() {
            Ok(())
        } else {
            Err(OAuthError::Message(
                "Google no pudo revocar la sesión.".to_string(),
            ))
        }
    }

    /// Label de la cuenta ("YouTube rechazó la verificación: ...").
    pub async fn fetch_account_label(&self, access_token: &str) -> Result<Option<String>, OAuthError> {
        let url = format!(
            "{}?part=snippet&mine=true&maxResults=1",
            self.endpoints.channels
        );
        let response = self
            .client
            .get(url)
            .bearer_auth(access_token)
            .send()
            .await
            .map_err(|e| OAuthError::Message(e.to_string()))?;
        let status = response.status();
        let payload: Value = response.json().await.unwrap_or(Value::Null);
        if !status.is_success() {
            let detail = payload
                .get("error")
                .and_then(|e| e.get("message"))
                .and_then(|m| m.as_str())
                .unwrap_or(
                    "YouTube no pudo verificar el acceso. Comprobá que YouTube Data API esté habilitada.",
                );
            return Err(OAuthError::Message(format!(
                "YouTube rechazó la verificación: {detail}"
            )));
        }
        Ok(payload
            .get("items")
            .and_then(|items| items.as_array())
            .and_then(|items| items.first())
            .and_then(|item| item.get("snippet"))
            .and_then(|s| s.get("title"))
            .and_then(|t| t.as_str())
            .map(|s| s.to_string()))
    }

    /// Flujo Desktop completo: loopback en 127.0.0.1:<puerto>, navegador
    /// del sistema, PKCE S256, exchange. `cancel` es un watch cuyo sender
    /// vive en el estado de la app (`ytmusic:oauth-cancel`).
    #[allow(clippy::too_many_arguments)]
    pub async fn start_desktop_authorization(
        &self,
        client: &OAuthConfig,
        open_external: impl Fn(String) + Send + 'static,
        timeout_ms: u64,
        mut cancel: watch::Receiver<bool>,
        now: u64,
    ) -> Result<GoogleToken, OAuthError> {
        if client.client_id.is_empty() {
            return Err(OAuthError::Message(
                "Esta versión de Relay no tiene configurado Google OAuth.".into(),
            ));
        }
        let code_verifier = random_urlsafe(64); // Node: 64 bytes b64url
        let state = random_urlsafe(32); // Node: 32 bytes b64url

        let server = tiny_http::Server::http("127.0.0.1:0")
            .map_err(|e| OAuthError::Message(e.to_string()))?;
        let port = match server.server_addr() {
            tiny_http::ListenAddr::IP(addr) => addr.port(),
        };
        let redirect_uri = format!("http://127.0.0.1:{port}{REDIRECT_PATH}");
        let authorization_url = build_authorization_url(
            &client.client_id,
            &redirect_uri,
            &state,
            &code_challenge_for_verifier(&code_verifier),
        );

        let (result_tx, result_rx) = oneshot::channel::<Result<String, OAuthError>>();
        let shared = Arc::new(ServerShared {
            settled: AtomicBool::new(false),
            tx: Mutex::new(Some(result_tx)),
        });
        let server = Arc::new(server);
        {
            let server = server.clone();
            let shared = shared.clone();
            let state_owned = state.clone();
            std::thread::spawn(move || {
                while let Ok(request) = server.recv() {
                    handle_callback_request(request, port, &shared, &state_owned);
                }
            });
        }

        open_external(authorization_url);

        // Espera el callback; el exchange corre dentro del select para que
        // cancel/timeout puedan abortarlo (drop del future cierra el request).
        let exchange = async {
            let code = result_rx
                .await
                .map_err(|_| OAuthError::Aborted)?
                .map_err(|e| e)?;
            self.exchange_authorization_code(client, &code, &code_verifier, &redirect_uri, now)
                .await
        };

        let cancel_waiter = async {
            loop {
                if cancel.changed().await.is_err() {
                    // Sender dropeado (app cerrada): no cancelar.
                    std::future::pending::<()>().await;
                } else if *cancel.borrow() {
                    break;
                }
            }
        };

        let timeout = async {
            if timeout_ms > 0 {
                tokio::time::sleep(std::time::Duration::from_millis(timeout_ms)).await;
            } else {
                std::future::pending::<()>().await;
            }
        };

        let result = tokio::select! {
            res = exchange => res,
            _ = cancel_waiter => Err(OAuthError::Aborted),
            _ = timeout => Err(OAuthError::TimedOut),
        };

        // Cierra el server loopback (unblock hace retornar a recv()).
        server.unblock();
        Ok(result?)
    }
}

/// `expires_at = now + expires_in * 1000`; refresh conserva el refresh
/// durable cuando Google solo rota el access token.
fn token_from_payload(payload: Value, durable_refresh: Option<&str>, now: u64) -> GoogleToken {
    let get_str = |key: &str| payload.get(key).and_then(|v| v.as_str()).map(|s| s.to_string());
    let expires_in: u64 = payload
        .get("expires_in")
        .and_then(|v| v.as_u64())
        .unwrap_or(0);
    GoogleToken {
        access_token: get_str("access_token").unwrap_or_default(),
        refresh_token: get_str("refresh_token").or_else(|| durable_refresh.map(|s| s.to_string())),
        expires_at: now + expires_in * 1000,
        token_type: get_str("token_type"),
        scope: get_str("scope"),
        id_token: get_str("id_token"),
        provider: None,
        account_label: None,
    }
}

struct ServerShared {
    settled: AtomicBool,
    tx: Mutex<Option<oneshot::Sender<Result<String, OAuthError>>>>,
}

/// Página del navegador tras el callback (mismo HTML que Node).
fn browser_result_page(ok: bool, message: &str) -> String {
    let color = if ok { "#c9f73f" } else { "#ff7a83" };
    format!(
        "<!doctype html><html lang=\"es\"><head><meta charset=\"utf-8\">\n\
<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n\
<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">\n\
<title>Relay</title><style>\n\
body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#0b0b0d;color:#f5f5f2;font:16px system-ui,sans-serif}}\n\
main{{max-width:34rem;padding:3rem;text-align:center}}i{{display:inline-block;width:.75rem;height:.75rem;border-radius:50%;background:{color};box-shadow:0 0 1.5rem {color}}}\n\
h1{{margin:1.25rem 0 .6rem;font-size:1.8rem}}p{{margin:0;color:#a8a8a4;line-height:1.6}}</style></head>\n\
<body><main><i></i><h1>{}</h1><p>{}</p></main></body></html>",
        if ok { "Autorización recibida" } else { "No se pudo conectar" },
        message
    )
}

fn respond(request: tiny_http::Request, status: u16, content_type: &str, body: String) {
    let header = tiny_http::Header::from_bytes(
        b"Content-Type".as_slice(),
        content_type.as_bytes(),
    )
    .expect("header válido");
    let response = tiny_http::Response::from_string(body)
        .with_status_code(status)
        .with_header(header);
    let _ = request.respond(response);
}

fn handle_callback_request(
    request: tiny_http::Request,
    port: u16,
    shared: &Arc<ServerShared>,
    expected_state: &str,
) {
    if shared.settled.load(Ordering::SeqCst) {
        respond(
            request,
            410,
            "text/plain; charset=utf-8",
            "Esta autorización ya terminó.".to_string(),
        );
        return;
    }
    let callback_url = format!("http://127.0.0.1:{port}{}", request.url());
    let parsed = url::Url::parse(&callback_url);
    let parsed = match parsed {
        Ok(p) => p,
        Err(_) => {
            respond(request, 400, "text/plain; charset=utf-8", "Solicitud inválida.".to_string());
            return;
        }
    };
    // An unrelated process must not be able to terminate the pending flow.
    // Only a callback carrying our unguessable state may settle it.
    if parsed.path() != REDIRECT_PATH {
        respond(request, 404, "text/plain; charset=utf-8", "Ruta no encontrada.".to_string());
        return;
    }
    let state = parsed
        .query_pairs()
        .find(|(k, _)| k == "state")
        .map(|(_, v)| v.into_owned());
    if state.as_deref() != Some(expected_state) {
        respond(request, 400, "text/plain; charset=utf-8", "Estado de seguridad inválido.".to_string());
        return;
    }
    match read_authorization_response(&callback_url, &format!("http://127.0.0.1:{port}{REDIRECT_PATH}"), expected_state) {
        Ok(code) => {
            shared.settled.store(true, Ordering::SeqCst);
            respond(
                request,
                200,
                "text/html; charset=utf-8",
                browser_result_page(true, "Relay está verificando el acceso. Ya puedes volver a la app."),
            );
            if let Some(tx) = shared.tx.lock().unwrap().take() {
                let _ = tx.send(Ok(code));
            }
        }
        Err(error) => {
            shared.settled.store(true, Ordering::SeqCst);
            respond(
                request,
                400,
                "text/html; charset=utf-8",
                browser_result_page(false, "Vuelve a Relay para intentarlo otra vez."),
            );
            if let Some(tx) = shared.tx.lock().unwrap().take() {
                let _ = tx.send(Err(error));
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    fn test_oauth(endpoints: OAuthEndpoints) -> GoogleOAuth {
        GoogleOAuth {
            client: reqwest::Client::new(),
            endpoints,
        }
    }

    /// Servidor de token local: responde JSON de éxito y registra el body.
    /// Devuelve el puerto (el thread conserva el server hasta el fin del test).
    fn spawn_token_server() -> (u16, Arc<Mutex<Vec<String>>>) {
        spawn_token_server_with(
            r#"{"access_token":"official-access","refresh_token":"official-refresh","expires_in":3600,"token_type":"Bearer"}"#,
        )
    }

    fn spawn_token_server_with(json: &'static str) -> (u16, Arc<Mutex<Vec<String>>>) {
        let server = tiny_http::Server::http("127.0.0.1:0").unwrap();
        let port = match server.server_addr() {
            tiny_http::ListenAddr::IP(a) => a.port(),
        };
        let bodies = Arc::new(Mutex::new(Vec::<String>::new()));
        let bodies_2 = bodies.clone();
        std::thread::spawn(move || {
            while let Ok(mut request) = server.recv() {
                let mut body = String::new();
                let mut reader = request.as_reader();
                let _ = std::io::Read::read_to_string(&mut reader, &mut body);
                bodies_2.lock().unwrap().push(body);
                let response = tiny_http::Response::from_string(json)
                    .with_status_code(200)
                    .with_header(
                        tiny_http::Header::from_bytes(b"Content-Type", b"application/json").unwrap(),
                    );
                let _ = request.respond(response);
            }
        });
        (port, bodies)
    }

    fn spawn_endpoints() -> (OAuthEndpoints, u16, Arc<Mutex<Vec<String>>>) {
        let (port, bodies) = spawn_token_server();
        let base = format!("http://127.0.0.1:{port}");
        let endpoints = OAuthEndpoints {
            authorization: AUTHORIZATION_ENDPOINT.to_string(),
            token: format!("{base}/token"),
            revoke: format!("{base}/revoke"),
            channels: format!("{base}/channels"),
        };
        (endpoints, port, bodies)
    }

    #[test]
    fn pkce_challenge_known_vector() {
        // Mismo vector que el test de Node.
        let verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk";
        assert_eq!(
            code_challenge_for_verifier(verifier),
            "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
        );
    }

    #[test]
    fn authorization_url_uses_pkce_and_readonly_scope() {
        let url = url::Url::parse(&build_authorization_url(
            "relay.apps.googleusercontent.com",
            "http://127.0.0.1:43191/oauth2/callback",
            "state-123",
            &code_challenge_for_verifier("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"),
        ))
        .unwrap();
        let get = |key: &str| {
            url.query_pairs()
                .find(|(k, _)| k == key)
                .map(|(_, v)| v.into_owned())
                .unwrap()
        };
        assert_eq!(url.origin().ascii_serialization(), "https://accounts.google.com");
        assert_eq!(url.path(), "/o/oauth2/v2/auth");
        assert_eq!(get("response_type"), "code");
        assert_eq!(get("scope"), YOUTUBE_READONLY_SCOPE);
        assert_eq!(get("access_type"), "offline");
        assert_eq!(get("code_challenge_method"), "S256");
        assert_eq!(get("state"), "state-123");
        assert_eq!(get("redirect_uri"), "http://127.0.0.1:43191/oauth2/callback");
    }

    #[test]
    fn client_config_accepts_desktop_json_and_rejects_web() {
        let env = HashMap::new();
        let files = vec![PathBuf::from("missing.json"), PathBuf::from("google-oauth-client.json")];
        let config = resolve_client_config(&env, &files, |file| {
            if file.ends_with("missing.json") {
                Err(std::io::Error::new(std::io::ErrorKind::NotFound, "missing"))
            } else {
                Ok(r#"{"installed":{"client_id":"relay-desktop.apps.googleusercontent.com","client_secret":"desktop-secret"}}"#.to_string())
            }
        });
        assert_eq!(
            config,
            Some(OAuthConfig {
                client_id: "relay-desktop.apps.googleusercontent.com".to_string(),
                client_secret: Some("desktop-secret".to_string()),
                source: "google-oauth-client.json".to_string(),
            })
        );

        let web = resolve_client_config(&env, &[PathBuf::from("web-client.json")], |_| {
            Ok(r#"{"web":{"client_id":"wrong-client.apps.googleusercontent.com","client_secret":"web-secret"}}"#.to_string())
        });
        assert_eq!(web, None);

        let env_cfg = resolve_client_config(
            &HashMap::from([
                ("RELAY_GOOGLE_CLIENT_ID".to_string(), "env-client".to_string()),
                ("RELAY_GOOGLE_CLIENT_SECRET".to_string(), " env-secret ".to_string()),
            ]),
            &[],
            |_| unreachable!(),
        );
        assert_eq!(
            env_cfg,
            Some(OAuthConfig {
                client_id: "env-client".to_string(),
                client_secret: Some("env-secret".to_string()),
                source: "environment".to_string(),
            })
        );
    }

    #[tokio::test]
    async fn desktop_flow_opens_browser_and_completes_through_loopback() {
        let (endpoints, _port, bodies) = spawn_endpoints();
        let oauth = test_oauth(endpoints);
        let (cancel_tx, cancel_rx) = watch::channel(false);

        let opened_url: Arc<Mutex<Option<url::Url>>> = Arc::new(Mutex::new(None));
        let token = oauth
            .start_desktop_authorization(
                &OAuthConfig {
                    client_id: "desktop-client".into(),
                    client_secret: None,
                    source: "test".into(),
                },
                {
                    let opened_url = opened_url.clone();
                    move |authorization_url| {
                        let url = url::Url::parse(&authorization_url).unwrap();
                        let mut callback = url::Url::parse(url.query_pairs().find(|(k, _)| k == "redirect_uri").unwrap().1.into_owned().as_str()).unwrap();
                        callback.query_pairs_mut().append_pair("code", "returned-code");
                        callback.query_pairs_mut().append_pair("state", &url.query_pairs().find(|(k, _)| k == "state").unwrap().1.into_owned());
                        *opened_url.lock().unwrap() = Some(url);
                        let _ = std::thread::spawn(move || {
                            let _ = reqwest::blocking::get(callback.to_string()).unwrap();
                        })
                        .join();
                    }
                },
                2000,
                cancel_rx,
                0,
            )
            .await
            .unwrap();

        assert_eq!(opened_url.lock().unwrap().as_ref().unwrap().host_str(), Some("accounts.google.com"));
        assert_eq!(token.access_token, "official-access");
        assert_eq!(token.refresh_token.as_deref(), Some("official-refresh"));
        // El exchange mandó el code y el verifier.
        let body = bodies.lock().unwrap().first().unwrap().clone();
        assert!(body.contains("code=returned-code"));
        assert!(body.contains("code_verifier="));
        assert!(body.contains("grant_type=authorization_code"));
        drop(cancel_tx);
    }

    #[tokio::test]
    async fn loopback_ignores_unrelated_requests_before_callback() {
        let (endpoints, _server, _bodies) = spawn_endpoints();
        let oauth = test_oauth(endpoints);
        let (_cancel_tx, cancel_rx) = watch::channel(false);

        let statuses = Arc::new(Mutex::new(Vec::<u16>::new()));
        let statuses_2 = statuses.clone();
        let token = oauth
            .start_desktop_authorization(
                &OAuthConfig {
                    client_id: "desktop-client".into(),
                    client_secret: None,
                    source: "test".into(),
                },
                move |authorization_url| {
                    let url = url::Url::parse(&authorization_url).unwrap();
                    let mut callback = url::Url::parse(url.query_pairs().find(|(k, _)| k == "redirect_uri").unwrap().1.into_owned().as_str()).unwrap();
                    let state = url.query_pairs().find(|(k, _)| k == "state").unwrap().1.into_owned();
                    let status = |u: url::Url| {
                        let resp = reqwest::blocking::get(u.to_string()).unwrap();
                        resp.status().as_u16()
                    };
                    let mut statuses = statuses_2.lock().unwrap();
                    statuses.push(std::thread::spawn({
                        let url = callback.join("favicon.ico").unwrap();
                        move || status(url)
                    }).join().unwrap());
                    callback.query_pairs_mut().append_pair("code", "returned-code");
                    callback.query_pairs_mut().append_pair("state", &state);
                    statuses.push(std::thread::spawn({
                        let url = callback.clone();
                        move || status(url)
                    }).join().unwrap());
                },
                2000,
                cancel_rx,
                0,
            )
            .await
            .unwrap();

        assert_eq!(token.access_token, "official-access");
        let statuses = statuses.lock().unwrap();
        assert_eq!(statuses[0], 404);
        assert_eq!(statuses[1], 200);
    }

    #[tokio::test]
    async fn cancel_aborts_the_flow() {
        let (endpoints, _server, _bodies) = spawn_endpoints();
        let oauth = test_oauth(endpoints);
        let (cancel_tx, cancel_rx) = watch::channel(false);

        let handle = tokio::spawn(async move {
            oauth
                .start_desktop_authorization(
                    &OAuthConfig {
                        client_id: "desktop-client".into(),
                        client_secret: None,
                        source: "test".into(),
                    },
                    |_| {
                        // Sin callback: el flujo queda esperando.
                    },
                    2000,
                    cancel_rx,
                    0,
                )
                .await
        });

        tokio::time::sleep(std::time::Duration::from_millis(100)).await;
        cancel_tx.send(true).unwrap();
        let err = handle.await.unwrap().unwrap_err();
        assert!(matches!(err, OAuthError::Aborted));
    }

    #[tokio::test]
    async fn timeout_covers_a_stalled_exchange() {
        let (endpoints, _server, _bodies) = spawn_endpoints();
        let oauth = test_oauth(endpoints);
        let (_cancel_tx, cancel_rx) = watch::channel(false);

        let err = oauth
            .start_desktop_authorization(
                &OAuthConfig {
                    client_id: "desktop-client".into(),
                    client_secret: None,
                    source: "test".into(),
                },
                |_| {
                    // Sin callback: timeout debe cubrir el flujo entero.
                },
                50,
                cancel_rx,
                0,
            )
            .await
            .unwrap_err();
        assert!(matches!(err, OAuthError::TimedOut));
    }

    #[tokio::test]
    async fn refresh_keeps_durable_refresh_token() {
        // Google solo rota el access token: la respuesta NO trae refresh_token.
        let (port, _bodies) = spawn_token_server_with(
            r#"{"access_token":"access-2","expires_in":1800,"token_type":"Bearer"}"#,
        );
        let endpoints = OAuthEndpoints {
            authorization: AUTHORIZATION_ENDPOINT.to_string(),
            token: format!("http://127.0.0.1:{port}/token"),
            revoke: format!("http://127.0.0.1:{port}/revoke"),
            channels: format!("http://127.0.0.1:{port}/channels"),
        };
        let oauth = test_oauth(endpoints);
        let token = oauth
            .refresh_access_token(
                &OAuthConfig {
                    client_id: "desktop-client".into(),
                    client_secret: None,
                    source: "test".into(),
                },
                "durable-refresh",
                2_000_000,
            )
            .await
            .unwrap();
        assert_eq!(token.refresh_token.as_deref(), Some("durable-refresh"));
        assert_eq!(token.access_token, "access-2");
        assert_eq!(token.expires_at, 2_000_000 + 1800 * 1000);
    }

    #[tokio::test]
    async fn exchange_normalizes_expiry_and_omits_secret_when_absent() {
        let (endpoints, _port, bodies) = spawn_endpoints();
        let oauth = test_oauth(endpoints);
        let token = oauth
            .exchange_authorization_code(
                &OAuthConfig {
                    client_id: "desktop-client".into(),
                    client_secret: None,
                    source: "test".into(),
                },
                "authorization-code",
                "pkce-verifier",
                "http://127.0.0.1:43191/oauth2/callback",
                1_000_000,
            )
            .await
            .unwrap();
        let body = bodies.lock().unwrap().first().unwrap().clone();
        assert!(body.contains("code=authorization-code"));
        assert!(body.contains("code_verifier=pkce-verifier"));
        assert!(!body.contains("client_secret"));
        assert_eq!(token.expires_at, 1_000_000 + 3600 * 1000);
        assert_eq!(token.refresh_token.as_deref(), Some("official-refresh"));
    }

    #[test]
    fn loopback_callback_accepts_only_expected_path_and_state() {
        let expected_redirect = "http://127.0.0.1:43191/oauth2/callback";
        assert_eq!(
            read_authorization_response(
                "http://127.0.0.1:43191/oauth2/callback?code=google-code&state=trusted-state",
                expected_redirect,
                "trusted-state"
            )
            .unwrap(),
            "google-code"
        );
        let err = read_authorization_response(
            "http://127.0.0.1:43191/oauth2/callback?code=stolen&state=wrong-state",
            expected_redirect,
            "trusted-state",
        )
        .unwrap_err();
        assert!(err.message().contains("estado de seguridad"));
        let err = read_authorization_response(
            "http://127.0.0.1:43191/other?code=google-code&state=trusted-state",
            expected_redirect,
            "trusted-state",
        )
        .unwrap_err();
        assert!(err.message().contains("callback"));
    }
}
