//! Contrato puro del flujo Spotify → Spotify (dos cuentas).
//!
//! - archivos de cache de token por cuenta (mismo patrón que los
//!   `.session_source.yml` / `.session_target.yml` de Tidal),
//! - args del CLI `--spotify-copy-playlist` (SS),
//! - args del listado por cuenta (`--spotify-list --include-liked`).

use serde::Serialize;

/// Archivos de cache de token de Spotify por cuenta (spotipy).
pub const CACHE_SOURCE: &str = ".cache-spotify-source";
pub const CACHE_TARGET: &str = ".cache-spotify-target";

/// Cuenta -> cache file usado por el CLI (SS): source/target por cuenta,
/// `None` para la cuenta única (flujos st/ts/sy — usa `.cache-<username>`).
pub fn cache_file_for_account(account: Option<&str>) -> Option<&'static str> {
    match account {
        Some("source") => Some(CACHE_SOURCE),
        Some("target") => Some(CACHE_TARGET),
        _ => None,
    }
}

/// Sentinel de "Me gusta" de Spotify (misma string que el servicio backend).
pub const LIKED_SENTINEL: &str = "Liked Songs";

/// Args del listado de playlists de una cuenta (SS): los favoritos primero
/// (--include-liked) SOLO para las cuentas source/target — el listado de la
/// cuenta única (st/sy) conserva su contrato actual (solo playlists).
pub fn build_spotify_list_args(account: Option<&str>) -> Vec<String> {
    let mut args = vec!["--spotify-list".to_string()];
    if let Some(cache) = cache_file_for_account(account) {
        args.push("--include-liked".to_string());
        args.push("--spotify-cache-file".to_string());
        args.push(cache.to_string());
    }
    args
}

/// Args exactos de la copia entre cuentas (SS): SOURCE puede ser el
/// sentinel de favoritos ("Liked Songs") o un id de playlist; el destino
/// se resuelve por nombre (--spotify-copy-target-name, reutilizado o
/// creado) o a una playlist existente (--spotify-copy-target-existing).
pub fn build_spotify_copy_args(
    source: &str,
    target_name: Option<&str>,
    target_id: Option<&str>,
) -> Vec<String> {
    let mut args = vec![
        "--spotify-copy-playlist".to_string(),
        source.to_string(),
        "--spotify-copy-source-file".to_string(),
        CACHE_SOURCE.to_string(),
        "--spotify-copy-target-file".to_string(),
        CACHE_TARGET.to_string(),
    ];
    if let Some(name) = target_name {
        let trimmed = name.trim();
        if !trimmed.is_empty() {
            args.push("--spotify-copy-target-name".to_string());
            args.push(trimmed.to_string());
        }
    }
    if let Some(id) = target_id {
        let trimmed = id.trim();
        if !trimmed.is_empty() {
            args.push("--spotify-copy-target-existing".to_string());
            args.push(trimmed.to_string());
        }
    }
    args
}

/// Chequeo per-account del entorno (SS). `spotifyToken` sigue cubriendo
/// cualquier `.cache-*` (cuenta única o cuentas source/target).
#[derive(Debug, Default, Clone, Serialize)]
pub struct SpotifySessionChecks {
    #[serde(rename = "spotifySource")]
    pub spotify_source: bool,
    #[serde(rename = "spotifyTarget")]
    pub spotify_target: bool,
}

pub fn check_spotify_sessions(exists: impl Fn(&str) -> bool) -> SpotifySessionChecks {
    SpotifySessionChecks {
        spotify_source: exists(CACHE_SOURCE),
        spotify_target: exists(CACHE_TARGET),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cache_file_defaults_to_none_for_single_account() {
        assert_eq!(cache_file_for_account(None), None);
        assert_eq!(cache_file_for_account(Some("tidal")), None);
        assert_eq!(cache_file_for_account(Some("source")), Some(CACHE_SOURCE));
        assert_eq!(cache_file_for_account(Some("target")), Some(CACHE_TARGET));
    }

    #[test]
    fn list_args_carry_include_liked_and_account_cache() {
        assert_eq!(
            build_spotify_list_args(None),
            vec!["--spotify-list"]
        );
        assert_eq!(
            build_spotify_list_args(Some("source")),
            vec![
                "--spotify-list",
                "--include-liked",
                "--spotify-cache-file",
                ".cache-spotify-source",
            ]
        );
    }

    #[test]
    fn copy_args_carry_source_and_account_caches() {
        assert_eq!(
            build_spotify_copy_args("Liked Songs", None, None),
            vec![
                "--spotify-copy-playlist",
                "Liked Songs",
                "--spotify-copy-source-file",
                ".cache-spotify-source",
                "--spotify-copy-target-file",
                ".cache-spotify-target",
            ]
        );
    }

    #[test]
    fn copy_args_append_target_name_and_existing_id_when_given() {
        let args = build_spotify_copy_args("37i9dQZF1DXcBWIGoYBM5M", Some("  Copia  "), Some("pl-1"));
        assert!(args.contains(&"--spotify-copy-target-name".to_string()));
        assert!(args.contains(&"Copia".to_string()));
        assert!(args.contains(&"--spotify-copy-target-existing".to_string()));
        assert!(args.contains(&"pl-1".to_string()));
        let name_idx = args
            .iter()
            .position(|a| a == "--spotify-copy-target-name")
            .unwrap();
        assert_eq!(args[name_idx + 1], "Copia");
    }

    #[test]
    fn check_spotify_sessions_detects_per_account_state() {
        let checks = check_spotify_sessions(|name| name == ".cache-spotify-source");
        assert!(checks.spotify_source);
        assert!(!checks.spotify_target);
    }
}
