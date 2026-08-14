//! Contrato puro del flujo Tidal → Tidal (port de `electron/tt-copy.js`).
//!
//! - sentinel de favoritos (misma string que el servicio backend),
//! - archivo de sesión por cuenta (REQ-107),
//! - args del CLI `--tidal-copy-playlist` (REQ-001),
//! - chequeo per-account del entorno (REQ-107/D8).

use serde::Serialize;

/// La misma string que usa el servicio backend (FAVORITES_SENTINEL).
pub const FAVORITES_SENTINEL: &str = "Favorites / Tracks";

/// Archivos de sesión por cuenta.
pub const SESSION_SOURCE: &str = ".session_source.yml";
pub const SESSION_TARGET: &str = ".session_target.yml";
pub const SESSION_TIDAL: &str = ".session.yml";

/// Cuenta -> archivo de sesión real que usa el CLI (REQ-107/D8):
/// sin cuenta (flujos st/yt) -> `.session.yml`; copy -> source/target.
pub fn session_file_for_account(account: Option<&str>) -> &'static str {
    match account {
        Some("source") => SESSION_SOURCE,
        Some("target") => SESSION_TARGET,
        _ => SESSION_TIDAL,
    }
}

/// Args exactos de la copia entre cuentas (REQ-001): el SOURCE puede
/// ser el sentinel de favoritos o una playlist nombrada; el nombre de
/// destino es opcional (default = nombre de origen en el CLI).
pub fn build_tidal_copy_args(source: &str, target_name: Option<&str>) -> Vec<String> {
    let mut args = vec![
        "--tidal-copy-playlist".to_string(),
        source.to_string(),
    ];
    if let Some(name) = target_name {
        let trimmed = name.trim();
        if !trimmed.is_empty() {
            args.push("--tidal-copy-target-name".to_string());
            args.push(trimmed.to_string());
        }
    }
    args.push("--tidal-copy-source-file".to_string());
    args.push(SESSION_SOURCE.to_string());
    args.push("--tidal-copy-target-file".to_string());
    args.push(SESSION_TARGET.to_string());
    args
}

/// Args del listado real de playlists de una cuenta (ruta tt): una sola
/// sesión, la del archivo de la cuenta pedida (REQ-107/D8).
pub fn build_tidal_list_args(account: Option<&str>) -> Vec<String> {
    vec![
        "--tidal-list-playlists".to_string(),
        "--tidal-session-file".to_string(),
        session_file_for_account(account).to_string(),
    ]
}

/// Chequeo per-account del entorno (REQ-107/D8). `spotify_token` =
/// existe algún `.cache-<username>` (spotipy); el viejo chequeo del
/// directorio `.cache` estaba muerto (F8) y no cuenta. Los caches por
/// cuenta del flujo SS (`.cache-spotify-source` / `.cache-spotify-target`)
/// se reportan por separado.
#[derive(Debug, Default, Clone, Serialize)]
pub struct SessionChecks {
    #[serde(rename = "tidalSource")]
    pub tidal_source: bool,
    #[serde(rename = "tidalTarget")]
    pub tidal_target: bool,
    #[serde(rename = "tidalSession")]
    pub tidal_session: bool,
    #[serde(rename = "spotifyToken")]
    pub spotify_token: bool,
    #[serde(rename = "spotifySource")]
    pub spotify_source: bool,
    #[serde(rename = "spotifyTarget")]
    pub spotify_target: bool,
}

pub fn check_sessions(exists: impl Fn(&str) -> bool, dir_entries: &[String]) -> SessionChecks {
    SessionChecks {
        tidal_source: exists(SESSION_SOURCE),
        tidal_target: exists(SESSION_TARGET),
        tidal_session: exists(SESSION_TIDAL),
        spotify_token: dir_entries.iter().any(|n| n.starts_with(".cache-")),
        spotify_source: exists(crate::spotify::CACHE_SOURCE),
        spotify_target: exists(crate::spotify::CACHE_TARGET),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn session_file_defaults_to_tidal() {
        assert_eq!(session_file_for_account(None), ".session.yml");
        assert_eq!(session_file_for_account(Some("tidal")), ".session.yml");
        assert_eq!(session_file_for_account(Some("source")), ".session_source.yml");
        assert_eq!(session_file_for_account(Some("target")), ".session_target.yml");
    }

    #[test]
    fn copy_args_carry_source_and_session_files() {
        let args = build_tidal_copy_args(FAVORITES_SENTINEL, None);
        assert_eq!(
            args,
            vec![
                "--tidal-copy-playlist",
                "Favorites / Tracks",
                "--tidal-copy-source-file",
                ".session_source.yml",
                "--tidal-copy-target-file",
                ".session_target.yml",
            ]
        );
    }

    #[test]
    fn copy_args_append_target_name_when_given() {
        let args = build_tidal_copy_args("Mi lista", Some("  Copia  "));
        assert!(args.contains(&"--tidal-copy-target-name".to_string()));
        assert!(args.contains(&"Copia".to_string()));
        let idx = args.iter().position(|a| a == "--tidal-copy-target-name").unwrap();
        assert_eq!(args[idx + 1], "Copia");
    }

    #[test]
    fn list_args_use_account_session_file() {
        let args = build_tidal_list_args(Some("source"));
        assert_eq!(
            args,
            vec![
                "--tidal-list-playlists",
                "--tidal-session-file",
                ".session_source.yml",
            ]
        );
    }

    #[test]
    fn check_sessions_detects_per_account_state() {
        let entries = vec![".cache-user1".to_string(), "otros.txt".to_string()];
        let checks = check_sessions(
            |name| name == ".session_source.yml" || name == ".session.yml",
            &entries,
        );
        assert!(checks.tidal_source);
        assert!(!checks.tidal_target);
        assert!(checks.tidal_session);
        assert!(checks.spotify_token);
    }
}
