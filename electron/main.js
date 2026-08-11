/* ============================================================
   Relay - proceso principal de Electron
   - Ventana de la app (carga desktop-ui/index.html)
   - Bridge al CLI real: spawn del Python del .venv del proyecto
   - IPC: env:check, auth:start, sync:start/cancel, export:open
   - Botones de ventana (min/max/close) funcionales
   ============================================================ */

"use strict";

const { app, BrowserWindow, ipcMain, shell } = require("electron");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const { latestNotFoundFile } = require("./not-found-files.js");
const TidalCopy = require("../desktop-ui/tt-copy.js");

// No añadimos dependencias extra: parseo YAML mínimo por nuestra cuenta.
const parseConfigYml = (() => {
  // Parser YAML lo suficientemente bueno para example_config.yml: claves planas
  // y un bloque spotify: indentado. No soporta listas anidadas (no las usamos).
  return (text) => {
    const out = {};
    let section = null;
    for (const raw of text.split(/\r?\n/)) {
      const line = raw.trimEnd();
      if (!line.trim() || line.trim().startsWith("#")) continue;
      const indent = line.length - line.trimStart().length;
      const [key, ...rest] = line.split(":");
      let value = rest.join(":").trim();
      // yaml.safe_load ignora comentarios inline FUERA de comillas; el # solo
      // corta cuando no está dentro de quotes y va precedido de espacio (o es
      // el primer carácter: "key: # nota" es un comentario -> valor vacío).
      let inQuote = null;
      let hashIdx = -1;
      for (let i = 0; i < value.length; i++) {
        const ch = value[i];
        if (inQuote) {
          if (ch === inQuote) inQuote = null;
        } else if (ch === '"' || ch === "'") {
          inQuote = ch;
        } else if (ch === "#" && (i === 0 || value[i - 1] === " ")) {
          hashIdx = i;
          break;
        }
      }
      if (hashIdx >= 0) value = value.slice(0, hashIdx).trim();
      if (indent === 0) {
        section = key.trim();
        out[section] = out[section] || {};
        if (value) out[section]._value = value;
      } else if (section && value) {
        const k = key.trim();
        let v = value;
        if ((v.startsWith('"') && v.endsWith('"')) || (v.startsWith("'") && v.endsWith("'"))) {
          v = v.slice(1, -1);
        } else if (v === "True" || v === "true") v = true;
        else if (v === "False" || v === "false") v = false;
        out[section][k] = v;
      }
    }
    return out;
  };
})();

const PROJECT_ROOT = path.resolve(__dirname, "..");
const DESKTOP_UI = path.join(PROJECT_ROOT, "desktop-ui", "index.html");
const PYTHON = fs.existsSync(path.join(PROJECT_ROOT, ".venv", "Scripts", "python.exe"))
  ? path.join(PROJECT_ROOT, ".venv", "Scripts", "python.exe")
  : fs.existsSync(path.join(PROJECT_ROOT, ".venv", "bin", "python"))
    ? path.join(PROJECT_ROOT, ".venv", "bin", "python")
    : "python";

// Los modos QA (--shot / --env) solo se activan con RELAY_QA=1 explícito.
const QA_ENABLED = process.env.RELAY_QA === "1";

/* Directorio de sesión de la app (política de credenciales):
   los caches de Spotify y las sesiones de Tidal viven acá durante la
   corrida y se borran al cerrar la app (RELAY_SESSION_DIR). */
let sessionDirCache = null;
function sessionDir() {
  if (!sessionDirCache) {
    sessionDirCache = path.join(app.getPath("userData"), "sessions");
  }
  return sessionDirCache;
}

let mainWindow = null;
let activeChild = null; // proceso python en curso (auth o sync)

