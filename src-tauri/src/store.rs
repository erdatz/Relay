//! Almacén seguro de tokens de Google (port de
//! `electron/secure-token-store.js` + `safeStorage`).
//!
//! Producción: `keyring` (Credential Manager de Windows / Secret Service
//! de Linux / Keychain de macOS) — el token nunca toca el filesystem.
//! Tests: `MemoryStore` (semántica) y `EncryptedFileStore` con un cipher
//! inyectado (prueba de "encrypt at rest", igual que el test de Node).

use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

/// Forma del token que guardaba el preload de Electron:
/// `{...token, provider: "youtube-data-api", account_label}`.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Default)]
pub struct GoogleToken {
    #[serde(default)]
    pub access_token: String,
    #[serde(default)]
    pub refresh_token: Option<String>,
    #[serde(default)]
    pub expires_at: u64,
    #[serde(default)]
    pub token_type: Option<String>,
    #[serde(default)]
    pub scope: Option<String>,
    #[serde(default)]
    pub id_token: Option<String>,
    #[serde(default)]
    pub provider: Option<String>,
    #[serde(default)]
    pub account_label: Option<String>,
}

pub trait SecureStore: Send + Sync {
    fn save(&self, token: &GoogleToken) -> Result<(), String>;
    fn load(&self) -> Result<Option<GoogleToken>, String>;
    fn remove(&self) -> Result<(), String>;
    fn exists(&self) -> bool;
}

/// Implementación de producción sobre el keyring del sistema.
pub struct KeyringStore {
    entry: keyring::Entry,
}

const KEYRING_SERVICE: &str = "relay-desktop";
const KEYRING_USER: &str = "youtube-oauth";

impl KeyringStore {
    pub fn new() -> Result<Self, String> {
        let entry = keyring::Entry::new(KEYRING_SERVICE, KEYRING_USER)
            .map_err(|e| format!("El almacenamiento seguro del sistema no está disponible: {e}"))?;
        Ok(Self { entry })
    }
}

impl SecureStore for KeyringStore {
    fn save(&self, token: &GoogleToken) -> Result<(), String> {
        let json = serde_json::to_string(token).map_err(|e| e.to_string())?;
        self.entry
            .set_password(&json)
            .map_err(|e| format!("No se pudo guardar la sesión en el almacén seguro: {e}"))
    }

    fn load(&self) -> Result<Option<GoogleToken>, String> {
        let raw = match self.entry.get_password() {
            Ok(raw) => raw,
            Err(keyring::Error::NoEntry) => return Ok(None),
            Err(e) => {
                return Err(format!(
                    "El almacenamiento seguro del sistema no está disponible: {e}"
                ))
            }
        };
        serde_json::from_str(&raw)
            .map(Some)
            .map_err(|e| format!("La sesión guardada está corrupta: {e}"))
    }

    fn remove(&self) -> Result<(), String> {
        match self.entry.delete_credential() {
            Ok(()) => Ok(()),
            Err(keyring::Error::NoEntry) => Ok(()),
            Err(e) => Err(format!("No se pudo borrar la sesión del almacén seguro: {e}")),
        }
    }

    fn exists(&self) -> bool {
        self.entry.get_password().is_ok()
    }
}

/// Store en memoria para tests (misma semántica, sin sistema operativo).
#[derive(Default)]
pub struct MemoryStore {
    inner: std::sync::Mutex<Option<GoogleToken>>,
}

impl MemoryStore {
    pub fn new() -> Self {
        Self::default()
    }
}

impl SecureStore for MemoryStore {
    fn save(&self, token: &GoogleToken) -> Result<(), String> {
        *self.inner.lock().unwrap() = Some(token.clone());
        Ok(())
    }
    fn load(&self) -> Result<Option<GoogleToken>, String> {
        Ok(self.inner.lock().unwrap().clone())
    }
    fn remove(&self) -> Result<(), String> {
        *self.inner.lock().unwrap() = None;
        Ok(())
    }
    fn exists(&self) -> bool {
        self.inner.lock().unwrap().is_some()
    }
}

/// Cipher inyectable (en producción lo provee el keyring; acá se usa para
/// probar "encrypt at rest" sin sistema operativo).
pub trait Cipher: Send + Sync {
    fn encrypt(&self, plaintext: &str) -> Result<Vec<u8>, String>;
    fn decrypt(&self, ciphertext: &[u8]) -> Result<String, String>;
}

/// Store de archivo cifrado (port fiel del JS): tmp+rename atómico,
/// 0600, y el test verifica que el secreto nunca quede en claro.
pub struct EncryptedFileStore<C: Cipher> {
    token_path: PathBuf,
    cipher: C,
}

