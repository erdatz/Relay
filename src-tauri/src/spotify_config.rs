//! Configuración de Spotify escrita desde la app.
//!
//! `apply_spotify_credentials` edita SOLO la sección `spotify:` de
//! config.yml — valores, sin tocar comentarios, otras secciones ni el
//! formato — para que la UI pueda ofrecer un modal de configuración sin
//! que el usuario edite archivos a mano. La edición es textual por
//! líneas: nunca se re-serializa el YAML entero (eso borraría comentarios).

use serde::Deserialize;

/// Redirect URI que la UI muestra como fija (debe estar registrada en
/// developer.spotify.com). Si la sección `spotify:` no la define, se
/// agrega — el engine la lee como `redirect_uri` y sin ella falla.
pub const REDIRECT_URI_DEFAULT: &str = "http://127.0.0.1:8888/callback";
pub const OPEN_BROWSER_DEFAULT: &str = "true";

/// Placeholders del ejemplo: la app nunca debe correr con ellos.
pub const PLACEHOLDER_CLIENT_ID: &str = "your_client_id";
pub const PLACEHOLDER_CLIENT_SECRET: &str = "your_client_secret";
pub const PLACEHOLDER_USERNAME: &str = "your_spotify_username";

/// Valores que el modal de la UI envía al backend.
#[derive(Debug, Clone, Deserialize)]
pub struct SpotifyCredentials {
    pub client_id: String,
    pub client_secret: String,
    pub username: String,
}