/* ---------- Ventana ---------- */
function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1180,
    height: 880,
    minWidth: 980,
    minHeight: 700,
    backgroundColor: "#080809",
    autoHideMenuBar: true,
    // Sin marco nativo: la titlebar de la UI es la barra de título real
    // (drag + botones min/max/close ya funcionan vía IPC).
    frame: false,
    title: "Relay",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
    },
  });
  mainWindow.loadFile(DESKTOP_UI);

  // Hardening: la ventana nunca navega fuera del HTML local; cualquier
  // enlace externo (http/https) abre en el navegador del sistema.
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  mainWindow.webContents.on("will-navigate", (event, url) => {
    if (url !== mainWindow.webContents.getURL()) event.preventDefault();
  });

  // Modo captura para QA: --shot [archivo.png] [--route tt]
  if (QA_ENABLED && process.argv.includes("--shot")) {
    mainWindow.webContents.once("did-finish-load", () => {
      setTimeout(async () => {
        try {
          // --route <ruta>: selecciona la ruta antes de capturar (QA).
          const routeIdx = process.argv.indexOf("--route");
          if (routeIdx >= 0 && process.argv[routeIdx + 1]) {
            await mainWindow.webContents.executeJavaScript(
              `selectRoute(${JSON.stringify(process.argv[routeIdx + 1])}); true;`
            );
          }
          const img = await mainWindow.webContents.capturePage();
          const dest = path.resolve(
            __dirname,
            process.argv[process.argv.indexOf("--shot") + 1] || "shot-electron.png"
          );
          fs.writeFileSync(dest, img.toPNG());
          console.log("shot written:", dest);
        } catch (e) {
          console.error("shot failed:", e);
        }
        app.exit(0);
      }, 2200);
    });
  }
}

/* ---------- Utilidades ---------- */
function runPython(args, { onLine, cwd = PROJECT_ROOT, timeoutMs = 0 } = {}) {
  return new Promise((resolve) => {
    const child = spawn(PYTHON, args, {
      cwd,
      windowsHide: true,
      detached: process.platform !== "win32",
      env: {
        ...process.env,
        PYTHONIOENCODING: "utf-8",
        PYTHONUTF8: "1",
        // stdout de Python en modo pipe queda block-buffered (8KB) y las
        // líneas del log llegan en ráfagas o al cierre; unbuffered hace
        // que TODO fluya en vivo (los SUMMARY ya van a stderr).
        PYTHONUNBUFFERED: "1",
        RELAY_SESSION_DIR: sessionDir(),
      },
    });
    activeChild = child;
    let timedOut = false;
    const timer =
      timeoutMs > 0
        ? setTimeout(() => {
            timedOut = true;
            killChild(child);
          }, timeoutMs)
        : null;

    let buf = "";
    const pump = (chunk) => {
      buf += chunk;
      let idx;
      while ((idx = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, idx).replace(/\r$/, "");
        buf = buf.slice(idx + 1);
        if (line.includes("\r")) {
          // La barra tqdm se sobreescribe con \r: conservar solo lo
          // posterior al último \r (puede arrastrar el SUMMARY en el mismo
          // chunk — descartarlo rompería el contrato D2).
          const tail = line.slice(line.lastIndexOf("\r") + 1);
          if (!tail.trim() || tail.includes("%|")) continue;
          if (onLine) onLine(tail);
          continue;
        }
        if (onLine) onLine(line);
      }
      // Barras de progreso que solo usan \r (sin \n) nunca deben
      // acumularse: conservamos solo lo posterior al último \r.
      const lastCr = buf.lastIndexOf("\r");
      if (lastCr >= 0 && buf.includes("%|")) {
        buf = buf.slice(lastCr + 1);
      }
    };
    child.stdout.on("data", pump);
    child.stderr.on("data", pump);

    child.on("error", (err) => {
      // Spawn fallido (p.ej. python no encontrado): limpiar YA, sin depender
      // del close posterior (Node emite close tras error, pero no apostamos).
      if (activeChild === child) activeChild = null;
      if (timer) clearTimeout(timer);
      resolve({ ok: false, code: -1, error: err.message });
    });
    child.on("close", (code) => {
      if (activeChild === child) activeChild = null;
      if (timer) clearTimeout(timer);
      if (buf.trim() && onLine) onLine(buf.trim());
      resolve(
        timedOut
          ? {
              ok: false,
              code: code ?? -1,
              error: `El proceso no respondió en ${Math.round(timeoutMs / 1000)}s`,
            }
          : { ok: code === 0, code }
      );
    });
  });
}

