//! Proceso del motor Python (port de `runPython`/`killChild` de
//! `electron/main.js`): spawn, pump de líneas stdout+stderr con el
//! manejo de `\r` de tqdm y cancelación con kill del árbol de procesos
//! (taskkill /T en Windows, kill del grupo en POSIX).
//!
//! Contrato shell↔engine (fase 3): el motor emite NDJSON por stdout
//! (`{"type": "progress"|"summary"|"playlist"|"favorites", ...}`) y texto
//! humano a stderr; ``commands.rs`` parsea los eventos y reemite a la UI
//! el contrato legacy (``SUMMARY <json>`` / ``PROGRESS m t n``, design D2).

use std::collections::HashMap;
use std::io::{BufReader, Read};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};

use tokio::sync::oneshot;

/// Cómo se invoca el motor: Python del venv (dev) o binario empaquetado
/// (PyInstaller, que no acepta `-m`/`-c`).
#[derive(Debug, Clone)]
pub enum Engine {
    /// `python -m <module> <args...>`
    DevPython(PathBuf),
    /// `<engine> <module> <args...>` (relay-core launcher)
    Packaged(PathBuf),
}

/// Resultado de una corrida, mismo contrato que `runPython` de main.js.
#[derive(Debug, Clone)]
pub struct RunResult {
    pub ok: bool,
    pub code: i32,
    pub error: Option<String>,
}

/// Handle para matar el proceso activo desde `sync:cancel`. Solo necesita
/// el pid: en Windows `taskkill /T` cubre el árbol; en POSIX el spawn usa
/// process_group(0) y `kill(-pid)` mata el grupo.
#[derive(Debug)]
pub struct ChildHandle {
    pub pid: u32,
    kill_requested: Arc<AtomicBool>,
}

impl ChildHandle {
    pub fn kill(&self) {
        self.kill_requested.store(true, Ordering::SeqCst);
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            let _ = Command::new("taskkill")
                .args(["/pid", &self.pid.to_string(), "/T", "/F"])
                .creation_flags(CREATE_NO_WINDOW)
                .spawn();
        }
        #[cfg(not(windows))]
        {
            let _ = unsafe { libc::kill(-(self.pid as i32), libc::SIGKILL) };
        }
    }
}

#[derive(Clone)]
pub struct Runner {
    pub engine: Engine,
    pub project_root: PathBuf,
    pub session_dir: PathBuf,
}

impl Runner {
    /// Resuelve el Python del venv del proyecto (misma lógica que
    /// `PYTHON` en main.js): `.venv/Scripts/python.exe` → `.venv/bin/python`
    /// → `python` en PATH.
    pub fn dev(project_root: PathBuf, session_dir: PathBuf) -> Self {
        let venv_win = project_root.join(".venv").join("Scripts").join("python.exe");
        let venv_unix = project_root.join(".venv").join("bin").join("python");
        let python = std::env::var("RELAY_PYTHON")
            .map(PathBuf::from)
            .unwrap_or_else(|_| {
                if venv_win.exists() {
                    venv_win
                } else if venv_unix.exists() {
                    venv_unix
                } else {
                    PathBuf::from("python")
                }
            });
        Self {
            engine: Engine::DevPython(python),
            project_root,
            session_dir,
        }
    }

    pub fn packaged(engine: PathBuf, project_root: PathBuf, session_dir: PathBuf) -> Self {
        Self {
            engine: Engine::Packaged(engine),
            project_root,
            session_dir,
        }
    }

    /// `["-m", module, ...args]` en dev; `[module, ...args]` empaquetado.
    pub fn module_args(&self, module: &str, args: &[String]) -> Vec<String> {
        match &self.engine {
            Engine::DevPython(_) => {
                let mut out = vec!["-m".to_string(), module.to_string()];
                out.extend(args.iter().cloned());
                out
            }
            Engine::Packaged(_) => {
                let mut out = vec![module.to_string()];
                out.extend(args.iter().cloned());
                out
            }
        }
    }

