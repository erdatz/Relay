//! Snapshot de entorno para `env:check` (port de `envSnapshot`/
//! `rendererEnvSnapshot` de `electron/main.js`). A diferencia de Node
//! (parser YAML a mano), acá se usa serde_yaml: Python sigue siendo la
//! fuente de verdad para el motor, pero el shell ya no duplica el parseo
//! con reglas propias.

use std::path::{Path, PathBuf};

use serde::Serialize;
use serde_json::Value as JsonValue;
use serde_yaml::Value as YamlValue;

use crate::notfound;
use crate::oauth::{self, OAuthConfig};
use crate::tidal;

/// Misma forma que el objeto que devolvía `envSnapshot()` de main.js.
#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct EnvSnapshot {
    pub python_ok: bool,
    pub python_path: String,
    pub config_path: String,
    pub spotify_ok: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub spotify_username: Option<String>,
    pub spotify_token: bool,
    pub spotify_source: bool,
    pub spotify_target: bool,
    pub tidal_source: bool,
    pub tidal_target: bool,
    pub tidal_session: bool,
    pub ytmusic_ok: bool,
    pub ytmusic_mode: Option<String>,
    pub ytmusic_oauth_configured: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub ytmusic_needs_reconnect: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub ytmusic_error: Option<String>,
    pub project_root: String,
    pub not_found_file: Option<String>,
}

pub struct EnvContext {
    pub project_root: PathBuf,
    pub session_dir: PathBuf,
    pub config_path: PathBuf,
    pub resources_dir: PathBuf,
}

impl EnvContext {
    pub fn new(project_root: PathBuf, session_dir: PathBuf, resources_dir: PathBuf) -> Self {
        let config_path = project_root.join("config.yml");
        Self {
            project_root,
            session_dir,
            config_path,
            resources_dir,
        }
    }
}

fn as_str(map: &serde_yaml::Mapping, key: &str) -> Option<String> {
    map.get(key)
        .and_then(|v| v.as_str())
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
}

fn yt_placeholders(client_id: &str, client_secret: &str) -> bool {
    client_id == "your_client_id" || client_secret == "your_client_secret"
}

/// Lee config.yml y arma el snapshot básico (sin verificación de token:
/// `official_yt_ok` y el estado del runner los rellena el caller).
#[allow(clippy::too_many_arguments)]
pub fn env_snapshot(
    ctx: &EnvContext,
    oauth_config: Option<&OAuthConfig>,
    sessions: &tidal::SessionChecks,
    not_found: Option<PathBuf>,
    official_yt_ok: bool,
    python_ok: bool,
    python_path: String,
) -> EnvSnapshot {
    let config_text = std::fs::read_to_string(&ctx.config_path).ok();
    let parsed: Option<YamlValue> = config_text
        .as_deref()
        .and_then(|text| serde_yaml::from_str(text).ok());
    let map = parsed
        .as_ref()
        .and_then(|v| v.as_mapping());

    let spotify = map.and_then(|m| m.get("spotify")).and_then(|v| v.as_mapping());
    let (spotify_client_id, spotify_client_secret) = match spotify {
        Some(m) => (
            as_str(m, "client_id").unwrap_or_default(),
            as_str(m, "client_secret").unwrap_or_default(),
        ),
        None => (String::new(), String::new()),
    };
    let spotify_username = spotify.and_then(|m| as_str(m, "username"));
    let spotify_ok = !spotify_client_id.is_empty()
        && !spotify_client_secret.is_empty()
        && !yt_placeholders(&spotify_client_id, &spotify_client_secret)
        && spotify_username.as_deref() != Some(crate::spotify_config::PLACEHOLDER_USERNAME);
    let spotify_username = spotify_username.filter(|u| u != crate::spotify_config::PLACEHOLDER_USERNAME);

    // YouTube: la sesión oficial vive cifrada en el keyring; los archivos
    // de ytmusicapi se conservan como compatibilidad avanzada.
    let ytmusic = map.and_then(|m| m.get("ytmusic")).and_then(|v| v.as_mapping());
    let yt_headers = ytmusic
        .and_then(|m| as_str(m, "headers_file"))
        .unwrap_or_else(|| ".ytmusic_headers.json".to_string());
    let yt_client_id = ytmusic
        .and_then(|m| as_str(m, "client_id"))
        .unwrap_or_default();
    let yt_client_secret = ytmusic
        .and_then(|m| as_str(m, "client_secret"))
        .unwrap_or_default();
    let yt_creds = !yt_client_id.is_empty()
        && !yt_client_secret.is_empty()
        && !yt_placeholders(&yt_client_id, &yt_client_secret);

    // El backend resuelve Path(headers_file) directo (acepta rutas
    // absolutas) y detecta OAuth por el basename (auth.py: "oauth.json"
    // in path.name).
    let yt_path = PathBuf::from(&yt_headers);
    let yt_absolute = if yt_path.is_absolute() {
        yt_path.clone()
    } else {
        ctx.project_root.join(&yt_path)
    };
    let yt_is_oauth = yt_path
        .file_name()
        .map(|n| n.to_string_lossy().contains("oauth.json"))
        .unwrap_or(false);
    let legacy_yt_ok = yt_absolute.is_file() && (!yt_is_oauth || yt_creds);

    let ytmusic_mode = if official_yt_ok {
        Some("official".to_string())
    } else if legacy_yt_ok {
        Some("legacy".to_string())
    } else {
        None
    };

    EnvSnapshot {
        python_ok,
        python_path,
        config_path: ctx.config_path.display().to_string(),
        spotify_ok,
        spotify_username,
        spotify_token: sessions.spotify_token,
        spotify_source: sessions.spotify_source,
        spotify_target: sessions.spotify_target,
        tidal_source: sessions.tidal_source,
        tidal_target: sessions.tidal_target,
        tidal_session: sessions.tidal_session,
        ytmusic_ok: official_yt_ok || legacy_yt_ok,
        ytmusic_mode,
        ytmusic_oauth_configured: oauth_config.is_some(),
        ytmusic_needs_reconnect: None,
        ytmusic_error: None,
        project_root: ctx.project_root.display().to_string(),
        not_found_file: not_found.map(|p| p.display().to_string()),
    }
}