/* Envío seguro al renderer: nunca hacer .send() sobre un webContents
   destruido (cerrar la ventana a mitad de auth/sync no debe crashear
   el proceso principal). */
function sendToRenderer(event, channel, payload) {
  if (!event.sender.isDestroyed()) {
    event.sender.send(channel, payload);
  }
}

/* Mata el proceso Python y su árbol: en Windows taskkill /T cubre los
   subprocesos que el CLI haya spawnado (child.kill() solo mata el
   directo); en POSIX el spawn usa detached:true y -pid mata el grupo. */
function killChild(child) {
  if (!child || child.killed) return;
  if (process.platform === "win32") {
    try {
      spawn("taskkill", ["/pid", String(child.pid), "/T", "/F"]);
    } catch { /* best effort */ }
  } else {
    try {
      process.kill(-child.pid, "SIGKILL");
    } catch { /* best effort */ }
  }
  try { child.kill(); } catch { /* best effort */ }
}

/* ---------- IPC: listado real de playlists de YouTube Music ---------- */
const PLAYLIST_RE = /^\s*(★| )\s+(\S+)\s+(\d+)\s+tracks?\s+(.+)$/;

ipcMain.handle("list:ytmusic", async () => {
  if (activeChild) return { ok: false, error: "Ya hay un proceso en curso" };
  const lines = [];
  const result = await runPython(["-m", "spotify_to_tidal", "--ytmusic-list"], {
    timeoutMs: 3 * 60 * 1000,
    onLine: (line) => lines.push(line),
  });
  if (!result.ok) {
    // El mensaje real del CLI (stderr) llega dentro de `lines`; usarlo como detalle.
    const detail = lines.find((l) => l.trim() && !PLAYLIST_RE.test(l)) || result.error;
    return {
      ok: false,
      error: detail ? `Código ${result.code}: ${detail}` : `Código ${result.code}`,
    };
  }

  const items = [];
  for (const line of lines) {
    const m = line.match(PLAYLIST_RE);
    if (m) {
      items.push({
        id: m[2],
        count: parseInt(m[3], 10),
        name: m[4].trim(),
        liked: m[1] === "★",
      });
    }
  }
  return { ok: true, items };
});

/* ---------- IPC: listado real de playlists de una cuenta Tidal ----------
   (ruta tt): el CLI imprime favoritos primero y luego cada playlist en el
   mismo formato PLAYLIST_RE; la línea de favoritos se marca con ★.

   La UI pide origen y destino en paralelo (Promise.all) pero runPython solo
   admite un proceso activo a la vez: los listados se encolan en una cadena
   en vez de chocar con "Ya hay un proceso en curso". El guard activo sigue
   protegiendo contra otros procesos (sync/auth). */
let tidalListChain = Promise.resolve();
let tidalListRunning = false;

/* Lista una cuenta Tidal con su propio proceso Python; nunca lanza: ante
   cualquier fallo interno devuelve { ok: false, error }. */
async function runTidalListAccount(account) {
  tidalListRunning = true;
  try {
    const lines = [];
    const result = await runPython(
      [
        "-m", "spotify_to_tidal",
        "--tidal-list-playlists",
        "--tidal-session-file", TidalCopy.SESSION_FILES[account],
      ],
      {
        timeoutMs: 3 * 60 * 1000,
        onLine: (line) => lines.push(line),
      }
    );
    return { result, lines };
  } catch (e) {
    return { ok: false, error: e && e.message ? e.message : String(e) };
  } finally {
    tidalListRunning = false;
  }
}

/* ---------- IPC: listado real de playlists de Spotify ----------
   (ruta st, F1b): el CLI imprime una playlist por línea en el mismo
   formato PLAYLIST_RE; sin estrella (los favoritos no son una playlist
   de Spotify, se sincronizan aparte con --sync-favorites). */