    pub fn engine_display(&self) -> String {
        match &self.engine {
            Engine::DevPython(p) => p.display().to_string(),
            Engine::Packaged(p) => p.display().to_string(),
        }
    }

    /// `pythonOk` del snapshot: false si no hay .venv del proyecto.
    pub fn python_ok(&self) -> bool {
        match &self.engine {
            Engine::DevPython(p) => p != &PathBuf::from("python"),
            Engine::Packaged(_) => true,
        }
    }

    /// Corre el motor con el pump de líneas de main.js. `active` recibe el
    /// handle durante la corrida (para `sync:cancel`); se limpia al terminar.
    #[allow(clippy::too_many_arguments)]
    pub async fn run(
        &self,
        args: &[String],
        extra_env: &HashMap<String, String>,
        timeout_ms: u64,
        active: &Arc<tokio::sync::Mutex<Option<Arc<ChildHandle>>>>,
        on_line: Arc<dyn Fn(String) + Send + Sync>,
    ) -> RunResult {
        let mut cmd = Command::new(match &self.engine {
            Engine::DevPython(p) => p,
            Engine::Packaged(p) => p,
        });
        cmd.args(args);
        cmd.current_dir(&self.project_root);
        cmd.env("PYTHONIOENCODING", "utf-8");
        cmd.env("PYTHONUTF8", "1");
        cmd.env("PYTHONUNBUFFERED", "1");
        cmd.env("RELAY_SESSION_DIR", &self.session_dir);
        for (k, v) in extra_env {
            cmd.env(k, v);
        }
        cmd.stdout(Stdio::piped());
        cmd.stderr(Stdio::piped());
        cmd.stdin(Stdio::null());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }
        #[cfg(not(windows))]
        {
            use std::os::unix::process::CommandExt;
            cmd.process_group(0); // kill(-pid) mata el grupo entero
        }

        let mut child = match cmd.spawn() {
            Ok(child) => child,
            Err(err) => {
                return RunResult {
                    ok: false,
                    code: -1,
                    error: Some(err.to_string()),
                };
            }
        };

        let pid = child.id();
        let kill_requested = Arc::new(AtomicBool::new(false));
        let handle = Arc::new(ChildHandle {
            pid,
            kill_requested: kill_requested.clone(),
        });
        *active.lock().await = Some(handle.clone());

        let stdout = child.stdout.take();
        let stderr = child.stderr.take();
        let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel::<String>();
        let tx_out = tx.clone();
        let tx_err = tx.clone();
        drop(tx); // el canal se cierra cuando ambos pipes terminan
        if let Some(out) = stdout {
            let lines = on_line.clone();
            std::thread::spawn(move || pump_stream(out, tx_out, lines));
        }
        if let Some(err) = stderr {
            let lines = on_line.clone();
            std::thread::spawn(move || pump_stream(err, tx_err, lines));
        }

        // Waiter: mantiene el Child y entrega el exit code. kill() nunca
        // toca este Child: trabaja solo con el pid (taskkill / kill -pid).
        let (wait_tx, mut wait_rx) = oneshot::channel::<i32>();
        {
            let mut child = child;
            std::thread::spawn(move || {
                let code = child.wait().map(|s| s.code().unwrap_or(-1)).unwrap_or(-1);
                let _ = wait_tx.send(code);
            });
        }

        let timed_out = Arc::new(AtomicBool::new(false));
        let timer = if timeout_ms > 0 {
            let timed_out = timed_out.clone();
            let handle = handle.clone();
            Some(tokio::spawn(async move {
                tokio::time::sleep(Duration::from_millis(timeout_ms)).await;
                timed_out.store(true, Ordering::SeqCst);
                handle.kill();
            }))
        } else {
            None
        };