/// Diagnóstico `--env`: claves por sección (sin valores), como
/// `configKeys()` de main.js.
pub fn config_keys(ctx: &EnvContext) -> Option<JsonValue> {
    let text = std::fs::read_to_string(&ctx.config_path).ok()?;
    let parsed: YamlValue = serde_yaml::from_str(&text).ok()?;
    let map = parsed.as_mapping()?;
    let mut out = serde_json::Map::new();
    for (k, v) in map {
        let key = k.as_str()?.to_string();
        if let Some(section) = v.as_mapping() {
            let keys: Vec<String> = section.keys().filter_map(|k| k.as_str().map(str::to_string)).collect();
            out.insert(key, JsonValue::Array(keys.into_iter().map(JsonValue::String).collect()));
        } else if let Some(s) = v.as_str() {
            out.insert(key, JsonValue::String(s.to_string()));
        } else if let Some(n) = v.as_i64() {
            out.insert(key, JsonValue::String(n.to_string()));
        } else if let Some(b) = v.as_bool() {
            out.insert(key, JsonValue::String(b.to_string()));
        }
    }
    Some(JsonValue::Object(out))
}

/// Chequeo de sesiones sobre {project_root, session_dir} (mismo io que
/// main.js: el archivo existe si está en cualquiera de los dos lados).
pub fn session_checks(ctx: &EnvContext) -> tidal::SessionChecks {
    let exists = |name: &str| {
        ctx.project_root.join(name).is_file() || ctx.session_dir.join(name).is_file()
    };
    let mut dir_entries: Vec<String> = Vec::new();
    for dir in [&ctx.project_root, &ctx.session_dir] {
        if let Ok(entries) = std::fs::read_dir(dir) {
            for entry in entries.flatten() {
                dir_entries.push(entry.file_name().to_string_lossy().into_owned());
            }
        }
    }
    tidal::check_sessions(exists, &dir_entries)
}

/// El cliente OAuth de Google si está configurado (env, raíz del proyecto
/// o recursos del bundle — mismo orden que main.js).
pub fn google_oauth_config(project_root: &Path, resources_dir: &Path) -> Option<OAuthConfig> {
    let env = std::env::vars().collect::<std::collections::HashMap<_, _>>();
    let candidates = vec![
        project_root.join("google-oauth-client.json"),
        resources_dir.join("google-oauth-client.json"),
    ];
    oauth::resolve_client_config(&env, &candidates, |p| std::fs::read_to_string(p))
}