ipcMain.handle("list:spotify", async () => {
  if (activeChild) return { ok: false, error: "Ya hay un proceso en curso" };
  const lines = [];
  const result = await runPython(["-m", "spotify_to_tidal", "--spotify-list"], {
    timeoutMs: 3 * 60 * 1000,
    onLine: (line) => lines.push(line),
  });
  if (!result.ok) {
    const detail = lines.find((l) => l.trim() && !PLAYLIST_RE.test(l)) || result.error;
    return {
      ok: false,
      error: detail ? `Código ${result.code}: ${detail}` : `Código ${result.code}`,
    };
  }

  const items = [];
  for (const line of lines) {
    const m = line.match(PLAYLIST_RE);
    if (m) {
      items.push({
        id: m[2],
        count: parseInt(m[3], 10),
        name: m[4].trim(),
      });
    }
  }
  return { ok: true, items };
});

/* ---------- IPC: listado real de playlists de una cuenta Tidal ----------
   (ruta tt): el CLI imprime favoritos primero y luego cada playlist en el
   mismo formato PLAYLIST_RE; la línea de favoritos se marca con ★. */
ipcMain.handle("list:tidal-playlists", async (_event, account) => {
  if (account !== "source" && account !== "target") {
    return { ok: false, error: "Cuenta inválida" };
  }
  if (activeChild && !tidalListRunning) {
    return { ok: false, error: "Ya hay un proceso en curso" };
  }
  const job = tidalListChain.then(() => runTidalListAccount(account));
  tidalListChain = job.then(
    () => {},
    () => {}
  );
  const out = await job;
  if (!out.result) return out; // fallo interno de la corrida

  const { result, lines } = out;
  if (!result.ok) {
    // El mensaje real del CLI (stderr) llega dentro de `lines`; usarlo como detalle.
    const detail = lines.find((l) => l.trim() && !PLAYLIST_RE.test(l)) || result.error;
    return {
      ok: false,
      error: detail ? `Código ${result.code}: ${detail}` : `Código ${result.code}`,
    };
  }

  const items = [];
  for (const line of lines) {
    const m = line.match(PLAYLIST_RE);
    if (!m) continue;
    const isFavorites = m[1] === "★";
    items.push({
      id: isFavorites ? "favorites" : m[2],
      count: parseInt(m[3], 10),
      name: isFavorites ? "Mis favoritos" : m[4].trim(),
      isFavorites,
    });
  }
  return { ok: true, items };
});

/* Chequeo per-account de sesiones (REQ-107/D8): el CLI de copia usa
   .session_source.yml/.session_target.yml; st/yt usan .session.yml;
   Spotify usa .cache-<username> (spotipy). El viejo chequeo del
   directorio .cache estaba muerto (F8) y desaparece. */
function envSnapshot() {
  const configPath = path.join(PROJECT_ROOT, "config.yml");
  let cfg = {};
  let spotifyOk = false;
  if (fs.existsSync(configPath)) {
    try {
      cfg = parseConfigYml(fs.readFileSync(configPath, "utf8"));
      const s = cfg.spotify || {};
      spotifyOk = Boolean(
        s.client_id && s.client_secret &&
        s.client_id !== "your_client_id" && s.client_secret !== "your_client_secret"
      );
    } catch { spotifyOk = false; }
  }
  // G3/UI-4: "Conectado" debe reflejar el archivo que el sync realmente va
  // a resolver (ytmusic.headers_file, default .ytmusic_headers.json) y, para
  // oauth.json, que client_id/client_secret existan en config.yml.
  const yt = cfg.ytmusic || {};
  const rawHeaders = yt.headers_file;
  const ytHeaders = typeof rawHeaders === "string" && rawHeaders.trim()
    ? rawHeaders.trim()
    : ".ytmusic_headers.json";
  const cid = typeof yt.client_id === "string" ? yt.client_id.trim() : "";
  const csec = typeof yt.client_secret === "string" ? yt.client_secret.trim() : "";
  const ytCreds = Boolean(
    cid && csec && cid !== "your_client_id" && csec !== "your_client_secret"
  );
  // El backend resuelve Path(headers_file) directo (acepta rutas absolutas)
  // y detecta OAuth por el basename (auth.py: "oauth.json" in path.name).
  const ytPath = path.isAbsolute(ytHeaders) ? ytHeaders : path.join(PROJECT_ROOT, ytHeaders);
  const ytIsOAuth = path.basename(ytHeaders).includes("oauth.json");
  let ytOk = false;
  try { ytOk = fs.statSync(ytPath).isFile() && (!ytIsOAuth || ytCreds); }
  catch { ytOk = false; }

  let dirEntries = [];
  try {
    dirEntries = [
      ...fs.readdirSync(PROJECT_ROOT),
      ...fs.readdirSync(sessionDir()),
    ];
  } catch { dirEntries = []; }
  const sessions = TidalCopy.checkSessions({
    exists: (f) =>
      fs.existsSync(path.join(sessionDir(), f)) ||
      fs.existsSync(path.join(PROJECT_ROOT, f)),
    dirEntries,
  });

  return {
    pythonOk: PYTHON !== "python", // false si no hay .venv del proyecto
    pythonPath: PYTHON,
    configPath,
    spotifyOk,
    spotifyToken: sessions.spotifyToken,
    tidalSource: sessions.tidalSource,
    tidalTarget: sessions.tidalTarget,
    tidalSession: sessions.tidalSession,
    ytmusicOk: ytOk,
    projectRoot: PROJECT_ROOT,
    notFoundFile: latestNotFoundFile(PROJECT_ROOT),
  };
}