        // Espera el exit code; mientras tanto consume líneas (el exit puede
        // llegar antes de que los pipes terminen de fluir).
        let mut exit_code = None;
        loop {
            tokio::select! {
                maybe_line = rx.recv() => {
                    match maybe_line {
                        Some(line) => on_line(line),
                        None => {
                            // ambos pipes cerrados: queda solo el exit code
                            if exit_code.is_none() {
                                exit_code = (&mut wait_rx).await.ok();
                            }
                            break;
                        }
                    }
                }
                code = &mut wait_rx => {
                    exit_code = Some(code.unwrap_or(-1));
                    break;
                }
            }
        }
        if let Some(t) = timer {
            t.abort();
        }

        // Drena líneas tardías: el exit puede adelantarse al flush del pipe.
        let drain_deadline = Instant::now() + Duration::from_secs(2);
        loop {
            match rx.try_recv() {
                Ok(line) => on_line(line),
                Err(tokio::sync::mpsc::error::TryRecvError::Empty) => {
                    if Instant::now() > drain_deadline {
                        break;
                    }
                    tokio::time::sleep(Duration::from_millis(10)).await;
                }
                Err(_) => break, // desconectado
            }
        }
        let _ = (&mut wait_rx).await; // cierre definitivo (sin zombies)

        if active.lock().await.as_ref().map(|h| h.pid) == Some(pid) {
            *active.lock().await = None;
        }

        let code = exit_code.unwrap_or(-1);
        let cancelled = kill_requested.load(Ordering::SeqCst);
        let error = if cancelled {
            if timed_out.load(Ordering::SeqCst) {
                Some(format!(
                    "El proceso no respondió en {}s",
                    timeout_ms / 1000
                ))
            } else {
                Some("Proceso cancelado".to_string())
            }
        } else if code != 0 {
            Some(format!("El proceso terminó con código {code}"))
        } else {
            None
        };
        RunResult {
            ok: code == 0 && !cancelled,
            code,
            error,
        }
    }
}

/// Pump de un pipe hacia el canal de líneas, replicando `pump` de main.js:
/// - separa por `\n`, quita el `\r` final;
/// - una línea con `\r` embebido conserva solo la cola posterior al último
///   `\r` (la barra tqdm se sobreescribe) y se descarta si queda vacía o
///   contiene el marcador de barra `%|`;
/// - el buffer parcial con `\r` y `%|` conserva solo lo posterior al último
///   `\r` (barras que solo usan `\r`, sin `\n`);
/// - al cerrar el pipe, el resto del buffer se emite si no está vacío.
fn pump_stream<R: Read>(
    mut reader: R,
    tx: tokio::sync::mpsc::UnboundedSender<String>,
    on_line: Arc<dyn Fn(String) + Send + Sync>,
) {
    let mut buf_reader = BufReader::new(&mut reader);
    let mut buf = String::new();
    let mut chunk = [0u8; 4096];
    loop {
        match buf_reader.read(&mut chunk) {
            Ok(0) | Err(_) => break,
            Ok(n) => {
                buf.push_str(&String::from_utf8_lossy(&chunk[..n]));
                let mut idx = buf.find('\n');
                while let Some(pos) = idx {
                    let line = buf.drain(..=pos).collect::<String>();
                    emit_line(line, &tx, &on_line);
                    idx = buf.find('\n');
                }
                // Barras que solo usan \r (sin \n) nunca deben acumularse.
                if let Some(last_cr) = buf.rfind('\r') {
                    if buf.contains("%|") {
                        buf = buf.split_off(last_cr + 1);
                    }
                }
            }
        }
    }
    // Flush del cierre: mismo comportamiento que main.js.
    let rest = buf.trim().to_string();
    if !rest.is_empty() {
        emit_line(rest, &tx, &on_line);
    }
}