impl<C: Cipher> EncryptedFileStore<C> {
    pub fn new(directory: &Path, cipher: C) -> Self {
        Self {
            token_path: directory.join("youtube-oauth.bin"),
            cipher,
        }
    }
}

impl<C: Cipher> SecureStore for EncryptedFileStore<C> {
    fn save(&self, token: &GoogleToken) -> Result<(), String> {
        let parent = self
            .token_path
            .parent()
            .ok_or("Directorio inválido para el token")?;
        std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        let plaintext = serde_json::to_string(token).map_err(|e| e.to_string())?;
        let encrypted = self.cipher.encrypt(&plaintext)?;
        let temporary = self.token_path.with_extension(format!("{}.tmp", std::process::id()));
        std::fs::write(&temporary, &encrypted).map_err(|e| e.to_string())?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = std::fs::set_permissions(&temporary, std::fs::Permissions::from_mode(0o600));
        }
        std::fs::rename(&temporary, &self.token_path).map_err(|e| e.to_string())?;
        Ok(())
    }

    fn load(&self) -> Result<Option<GoogleToken>, String> {
        let encrypted = match std::fs::read(&self.token_path) {
            Ok(data) => data,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(None),
            Err(e) => return Err(e.to_string()),
        };
        let plaintext = self.cipher.decrypt(&encrypted)?;
        serde_json::from_str(&plaintext)
            .map(Some)
            .map_err(|e| format!("La sesión guardada está corrupta: {e}"))
    }

    fn remove(&self) -> Result<(), String> {
        match std::fs::remove_file(&self.token_path) {
            Ok(()) => Ok(()),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(()),
            Err(e) => Err(e.to_string()),
        }
    }

    fn exists(&self) -> bool {
        self.token_path.is_file()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use base64::Engine as _;

    /// Mismo "cifrado" del test de Node: base64 de los bytes UTF-8.
    struct MockCipher;
    impl Cipher for MockCipher {
        fn encrypt(&self, plaintext: &str) -> Result<Vec<u8>, String> {
            Ok(base64::engine::general_purpose::STANDARD
                .encode(plaintext.as_bytes())
                .into_bytes())
        }
        fn decrypt(&self, ciphertext: &[u8]) -> Result<String, String> {
            let b64 = String::from_utf8(ciphertext.to_vec()).map_err(|e| e.to_string())?;
            let bytes = base64::engine::general_purpose::STANDARD
                .decode(b64)
                .map_err(|e| e.to_string())?;
            String::from_utf8(bytes).map_err(|e| e.to_string())
        }
    }

    fn sample_token() -> GoogleToken {
        GoogleToken {
            access_token: "secret-access".into(),
            refresh_token: Some("secret-refresh".into()),
            expires_at: 1_000_000,
            ..Default::default()
        }
    }

    #[test]
    fn memory_store_semantics() {
        let store = MemoryStore::new();
        assert!(!store.exists());
        assert_eq!(store.load().unwrap(), None);
        store.save(&sample_token()).unwrap();
        assert!(store.exists());
        assert_eq!(store.load().unwrap(), Some(sample_token()));
        store.remove().unwrap();
        assert!(!store.exists());
        assert_eq!(store.load().unwrap(), None);
    }

    #[test]
    fn file_store_encrypts_at_rest_and_supports_load_remove() {
        let dir = tempfile::tempdir().unwrap();
        let store = EncryptedFileStore::new(dir.path(), MockCipher);
        let token = sample_token();

        store.save(&token).unwrap();

        let on_disk = std::fs::read_to_string(dir.path().join("youtube-oauth.bin")).unwrap();
        assert!(!on_disk.contains("secret-access"));
        assert_eq!(store.load().unwrap(), Some(token));
        assert!(store.exists());

        store.remove().unwrap();
        assert!(!store.exists());
        assert_eq!(store.load().unwrap(), None);
    }

    #[test]
    fn file_store_save_is_atomic_via_tmp_rename() {
        let dir = tempfile::tempdir().unwrap();
        let store = EncryptedFileStore::new(dir.path(), MockCipher);
        store.save(&sample_token()).unwrap();
        // No debe quedar el archivo temporal.
        let leftovers: Vec<_> = std::fs::read_dir(dir.path())
            .unwrap()
            .filter_map(|e| e.ok())
            .filter(|e| e.file_name().to_string_lossy().contains(".tmp"))
            .collect();
        assert!(leftovers.is_empty());
    }
}