/* ---------- IPC: entorno ---------- */
ipcMain.handle("env:check", () => envSnapshot());

/* Diagnóstico de claves (sin valores) para depurar el parser */
function configKeys() {
  const p = path.join(PROJECT_ROOT, "config.yml");
  if (!fs.existsSync(p)) return null;
  const cfg = parseConfigYml(fs.readFileSync(p, "utf8"));
  return Object.fromEntries(
    Object.entries(cfg).map(([k, v]) => [k, typeof v === "object" ? Object.keys(v) : v])
  );
}

/* ---------- IPC: autenticación real ---------- */
ipcMain.handle("auth:start", async (event, service, options) => {
  if (activeChild) return { ok: false, error: "Ya hay un proceso en curso" };
  const snippets = {
    spotify: [
      "-c",
      "from spotify_to_tidal.config.loader import load_config; "
      + "from spotify_to_tidal.providers.spotify import open_spotify_session; "
      + "open_spotify_session(load_config().spotify); "
      + "print('AUTH_OK spotify')",
    ],
    // D7: cada cuenta de la copia usa su propio archivo de sesión
    // (.session_source.yml / .session_target.yml); sin cuenta -> .session.yml
    tidal: ["-c", TidalCopy.tidalAuthSnippet(options && options.account)],
    ytmusic: ["-m", "spotify_to_tidal", "--ytmusic-oauth"],
  };
  if (!snippets[service]) return { ok: false, error: "Servicio desconocido" };

  if (service === "ytmusic") {
    // G2: validar credenciales ANTES de spawnear. Sin ellas el CLI haría
    // input()/getpass() sobre un pipe abierto y colgaría 5 minutos.
    let yt = {};
    try {
      const cfgPath = path.join(PROJECT_ROOT, "config.yml");
      if (fs.existsSync(cfgPath)) {
        yt = parseConfigYml(fs.readFileSync(cfgPath, "utf8")).ytmusic || {};
      }
    } catch { yt = {}; }
    const cid = typeof yt.client_id === "string" ? yt.client_id.trim() : "";
    const csec = typeof yt.client_secret === "string" ? yt.client_secret.trim() : "";
    if (!cid || !csec || cid === "your_client_id" || csec === "your_client_secret") {
      return {
        ok: false,
        error:
          "Falta client_id/client_secret en config.yml (sección ytmusic). " +
          "Añade ambos valores al bloque ytmusic y reintenta.",
      };
    }
  }

  let lastLine = null;
  const result = await runPython(snippets[service], {
    timeoutMs: 5 * 60 * 1000,
    onLine: (line) => {
      if (line.includes("AUTH_OK")) return;
      lastLine = line;
      sendToRenderer(event, "auth:line", line);
    },
  });
  if (result.ok && service === "ytmusic") {
    // --ytmusic-oauth crea oauth.json; confirmar su existencia
    const ok = fs.existsSync(path.join(PROJECT_ROOT, "oauth.json")) ||
      fs.existsSync(path.join(PROJECT_ROOT, ".ytmusic_headers.json"));
    return { ok, error: ok ? null : "OAuth terminado pero no se encontró oauth.json" };
  }
  return result.ok
    ? { ok: true, error: null }
    : {
        ok: false,
        error: result.error || `El proceso terminó con código ${result.code}`,
        detail: lastLine,
      };
});