pub fn latest_not_found(project_root: &Path) -> Option<PathBuf> {
    notfound::latest_not_found_file(project_root)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn write_config(dir: &Path, text: &str) -> EnvContext {
        fs::create_dir_all(dir).unwrap();
        fs::create_dir_all(dir.join("sessions")).unwrap();
        fs::write(dir.join("config.yml"), text).unwrap();
        EnvContext::new(dir.to_path_buf(), dir.join("sessions"), dir.to_path_buf())
    }

    #[test]
    fn spotify_ok_requires_real_credentials() {
        let dir = tempfile::tempdir().unwrap();
        let ctx = write_config(
            dir.path(),
            "spotify:\n  client_id: your_client_id\n  client_secret: real-secret\n",
        );
        let snap = env_snapshot(&ctx, None, &tidal::SessionChecks::default(), None, false, true, "py".into());
        assert!(!snap.spotify_ok, "los placeholders no cuentan");

        let ctx = write_config(
            dir.path(),
            "spotify:\n  client_id: abc123\n  client_secret: def456\n",
        );
        let snap = env_snapshot(&ctx, None, &tidal::SessionChecks::default(), None, false, true, "py".into());
        assert!(snap.spotify_ok);
    }

    #[test]
    fn spotify_ok_requires_real_username() {
        let dir = tempfile::tempdir().unwrap();
        let ctx = write_config(
            dir.path(),
            "spotify:\n  client_id: abc123\n  client_secret: def456\n  username: your_spotify_username\n",
        );
        let snap = env_snapshot(&ctx, None, &tidal::SessionChecks::default(), None, false, true, "py".into());
        assert!(!snap.spotify_ok, "el username de ejemplo invalida la config");
        assert_eq!(snap.spotify_username, None);
    }

    #[test]
    fn ytmusic_mode_legacy_with_headers_file() {
        let dir = tempfile::tempdir().unwrap();
        let ctx = write_config(
            dir.path(),
            "ytmusic:\n  headers_file: .ytmusic_headers.json\n",
        );
        fs::write(dir.path().join(".ytmusic_headers.json"), "{}").unwrap();
        let snap = env_snapshot(&ctx, None, &tidal::SessionChecks::default(), None, false, true, "py".into());
        assert_eq!(snap.ytmusic_mode.as_deref(), Some("legacy"));
        assert!(snap.ytmusic_ok);
    }

    #[test]
    fn ytmusic_oauth_detected_by_filename() {
        let dir = tempfile::tempdir().unwrap();
        // headers_file con basename oauth.json exige credenciales reales.
        let ctx = write_config(
            dir.path(),
            "ytmusic:\n  headers_file: oauth.json\n  client_id: cid\n  client_secret: csec\n",
        );
        fs::write(dir.path().join("oauth.json"), "{}").unwrap();
        let snap = env_snapshot(&ctx, None, &tidal::SessionChecks::default(), None, false, true, "py".into());
        assert_eq!(snap.ytmusic_mode.as_deref(), Some("legacy"));

        let ctx = write_config(
            dir.path(),
            "ytmusic:\n  headers_file: oauth.json\n",
        );
        let snap = env_snapshot(&ctx, None, &tidal::SessionChecks::default(), None, false, true, "py".into());
        assert_eq!(snap.ytmusic_mode, None);
    }

    #[test]
    fn config_keys_maps_sections_to_keys() {
        let dir = tempfile::tempdir().unwrap();
        let ctx = write_config(
            dir.path(),
            "spotify:\n  client_id: x\n  client_secret: y\nmax_concurrency: 4\n",
        );
        let keys = config_keys(&ctx).unwrap();
        assert_eq!(
            keys["spotify"],
            JsonValue::Array(vec![
                JsonValue::String("client_id".into()),
                JsonValue::String("client_secret".into())
            ])
        );
        assert_eq!(keys["max_concurrency"], JsonValue::String("4".into()));
    }

    #[test]
    fn session_checks_look_in_both_dirs() {
        let dir = tempfile::tempdir().unwrap();
        let ctx = write_config(dir.path(), "");
        fs::write(ctx.session_dir.join(".session_source.yml"), "a: 1").unwrap();
        fs::write(ctx.project_root.join(".cache-usuario"), "x").unwrap();
        let checks = session_checks(&ctx);
        assert!(checks.tidal_source);
        assert!(checks.spotify_token);
        assert!(!checks.tidal_target);
    }
}