fn emit_line(
    line: String,
    tx: &tokio::sync::mpsc::UnboundedSender<String>,
    on_line: &Arc<dyn Fn(String) + Send + Sync>,
) {
    let mut line = line;
    // Node corta antes del \n y luego hace replace(/\r$/): el \r final de
    // una línea CRLF se quita ANTES de mirar los \r embebidos.
    if line.ends_with('\n') {
        line.pop();
    }
    if line.ends_with('\r') {
        line.pop();
    }
    if line.contains('\r') {
        // La barra tqdm se sobreescribe con \r: conservar solo lo posterior
        // al último \r (puede arrastrar el SUMMARY en el mismo chunk).
        let tail = line.rsplit('\r').next().unwrap_or("").to_string();
        if tail.trim().is_empty() || tail.contains("%|") {
            return;
        }
        line = tail;
    }
    // El canal se clausura cuando el proceso muere; ignorar envíos fallidos.
    let _ = tx.send(line.clone());
    on_line(line);
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;
    use std::sync::Mutex as StdMutex;

    fn pump(input: &[u8]) -> Vec<String> {
        let (tx, _rx) = tokio::sync::mpsc::unbounded_channel::<String>();
        let lines = Arc::new(StdMutex::new(Vec::<String>::new()));
        let on_line: Arc<dyn Fn(String) + Send + Sync> = {
            let lines = lines.clone();
            Arc::new(move |l: String| lines.lock().unwrap().push(l))
        };
        pump_stream(Cursor::new(input.to_vec()), tx, on_line);
        let out = lines.lock().unwrap().clone();
        out
    }

    #[test]
    fn splits_lines_and_strips_crlf() {
        assert_eq!(pump(b"primera\r\nsegunda\r\n"), vec!["primera", "segunda"]);
    }

    #[test]
    fn keeps_tail_after_tqdm_carriage_returns() {
        // Barra tqdm con \r seguida de una línea normal en el mismo chunk.
        assert_eq!(
            pump(b"10%|##      | 1/10 [00:01<00:09]\rreal\r\n"),
            vec!["real"]
        );
    }

    #[test]
    fn skips_pure_progress_lines() {
        assert_eq!(pump(b"0%|          | 0/10 [00:00<?, ?it/s]\r"), Vec::<String>::new());
    }

    #[test]
    fn flushes_remainder_without_newline() {
        assert_eq!(pump(b"sin salto"), vec!["sin salto"]);
    }

    #[test]
    fn keeps_summary_even_when_mixed_with_progress() {
        // El SUMMARY puede arrastrarse en el mismo chunk que una barra;
        // la línea real termina en \r\n (el pump corta por \n).
        assert_eq!(
            pump(b"99%|######### | 99/100 [01:00<00:01]\rSUMMARY {\"ok\":true}\r\n"),
            vec!["SUMMARY {\"ok\":true}"]
        );
    }

    #[test]
    fn module_args_differ_by_engine() {
        let dir = PathBuf::from(".");
        let dev = Runner::dev(dir.clone(), dir.clone());
        assert_eq!(
            dev.module_args("spotify_to_tidal", &["--spotify-list".into()]),
            vec!["-m", "spotify_to_tidal", "--spotify-list"]
        );
        let pkg = Runner::packaged(PathBuf::from("relay-core.exe"), dir.clone(), dir.clone());
        assert_eq!(
            pkg.module_args("spotify_to_tidal", &["--spotify-list".into()]),
            vec!["spotify_to_tidal", "--spotify-list"]
        );
    }

    #[test]
    fn python_ok_false_without_venv() {
        // Sin .venv del proyecto, el engine cae a "python" de PATH y
        // pythonOk debe ser false (mismo contrato que main.js).
        let runner = Runner {
            engine: Engine::DevPython(PathBuf::from("python")),
            project_root: PathBuf::from("."),
            session_dir: PathBuf::from("."),
        };
        assert!(!runner.python_ok());
        let runner = Runner {
            engine: Engine::DevPython(PathBuf::from(".venv/Scripts/python.exe")),
            ..runner
        };
        assert!(runner.python_ok());
    }
}
