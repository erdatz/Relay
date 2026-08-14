//! Parsers del contrato shell↔engine (extraídos de ``commands.rs``).
//!
//! * NDJSON events: ``parse_ndjson`` / ``parse_summary_line`` /
//!   ``progress_line`` — el motor emite un objeto JSON por línea en stdout
//!   (progress / summary / playlist / favorites) y texto humano en stderr;
//! * playlist listings: ``parse_playlist_ndjson`` — los eventos de listado
//!   se convierten en los ``PlaylistItem`` estructurados que ve la UI.

use crate::python::RunResult;
use serde::Serialize;

// ---------------------------------------------------------------------------
// Resultados del listado (mismo contrato que main.js)
// ---------------------------------------------------------------------------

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

// ---------------------------------------------------------------------------
// NDJSON del engine
// ---------------------------------------------------------------------------

/// Contrato NDJSON del engine: cada línea de stdout del motor es un objeto
/// JSON por línea con un campo ``type`` (progress / summary / playlist /
/// favorites); el texto humano va a stderr. Devuelve ``(type, value)``
/// cuando la línea es un evento NDJSON.
pub fn parse_ndjson(line: &str) -> Option<(String, serde_json::Value)> {
    let value: serde_json::Value = serde_json::from_str(line).ok()?;
    let event_type = value.get("type")?.as_str()?.to_string();
    Some((event_type, value))
}

/// SUMMARY del engine (evento NDJSON ``type=summary``) → el payload que la
/// UI conoce (sin el campo ``type``), para ``sync:exit.summary``.
pub fn parse_summary_line(line: &str) -> Option<serde_json::Value> {
    let (event_type, mut value) = parse_ndjson(line)?;
    if event_type != "summary" {
        return None;
    }
    if let Some(map) = value.as_object_mut() {
        map.remove("type");
    }
    Some(value)
}

/// Evento NDJSON ``progress`` → la línea ``PROGRESS <m> <t> <n>`` que el
/// renderer consume (contrato visible de la UI, sin cambios).
pub fn progress_line(value: &serde_json::Value) -> String {
    let matched = value.get("matched").and_then(|v| v.as_i64()).unwrap_or(0);
    let total = value.get("total").and_then(|v| v.as_i64()).unwrap_or(0);
    let not_found = value.get("not_found").and_then(|v| v.as_i64()).unwrap_or(0);
    format!("PROGRESS {matched} {total} {not_found}")
}

/// ``is_playlist_event`` / ``parse_playlist_ndjson``: el engine emite el
/// listado como eventos NDJSON por stdout (``type=playlist`` con ``liked``
/// opcional para YT Music; ``type=favorites`` para la pseudo-playlist de
/// Tidal). El resultado estructurado que ve la UI es el mismo de siempre.
fn is_playlist_event(line: &str) -> bool {
    match parse_ndjson(line) {
        Some((event_type, _)) => event_type == "playlist" || event_type == "favorites",
        None => false,
    }
}

pub fn parse_playlist_ndjson(lines: &[String]) -> Vec<PlaylistItem> {
    lines
        .iter()
        .filter_map(|line| {
            let (event_type, value) = parse_ndjson(line)?;
            match event_type.as_str() {
                "playlist" => {
                    let id = value.get("id")?.as_str()?.to_string();
                    let count = value.get("count").and_then(|c| c.as_u64()).unwrap_or(0) as u32;
                    let name = value.get("name")?.as_str()?.to_string();
                    let liked = value.get("liked").and_then(|l| l.as_bool());
                    Some(PlaylistItem {
                        id,
                        count,
                        name,
                        liked,
                        is_favorites: None,
                    })
                }
                "favorites" => {
                    let count = value.get("count").and_then(|c| c.as_u64()).unwrap_or(0) as u32;
                    let name = value
                        .get("name")
                        .and_then(|n| n.as_str())
                        .unwrap_or("Mis favoritos")
                        .to_string();
                    Some(PlaylistItem {
                        id: "favorites".to_string(),
                        count,
                        name,
                        liked: None,
                        is_favorites: Some(true),
                    })
                }
                _ => None,
            }
        })
        .collect()
}

/// Detalle de error de un listado fallido: la primera línea que no es un
/// evento de playlist (texto humano del engine) o el error del proceso.
pub fn list_failure(lines: &[String], result: &RunResult) -> ListResult {
    let detail = lines
        .iter()
        .find(|l| !l.trim().is_empty() && !is_playlist_event(l))
        .cloned()
        .or_else(|| result.error.clone());
    ListResult {
        ok: false,
        error: Some(detail.unwrap_or_else(|| format!("Código {}", result.code))),
        items: None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn playlist_ndjson_parses_liked_and_favorites_events() {
        // Contrato NDJSON del engine: ytmusic manda "liked" en cada
        // playlist; tidal manda un evento "favorites" + playlists planos.
        let yt_lines = vec![
            r#"{"type":"playlist","id":"LM","count":42,"name":"Me gusta","liked":true}"#.to_string(),
            r#"{"type":"playlist","id":"PL123","count":7,"name":"Mi playlist","liked":false}"#.to_string(),
            r#"{"type":"playlist","id":"PL9","count":3,"name":"Sencillo"}"#.to_string(),
        ];
        let yt = parse_playlist_ndjson(&yt_lines);
        assert_eq!(yt.len(), 3);
        assert_eq!(yt[0].id, "LM");
        assert_eq!(yt[0].count, 42);
        assert_eq!(yt[0].liked, Some(true));
        assert_eq!(yt[1].liked, Some(false));
        assert_eq!(yt[2].liked, None);

        let tt_lines = vec![
            r#"{"type":"favorites","count":3,"name":"Mis favoritos"}"#.to_string(),
            r#"{"type":"playlist","id":"abc-123","count":42,"name":"Chill"}"#.to_string(),
        ];
        let tt = parse_playlist_ndjson(&tt_lines);
        assert_eq!(tt.len(), 2);
        assert_eq!(tt[0].id, "favorites");
        assert_eq!(tt[0].name, "Mis favoritos");
        assert_eq!(tt[0].is_favorites, Some(true));
        assert_eq!(tt[1].is_favorites, None);
        assert_eq!(tt[1].name, "Chill");
    }

    #[test]
    fn playlist_ndjson_ignores_non_event_lines() {
        let lines = vec!["un error del CLI".to_string()];
        assert!(parse_playlist_ndjson(&lines).is_empty());
        // Un evento de otro tipo (p.ej. progress) tampoco es un playlist.
        let lines = vec![r#"{"type":"progress","matched":1,"total":2,"not_found":0}"#.to_string()];
        assert!(parse_playlist_ndjson(&lines).is_empty());
    }

    #[test]
    fn summary_line_parses_ndjson_payload() {
        let summary = parse_summary_line(r#"{"type":"summary","matched":5,"total":10}"#).unwrap();
        assert_eq!(summary["matched"], 5);
        assert!(summary.get("type").is_none(), "el type no viaja a la UI");
        assert!(parse_summary_line("una línea normal").is_none());
        assert!(parse_summary_line(r#"{"type":"progress","matched":1,"total":2,"not_found":0}"#).is_none());
    }

    #[test]
    fn progress_line_rebuilds_legacy_ui_contract() {
        let value: serde_json::Value =
            serde_json::from_str(r#"{"type":"progress","matched":3,"total":10,"not_found":2}"#).unwrap();
        assert_eq!(progress_line(&value), "PROGRESS 3 10 2");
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
