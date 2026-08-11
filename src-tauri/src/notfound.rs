//! Resolución del archivo de "no encontradas" más reciente
//! (port de `electron/not-found-files.js`, REQ-105 / design D12):
//! el flujo yt escribe un archivo por playlist con timestamp
//! ("songs not found - <name> <ts>.txt"), así que se elige el más
//! nuevo por mtime descendente.

use std::fs;
use std::path::{Path, PathBuf};

const NOT_FOUND_PREFIX: &str = "songs not found";
const NOT_FOUND_SUFFIX: &str = ".txt";

fn is_not_found_file(name: &str) -> bool {
    let lower = name.to_lowercase();
    lower.starts_with(NOT_FOUND_PREFIX) && lower.ends_with(NOT_FOUND_SUFFIX)
}

/// Archivos candidatos como `(nombre, ruta completa, mtime_ms)`.
pub fn list_not_found_files(dir: &Path) -> Vec<(String, PathBuf, u64)> {
    let mut out = Vec::new();
    let entries = match fs::read_dir(dir) {
        Ok(entries) => entries,
        Err(_) => return out,
    };
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().into_owned();
        if !is_not_found_file(&name) {
            continue;
        }
        let full = entry.path();
        let mtime_ms = entry
            .metadata()
            .and_then(|m| m.modified())
            .ok()
            .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
            .map(|d| d.as_millis() as u64)
            .unwrap_or(0);
        out.push((name, full, mtime_ms));
    }
    out.sort_by(|a, b| b.2.cmp(&a.2)); // mtime desc
    out
}

/// El archivo más nuevo o `None` si no hay ninguno.
pub fn latest_not_found_file(dir: &Path) -> Option<PathBuf> {
    list_not_found_files(dir).into_iter().next().map(|(_, full, _)| full)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn picks_newest_matching_file() {
        let dir = tempfile::tempdir().unwrap();
        let a = dir.path().join("songs not found - Foo 2024-01-01.txt");
        let b = dir.path().join("songs not found - Bar 2024-02-01.txt");
        fs::write(&a, "x").unwrap();
        fs::write(&b, "x").unwrap();
        // Forzar mtimes distintos (algunos FS tienen resolución de 1s).
        let old = std::time::SystemTime::now() - std::time::Duration::from_secs(10);
        let _ = fs::File::options().write(true).open(&a).unwrap().set_modified(old);

        assert_eq!(latest_not_found_file(dir.path()), Some(b));
    }

    #[test]
    fn ignores_other_files_and_missing_dir() {
        let dir = tempfile::tempdir().unwrap();
        fs::write(dir.path().join("not-found.txt"), "x").unwrap();
        fs::write(dir.path().join("songs not found.txt.tmp"), "x").unwrap();
        assert_eq!(latest_not_found_file(dir.path()), None);
        assert_eq!(latest_not_found_file(Path::new("no-such-dir")), None);
    }

    #[test]
    fn matches_case_insensitively() {
        let dir = tempfile::tempdir().unwrap();
        let f = dir.path().join("Songs Not Found - X.txt");
        fs::write(&f, "x").unwrap();
        assert_eq!(latest_not_found_file(dir.path()), Some(f));
    }
}