/* ---------- IPC: cierre de sesión por servicio ----------
   Borra los archivos de sesión/oauth de una cuenta. Nunca toca
   config.yml (las credenciales de la app de desarrollador se
   conservan; solo se pierde la sesión autorizada). */
ipcMain.handle("auth:logout", (event, service, options) => {
  const account = options && options.account;
  let files = [];
  if (service === "spotify") {
    // spotipy cachea el token en .cache-<usuario>; el .cache.db de
    // match-failures empieza por ".cache." (sin guion) y no se toca.
    try {
      const both = [PROJECT_ROOT, sessionDir()];
      for (const base of both) {
        for (const n of fs.readdirSync(base)) {
          if (n.startsWith(".cache-")) files.push(path.join(base, n));
        }
      }
    } catch {
      files = [];
    }
  } else if (service === "tidal") {
    const name = TidalCopy.sessionFileForAccount(account);
    files = [path.join(PROJECT_ROOT, name), path.join(sessionDir(), name)];
  } else if (service === "ytmusic") {
    // G3 fix: logout también debe borrar el headers_file resuelto por
    // config.yml (puede ser custom), no solo los dos nombres fijos.
    const cfgPath = path.join(PROJECT_ROOT, "config.yml");
    let ytHeaders = ".ytmusic_headers.json";
    try {
      if (fs.existsSync(cfgPath)) {
        const cfg = parseConfigYml(fs.readFileSync(cfgPath, "utf8"));
        const resolvedHeaders = cfg.ytmusic && cfg.ytmusic.headers_file;
        if (typeof resolvedHeaders === "string" && resolvedHeaders.trim()) {
          ytHeaders = resolvedHeaders.trim();
        }
      }
    } catch { /* fallback a los nombres fijos */ }
    files = [".ytmusic_headers.json", "oauth.json"];
    // Contencion: el headers_file custom debe ser relativo al proyecto, sin
    // traversal, y nunca config.yml ni archivos de sesion (evita que un
    // headers_file mal configurado haga que "Cerrar sesion" borre config.yml).
    // Comparaciones case-insensitive + trailing-dot: en NTFS/APFS "CONFIG.YML"
    // o "config.yml." resuelven al mismo archivo real que "config.yml".
    const baseName = path.basename(ytHeaders).toLowerCase().replace(/[. ]+$/, "");
    // Blindaje final por ruta real (realpath): neutraliza 'config.yml/.', 8.3
    // short names (CONFIG~1.YML) y cualquier alias futuro del filesystem.
    let resolvesToProtected = false;
    try {
      const resolvedCustom = fs.realpathSync(path.join(PROJECT_ROOT, ytHeaders)).toLowerCase();
      const resolvedConfig = fs.realpathSync(cfgPath).toLowerCase();
      resolvesToProtected = resolvedCustom === resolvedConfig;
    } catch { /* archivo inexistente: no hay nada que borrar */ }
    const isSafeCustomHeaders =
      baseName !== ".ytmusic_headers.json" && baseName !== "oauth.json" &&
      !path.isAbsolute(ytHeaders) &&
      !ytHeaders.includes("..") &&
      baseName !== "config.yml" &&
      !/^\.session/i.test(baseName) &&
      !resolvesToProtected;
    if (isSafeCustomHeaders) files.push(ytHeaders);
  } else {
    return { ok: false, error: "Servicio desconocido" };
  }

  const removed = [];
  for (const f of files) {
    const full = path.isAbsolute(f) ? f : path.join(PROJECT_ROOT, f);
    try {
      if (fs.existsSync(full) && fs.statSync(full).isFile()) {
        fs.unlinkSync(full);
        removed.push(f);
      }
    } catch (e) {
      return { ok: false, error: `No se pudo borrar ${f}: ${e.message}`, removed };
    }
  }
  return { ok: true, removed };
});