#[derive(Debug, PartialEq, Eq)]
pub enum CredentialsError {
    /// Campo vacío tras recortar espacios.
    Empty(&'static str),
    /// Campo con el valor de ejemplo de config.yml.
    Placeholder(&'static str),
    /// Valor inseguro para un YAML sin comillas (salto de línea, ':' o '#').
    Unsafe(&'static str),
}

/// Valida y recorta las credenciales. Reglas: no vacías, no placeholders
/// de ejemplo, y sin caracteres que rompan el YAML (`\n`, `:`, `#`).
pub fn validate_credentials(
    creds: &SpotifyCredentials,
) -> Result<SpotifyCredentials, CredentialsError> {
    let trimmed = SpotifyCredentials {
        client_id: creds.client_id.trim().to_string(),
        client_secret: creds.client_secret.trim().to_string(),
        username: creds.username.trim().to_string(),
    };
    check_field("client_id", &trimmed.client_id, PLACEHOLDER_CLIENT_ID)?;
    check_field("client_secret", &trimmed.client_secret, PLACEHOLDER_CLIENT_SECRET)?;
    check_field("username", &trimmed.username, PLACEHOLDER_USERNAME)?;
    Ok(trimmed)
}

fn check_field(name: &'static str, value: &str, placeholder: &str) -> Result<(), CredentialsError> {
    if value.is_empty() {
        return Err(CredentialsError::Empty(name));
    }
    if value == placeholder {
        return Err(CredentialsError::Placeholder(name));
    }
    if value.contains(['\n', ':', '#']) {
        return Err(CredentialsError::Unsafe(name));
    }
    Ok(())
}

/// Aplica las credenciales a la sección `spotify:` del texto de
/// config.yml, preservando el resto del archivo tal cual.
///
/// - Si la sección existe: reemplaza los valores de `client_id`,
///   `client_secret` y `username`, y agrega las claves que falten (mismo
///   indentado que la sección).
/// - `redirect_uri` y `open_browser` SOLO se agregan si no existen: un
///   redirect custom o un `open_browser: False` de headless se respetan.
/// - Si la sección no existe: la agrega al final con indentado estándar,
///   incluyendo `redirect_uri` y `open_browser` para que el engine
///   funcione.
pub fn apply_spotify_credentials(
    config_text: &str,
    creds: &SpotifyCredentials,
) -> Result<String, CredentialsError> {
    let creds = validate_credentials(creds)?;
    let mut lines: Vec<String> = config_text.lines().map(str::to_string).collect();

    let spotify_idx = lines.iter().position(|l| l.trim_end() == "spotify:");
    // Claves que SOLO se agregan si faltan (un redirect custom o un
    // headless `open_browser: False` existentes se respetan).
    let ensure_keys: [&str; 2] = ["redirect_uri", "open_browser"];
    let keys: [(&str, &str); 5] = [
        ("client_id", &creds.client_id),
        ("client_secret", &creds.client_secret),
        ("username", &creds.username),
        ("redirect_uri", REDIRECT_URI_DEFAULT),
        ("open_browser", OPEN_BROWSER_DEFAULT),
    ];

    match spotify_idx {
        Some(idx) => {
            // Fin del bloque: primera línea no vacía sin indentar y que no
            // sea un comentario (un `#` en columna 0 no corta la sección:
            // las claves después de él aún se reemplazan).
            let block_end = lines[idx + 1..]
                .iter()
                .position(|l| {
                    !l.trim().is_empty()
                        && !l.starts_with([' ', '\t'])
                        && !l.trim_start().starts_with('#')
                })
                .map(|p| idx + 1 + p)
                .unwrap_or(lines.len());
            // Indentado del bloque: el de la primera clave existente, o 2 espacios.
            let indent = lines[idx + 1..block_end]
                .iter()
                .find(|l| !l.trim().is_empty())
                .map(|l| {
                    let n = l.len() - l.trim_start_matches([' ', '\t']).len();
                    l[..n].to_string()
                })
                .filter(|i| !i.is_empty())
                .unwrap_or_else(|| "  ".to_string());

            // Reemplaza las claves presentes y junta las que faltan, en
            // orden de spec, para insertarlas de una sola pasada.
            let mut missing: Vec<String> = Vec::new();
            for (key, value) in keys {
                let key_prefix = format!("{key}:");
                let key_pos = lines[idx + 1..block_end]
                    .iter()
                    .position(|l| l.trim_start_matches([' ', '\t']).starts_with(&key_prefix));
                match key_pos {
                    Some(p) => {
                        if !ensure_keys.contains(&key) {
                            lines[idx + 1 + p] = format!("{indent}{key}: {value}");
                        }
                    }
                    None => missing.push(format!("{indent}{key}: {value}")),
                }
            }
            if !missing.is_empty() {
                lines.splice(block_end..block_end, missing);
            }
        }
        None => {
            if lines.last().map(|l| !l.is_empty()).unwrap_or(false) {
                lines.push(String::new());
            }
            lines.push("spotify:".to_string());
            for (key, value) in keys {
                lines.push(format!("  {key}: {value}"));
            }
        }
    }

    Ok(lines.join("\n") + "\n")
}

/// Mensaje en español para la UI, por error de credenciales.
pub fn credentials_error_message(err: &CredentialsError) -> String {
    match err {
        CredentialsError::Empty(field) => format!("El campo {field} está vacío."),
        CredentialsError::Placeholder(field) => format!(
            "El campo {field} usa el valor de ejemplo. \
             Pegá las credenciales reales de tu app de Spotify."
        ),
        CredentialsError::Unsafe(field) => format!("El campo {field} tiene caracteres no válidos."),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn creds(client_id: &str, client_secret: &str, username: &str) -> SpotifyCredentials {
        SpotifyCredentials {
            client_id: client_id.to_string(),
            client_secret: client_secret.to_string(),
            username: username.to_string(),
        }
    }

    #[test]
    fn replaces_values_preserving_comments_and_other_sections() {
        let input = "\
# Comentario general
spotify:
  client_id: viejo
  # nota de la sección
  client_secret: secreto_viejo
  username: usuario_viejo
  redirect_uri: http://127.0.0.1:8888/callback
  open_browser: True

tidal:
  quality: hifi
";
        let out = apply_spotify_credentials(input, &creds("nuevo", "secreto", "usuario"))
            .expect("debe aceptar credenciales válidas");
        assert!(out.contains("# Comentario general"), "comentarios se conservan");
        assert!(out.contains("# nota de la sección"), "comentarios del bloque se conservan");
        assert!(out.contains("\n  client_id: nuevo\n"), "client_id reemplazado");
        assert!(out.contains("\n  client_secret: secreto\n"), "client_secret reemplazado");
        assert!(out.contains("\n  username: usuario\n"), "username reemplazado");
        assert!(!out.contains("viejo"), "valores viejos eliminados");
        assert!(out.contains("\ntidal:\n  quality: hifi\n"), "otra sección intacta");
    }

    #[test]
    fn inserts_missing_keys_into_existing_section() {
        let input = "\
spotify:
  client_id: solo_cliente
";
        let out = apply_spotify_credentials(input, &creds("nuevo", "secreto", "usuario"))
            .expect("debe aceptar credenciales válidas");
        assert!(out.contains("\n  client_id: nuevo\n"));
        assert!(out.contains("\n  client_secret: secreto\n"));
        assert!(out.contains("\n  username: usuario\n"));
        assert!(
            out.contains("\n  redirect_uri: http://127.0.0.1:8888/callback\n"),
            "redirect_uri se agrega si falta"
        );
        assert!(out.contains("\n  open_browser: true\n"), "open_browser se agrega si falta");
    }

    #[test]
    fn appends_full_section_when_spotify_absent() {
        let input = "\
# solo tidal
tidal:
  quality: hifi
";
        let out = apply_spotify_credentials(input, &creds("nuevo", "secreto", "usuario"))
            .expect("debe aceptar credenciales válidas");
        let tail = "\nspotify:\n  client_id: nuevo\n  client_secret: secreto\n  username: usuario\n  redirect_uri: http://127.0.0.1:8888/callback\n  open_browser: true\n";
        assert!(out.ends_with(tail), "sección agregada al final, texto real:\n{out}");
        assert!(out.contains("\ntidal:\n  quality: hifi\n"), "resto intacto");
    }

    #[test]
    fn appends_section_to_empty_config() {
        let out = apply_spotify_credentials("", &creds("nuevo", "secreto", "usuario"))
            .expect("debe aceptar credenciales válidas");
        assert_eq!(
            out,
            "spotify:\n  client_id: nuevo\n  client_secret: secreto\n  username: usuario\n  redirect_uri: http://127.0.0.1:8888/callback\n  open_browser: true\n"
        );
    }

    #[test]
    fn rejects_empty_values() {
        let err = apply_spotify_credentials("", &creds("", "secreto", "usuario")).unwrap_err();
        assert_eq!(err, CredentialsError::Empty("client_id"));
        let err = apply_spotify_credentials("", &creds("nuevo", "", "usuario")).unwrap_err();
        assert_eq!(err, CredentialsError::Empty("client_secret"));
        let err = apply_spotify_credentials("", &creds("nuevo", "secreto", "  ")).unwrap_err();
        assert_eq!(err, CredentialsError::Empty("username"));
    }

    #[test]
    fn rejects_placeholder_values() {
        let err =
            apply_spotify_credentials("", &creds("your_client_id", "secreto", "usuario")).unwrap_err();
        assert_eq!(err, CredentialsError::Placeholder("client_id"));
        let err = apply_spotify_credentials(
            "",
            &creds("nuevo", "your_client_secret", "usuario"),
        )
        .unwrap_err();
        assert_eq!(err, CredentialsError::Placeholder("client_secret"));
        let err =
            apply_spotify_credentials("", &creds("nuevo", "secreto", "your_spotify_username"))
                .unwrap_err();
        assert_eq!(err, CredentialsError::Placeholder("username"));
    }

    #[test]
    fn rejects_yaml_unsafe_values() {
        for bad in ["a:b", "a#b", "linea1\nlinea2"] {
            let err = apply_spotify_credentials("", &creds(bad, "secreto", "usuario")).unwrap_err();
            assert_eq!(err, CredentialsError::Unsafe("client_id"), "client_id = {bad:?}");
        }
    }

    #[test]
    fn trims_values_before_applying() {
        let out = apply_spotify_credentials("", &creds("  nuevo  ", " secreto ", " usuario "))
            .expect("debe aceptar credenciales válidas");
        assert!(out.contains("client_id: nuevo\n"));
        assert!(out.contains("client_secret: secreto\n"));
        assert!(out.contains("username: usuario\n"));
    }

    #[test]
    fn preserves_existing_redirect_uri_and_open_browser() {
        // Un redirect custom y un headless `open_browser: False` se respetan:
        // la sección solo recibe las credenciales.
        let input = "\
spotify:
  client_id: viejo
  client_secret: secreto_viejo
  username: usuario_viejo
  redirect_uri: http://localhost:9090/callback
  open_browser: False
";
        let out = apply_spotify_credentials(input, &creds("nuevo", "secreto", "usuario"))
            .expect("debe aceptar credenciales válidas");
        assert!(out.contains("\n  redirect_uri: http://localhost:9090/callback\n"),
            "redirect custom conservado:\n{out}");
        assert!(out.contains("\n  open_browser: False\n"), "open_browser conservado:\n{out}");
        assert!(out.contains("\n  client_id: nuevo\n"));
    }

    #[test]
    fn keys_after_top_level_comment_are_still_replaced() {
        // Un comentario en columna 0 dentro del área de la sección no corta
        // el bloque: las claves posteriores siguen reemplazándose y no se
        // duplican.
        let input = "\
spotify:
  client_id: viejo
# nota fuera de indent
  client_secret: secreto_viejo
  username: usuario_viejo
";
        let out = apply_spotify_credentials(input, &creds("nuevo", "secreto", "usuario"))
            .expect("debe aceptar credenciales válidas");
        assert_eq!(
            out.matches("client_id:").count(),
            1,
            "sin claves duplicadas:\n{out}"
        );
        assert!(out.contains("\n  client_id: nuevo\n"));
        assert!(out.contains("\n  client_secret: secreto\n"));
        assert!(out.contains("# nota fuera de indent"), "comentario conservado:\n{out}");
    }

    #[test]
    fn missing_keys_are_appended_in_spec_order() {
        // Las claves existentes conservan su posición; las faltantes se
        // agregan al final del bloque en orden de spec, sin duplicar.
        let input = "spotify:\n  username: usuario\n";
        let out = apply_spotify_credentials(input, &creds("nuevo", "secreto", "usuario"))
            .expect("debe aceptar credenciales válidas");
        let block = out
            .lines()
            .skip_while(|l| l.trim_end() != "spotify:")
            .skip(1)
            .take_while(|l| !l.trim().is_empty())
            .map(|l| l.trim().to_string())
            .collect::<Vec<_>>()
            .join("\n");
        assert_eq!(
            block,
            "username: usuario\nclient_id: nuevo\nclient_secret: secreto\nredirect_uri: http://127.0.0.1:8888/callback\nopen_browser: true"
        );
    }

    #[test]
    fn error_messages_name_the_field() {
        assert_eq!(
            credentials_error_message(&CredentialsError::Empty("client_id")),
            "El campo client_id está vacío."
        );
        assert!(
            credentials_error_message(&CredentialsError::Placeholder("username")).contains("ejemplo")
        );
        assert!(
            credentials_error_message(&CredentialsError::Unsafe("client_secret"))
                .contains("no válidos")
        );
    }
}
