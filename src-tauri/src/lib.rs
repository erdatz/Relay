//! Relay — shell de escritorio Tauri sobre el motor Python spotify_to_tidal.

pub mod commands;
pub mod config;
pub mod notfound;
pub mod oauth;
pub mod parsers;
pub mod python;
pub mod spotify;
pub mod spotify_config;
pub mod store;
pub mod sync;
pub mod tidal;
pub mod ytmusic_login;

use std::path::PathBuf;
use std::sync::Arc;

use tauri::Manager;

use commands::AppState;
use store::SecureStore;

const QA_FLAG: &str = "--smoke";
const ENV_FLAG: &str = "--env";

fn qa_enabled() -> bool {
    std::env::var("RELAY_QA").as_deref() == Ok("1")
}

/// Estado de la app (equivalente a las closure-vars de main.js).
fn build_state(app: &tauri::App) -> Result<AppState, Box<dyn std::error::Error>> {
    let data_dir = app.path().app_data_dir()?;
    // Sesión efímera: limpia restos de una corrida anterior y recrea el dir.
    let session_dir = data_dir.join("sessions");
    if session_dir.exists() {
        let _ = std::fs::remove_dir_all(&session_dir);
    }
    std::fs::create_dir_all(&session_dir)?;

    // En dev: raíz del repo = cwd o el ancestro más cercano con config.yml
    // (tauri dev/cargo run pueden arrancar desde src-tauri). Empaquetado:
    // raíz = app_data_dir (config.yml del usuario + archivos de salida).
    let mut project_root = std::env::var("RELAY_PROJECT_ROOT")
        .map(PathBuf::from)
        .unwrap_or_else(|_| std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")));
    if !project_root.join("config.yml").is_file() {
        let mut found = None;
        for ancestor in project_root.ancestors().skip(1) {
            if ancestor.join("config.yml").is_file() {
                found = Some(ancestor.to_path_buf());
                break;
            }
        }
        if let Some(root) = found {
            project_root = root;
        }
    }

    let resource_dir = app
        .path()
        .resource_dir()
        .unwrap_or_else(|_| project_root.clone());
    // En el bundle NSIS el sidecar cae al lado del exe principal
    // (no bajo resources/): detectar ahí primero, resources/ como respaldo.
    let exe_dir = std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(|p| p.to_path_buf()));
    let engine_name = if cfg!(windows) { "relay-core.exe" } else { "relay-core" };
    let bundled_engine = exe_dir
        .as_ref()
        .map(|d| d.join(engine_name))
        .filter(|p| p.is_file())
        .or_else(|| {
            let p = resource_dir.join("binaries").join(engine_name);
            p.is_file().then_some(p)
        });
    let packaged = bundled_engine.is_some() && !cfg!(debug_assertions);
    // En builds de debug (npm run dev) el engine es SIEMPRE el .venv del
    // proyecto: el sidecar que tauri copia a target/debug puede quedar
    // viejo y secuestraría el modo dev con código embebido desactualizado
    // (README: "in dev the shell uses the project .venv directly"). El
    // sidecar solo aplica en release (instalador).
    let resources_dir = if resource_dir.is_dir() {
        resource_dir
    } else {
        exe_dir.unwrap_or_else(|| project_root.clone())
    };

    let (ctx, runner) = if packaged {
        // Primera corrida: config.yml del usuario en app_data_dir.
        let app_config = data_dir.join("config.yml");
        if !app_config.is_file() {
            let example = resources_dir.join("example_config.yml");
            if example.is_file() {
                let _ = std::fs::copy(&example, &app_config);
            } else {
                let _ = std::fs::write(&app_config, "# Relay — configuración local\n");
            }
        }
        let ctx = config::EnvContext::new(data_dir.clone(), session_dir.clone(), resources_dir);
        let runner = python::Runner::packaged(bundled_engine.unwrap(), data_dir, session_dir);
        (ctx, runner)
    } else {
        let ctx = config::EnvContext::new(project_root.clone(), session_dir.clone(), resources_dir);
        let runner = python::Runner::dev(project_root, session_dir);
        (ctx, runner)
    };

    // Almacén seguro: keyring del sistema; si no hay (p.ej. Linux sin
    // Secret Service), cae a memoria para que la app no muera al arrancar.
    let store: Arc<dyn SecureStore> = match store::KeyringStore::new() {
        Ok(store) => Arc::new(store),
        Err(_) => {
            eprintln!("relay: keyring no disponible; sesión de Google solo en memoria");
            Arc::new(store::MemoryStore::new())
        }
    };

    Ok(AppState {
        ctx,
        runner,
        store,
        oauth: oauth::GoogleOAuth::new(),
        active_child: Arc::new(tokio::sync::Mutex::new(None)),
        list_chain: Arc::new(tokio::sync::Mutex::new(())),
        list_running: Arc::new(std::sync::atomic::AtomicBool::new(false)),
        oauth_cancel: Arc::new(tokio::sync::Mutex::new(None)),
    })
}

/// Modo diagnóstico QA: imprime el snapshot (--env o --smoke) y sale 0.
async fn run_qa_mode(app: &tauri::App) -> Result<bool, Box<dyn std::error::Error>> {
    if !qa_enabled() {
        return Ok(false);
    }
    let args: Vec<String> = std::env::args().collect();
    let smoke = args.iter().any(|a| a == QA_FLAG);
    let env_mode = args.iter().any(|a| a == ENV_FLAG);
    if !smoke && !env_mode {
        return Ok(false);
    }

    let state = app.state::<AppState>();
    let snapshot = commands::env_snapshot_for_state(&state).await;
    let mut output = serde_json::to_string_pretty(&snapshot)?;
    if env_mode {
        if let Some(keys) = config::config_keys(&state.ctx) {
            output = format!("{output}\nconfigKeys: {keys}");
        }
    }
    println!("{output}");
    app.handle().exit(0);
    Ok(true)
}

pub fn run() {
    let builder = tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            commands::env_check,
            commands::auth_start,
            commands::auth_logout,
            commands::spotify_configure,
            commands::ytmusic_oauth_start,
            commands::ytmusic_oauth_cancel,
            commands::ytmusic_login_start,
            commands::ytmusic_login_cancel,
            commands::ytmusic_setup,
            commands::open_external,
            sync::sync_start,
            sync::sync_cancel,
            commands::export_open,
            commands::files_not_found,
            commands::list_spotify,
            commands::list_ytmusic,
            commands::list_tidal_playlists,
        ])
        .setup(|app| {
            let state = build_state(app)?;
            app.manage(state);
            let exit_early = tauri::async_runtime::block_on(run_qa_mode(app))?;
            if exit_early {
                return Ok(());
            }
            // Ventana sin marco: la titlebar de la UI es la barra real
            // (drag + botones min/max/close vía window.relay).
            let _window = tauri::WebviewWindowBuilder::new(
                app,
                "main",
                tauri::WebviewUrl::App("index.html".into()),
            )
            .title("Relay")
            .inner_size(980.0, 700.0)
            .min_inner_size(980.0, 700.0)
            .resizable(true)
            .center()
            .decorations(false)
            .background_color(tauri::window::Color(8, 8, 9, 255))
            .build()?;
            Ok(())
        });

    builder
        .run(tauri::generate_context!())
        .expect("error al arrancar Relay");
}