/* ---------- IPC: sincronización real ---------- */
const SYNC_FLAGS = {
  favorites: ["--sync-favorites"],
  all: [],
};

/* Contrato SUMMARY <json> (design D2 / REQ-004): el prefijo sobrevive
   el pump mezclado stdout+stderr; el payload viaja en sync:exit para
   que el renderer tenga el último resumen aunque pierda líneas. */
function parseSummaryLine(line) {
  const m = /^SUMMARY (.+)$/.exec(line);
  if (!m) return null;
  try {
    return JSON.parse(m[1]);
  } catch {
    return null;
  }
}

ipcMain.handle("sync:start", async (event, req) => {
  const { route, options } = req || {};
  if (typeof route !== "string" || !options || typeof options !== "object") {
    return { ok: false, error: "Solicitud de sincronización inválida" };
  }
  if (activeChild) return { ok: false, error: "Ya hay un proceso en curso" };

  const jobs = [];
  if (route === "st") {
    if (options.mode === "reimport") {
      // F1a: reimport de "songs not found" — re-ejecuta las búsquedas
      // sobre el archivo de no encontradas más reciente y agrega los
      // matches de alta confianza a una playlist destino (creada si no
      // existe). Mismo contrato de líneas/SUMMARY que una sync normal.
      const notFoundFile = latestNotFoundFile(PROJECT_ROOT);
      if (!notFoundFile) {
        return { ok: false, error: "No hay archivo de canciones no encontradas" };
      }
      const args = [
        "-m", "spotify_to_tidal.scripts.reimport_not_found",
        "--input", notFoundFile,
      ];
      if (typeof options.playlistName === "string" && options.playlistName.trim()) {
        args.push("--playlist", options.playlistName.trim());
      }
      jobs.push(args);
    } else if (options.mode === "playlists") {
      // F1b: N playlists específicas por id (checkbox list de la ruta st).
      if (!Array.isArray(options.playlistIds) || options.playlistIds.length === 0) {
        return { ok: false, error: "Lista de playlists inválida" };
      }
      jobs.push(["-m", "spotify_to_tidal", "--spotify-playlists", ...options.playlistIds]);
    } else if (options.mode === "uri") {
      if (typeof options.uri !== "string" || !options.uri) return { ok: false, error: "Falta la URI a sincronizar" };
      jobs.push(["-m", "spotify_to_tidal", "--uri", options.uri]);
    } else if (SYNC_FLAGS[options.mode]) {
      jobs.push(["-m", "spotify_to_tidal", ...SYNC_FLAGS[options.mode]]);
    } else {
      // Fail closed: un modo desconocido (o "uri" sin valor) no debe
      // disparar la sincronización completa por defecto.
      return { ok: false, error: `Modo de sincronización desconocido: ${options.mode}` };
    }
  } else if (route === "yt") {
    if (!Array.isArray(options.playlists)) {
      return { ok: false, error: "Lista de playlists inválida" };
    }
    // F2a: modo "analyze" corre --ytmusic-analyze (preview sin tocar la
    // librería Tidal, escribe CSV/TXT); el default es el sync completo.
    // F2c: targetName opcional → --ytmusic-target-name en cada job.
    const flag = options.mode === "analyze" ? "--ytmusic-analyze" : "--ytmusic-sync";
    const targetArgs =
      typeof options.targetName === "string" && options.targetName.trim()
        ? ["--ytmusic-target-name", options.targetName.trim()]
        : [];
    for (const id of options.playlists || []) {
      if (typeof id !== "string" || !id) continue;
      if (id === "LM" && options.mode !== "analyze") {
        jobs.push(["-m", "spotify_to_tidal", "--ytmusic-liked", ...targetArgs]);
      } else {
        jobs.push(["-m", "spotify_to_tidal", flag, id, ...targetArgs]);
      }
    }
  } else if (route === "tt") {
    if (options.mode === "favorites-export") {
      // F2b: export single-account — favoritos → playlist compartible
      // (--tidal-favorites-to-playlist usa .session.yml, una sola cuenta).
      if (typeof options.playlistName !== "string" || !options.playlistName.trim()) {
        return { ok: false, error: "Falta el nombre de la playlist" };
      }
      jobs.push([
        "-m", "spotify_to_tidal",
        "--tidal-favorites-to-playlist", options.playlistName.trim(),
      ]);
    } else {
      // REQ-106/D7: la ruta tt ejecuta la copia ENTRE DOS CUENTAS
      // (--tidal-copy-playlist con .session_source.yml/.session_target.yml).
      const source = options.source || TidalCopy.FAVORITES_SENTINEL;
      jobs.push(TidalCopy.buildTidalCopyArgs({ source, targetName: options.targetName }));
    }
  } else {
    return { ok: false, error: "Ruta desconocida" };
  }

  if (jobs.length === 0) return { ok: false, error: "No hay nada que sincronizar" };

  const startedAt = Date.now();
  const elapsedSeconds = () => Math.round((Date.now() - startedAt) / 1000);
  let lastSummary = null;
  for (const [i, args] of jobs.entries()) {
    if (jobs.length > 1) sendToRenderer(event, "sync:line", `[${i + 1}/${jobs.length}]`);
    const result = await runPython(args, {
      onLine: (line) => {
        const summary = parseSummaryLine(line);
        if (summary) lastSummary = summary;
        sendToRenderer(event, "sync:line", line);
      },
    });
    if (!result.ok) {
      sendToRenderer(event, "sync:exit", {
        ok: false,
        code: result.code,
        error: result.error || `El proceso terminó con código ${result.code}`,
        summary: lastSummary,
        elapsed: elapsedSeconds(),
      });
      return { ok: false };
    }
  }

  sendToRenderer(event, "sync:exit", {
    ok: true,
    code: 0,
    summary: lastSummary,
    elapsed: elapsedSeconds(),
  });
  return { ok: true };
});

ipcMain.handle("sync:cancel", () => {
  if (activeChild && !activeChild.killed) {
    killChild(activeChild);
    return { ok: true };
  }
  return { ok: false };
});

/* ---------- IPC: exportación ---------- */
ipcMain.handle("export:open", async () => {
  const f = envSnapshot().notFoundFile;
  if (f) {
    const err = await shell.openPath(f);
    return { ok: !err, error: err };
  }
  shell.openPath(PROJECT_ROOT);
  return { ok: true, openedFolder: true };
});

ipcMain.handle("files:notFound", () => {
  const f = latestNotFoundFile(PROJECT_ROOT);
  if (!f) return { lines: [] };
  try {
    const text = fs.readFileSync(f, "utf8");
    return { lines: text.split(/\r?\n/).filter(Boolean).slice(0, 50) };
  } catch {
    return { lines: [] };
  }
});

/* ---------- IPC: ventana ---------- */
ipcMain.on("win:minimize", () => mainWindow?.minimize());
ipcMain.on("win:maximize", () => {
  if (!mainWindow) return;
  mainWindow.isMaximized() ? mainWindow.unmaximize() : mainWindow.maximize();
});
ipcMain.on("win:close", () => mainWindow?.close());

/* ---------- Arranque ---------- */
app.whenReady().then(() => {
  // Sesión efímera: limpia restos de una corrida anterior y recrea el dir.
  fs.rmSync(sessionDir(), { recursive: true, force: true });
  fs.mkdirSync(sessionDir(), { recursive: true });

  // Modo diagnóstico: --env imprime el estado del entorno y sale
  if (QA_ENABLED && process.argv.includes("--env")) {
    console.log(JSON.stringify({ ...envSnapshot(), configKeys: configKeys() }, null, 2));
    app.exit(0);
    return;
  }

  createWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("will-quit", () => {
  if (activeChild && !activeChild.killed) killChild(activeChild);
  fs.rmSync(sessionDir(), { recursive: true, force: true });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});
