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
      const value = rest.join(":").trim();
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
    title: "Relay - Spotify a Tidal",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  mainWindow.loadFile(DESKTOP_UI);

  // Modo captura para QA: --shot [archivo.png] [--route tt]
  if (process.argv.includes("--shot")) {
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
          const dest = process.argv[process.argv.indexOf("--shot") + 1] || "shot-electron.png";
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
function runPython(args, { onLine, cwd = PROJECT_ROOT } = {}) {
  return new Promise((resolve) => {
    const child = spawn(PYTHON, args, {
      cwd,
      windowsHide: true,
      env: { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1" },
    });
    activeChild = child;

    let buf = "";
    const pump = (chunk) => {
      buf += chunk;
      let idx;
      while ((idx = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, idx).replace(/\r$/, "");
        buf = buf.slice(idx + 1);
        if (line.includes("\r") && line.includes("%|")) continue; // barra tqdm
        if (onLine) onLine(line);
      }
    };
    child.stdout.on("data", pump);
    child.stderr.on("data", pump);

    child.on("error", (err) => resolve({ ok: false, code: -1, error: err.message }));
    child.on("close", (code) => {
      if (activeChild === child) activeChild = null;
      if (buf.trim() && onLine) onLine(buf.trim());
      resolve({ ok: code === 0, code });
    });
  });
}

/* ---------- IPC: listado real de playlists de YouTube Music ---------- */
ipcMain.handle("list:ytmusic", async () => {
  const lines = [];
  const result = await runPython(["-m", "spotify_to_tidal", "--ytmusic-list"], {
    onLine: (line) => lines.push(line),
  });
  if (!result.ok) return { ok: false, error: `Código ${result.code}` };

  const items = [];
  for (const line of lines) {
    const m = line.match(/^\s*(★| )\s+(\S+)\s+(\d+)\s+tracks?\s+(.+)$/);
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

/* Chequeo per-account de sesiones (REQ-107/D8): el CLI de copia usa
   .session_source.yml/.session_target.yml; st/yt usan .session.yml;
   Spotify usa .cache-<username> (spotipy). El viejo chequeo del
   directorio .cache estaba muerto (F8) y desaparece. */
function envSnapshot() {
  const configPath = path.join(PROJECT_ROOT, "config.yml");
  let spotifyOk = false;
  if (fs.existsSync(configPath)) {
    try {
      const cfg = parseConfigYml(fs.readFileSync(configPath, "utf8"));
      const s = cfg.spotify || {};
      spotifyOk = Boolean(
        s.client_id && s.client_secret &&
        s.client_id !== "your_client_id" && s.client_secret !== "your_client_secret"
      );
    } catch { spotifyOk = false; }
  }
  const ytOk =
    fs.existsSync(path.join(PROJECT_ROOT, ".ytmusic_headers.json")) ||
    fs.existsSync(path.join(PROJECT_ROOT, "oauth.json"));

  let dirEntries = [];
  try {
    dirEntries = fs.readdirSync(PROJECT_ROOT);
  } catch { dirEntries = []; }
  const sessions = TidalCopy.checkSessions({
    exists: (f) => fs.existsSync(path.join(PROJECT_ROOT, f)),
    dirEntries,
  });

  return {
    pythonOk: PYTHON !== "python" || true, // "python" en PATH se da por buena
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

  const result = await runPython(snippets[service], {
    onLine: (line) => {
      if (line.includes("AUTH_OK")) return;
      event.sender.send("auth:line", line);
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
    : { ok: false, error: `El proceso terminó con código ${result.code}` };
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
  event.sender.send("sync:started", { route });

  const jobs = [];
  if (route === "st") {
    if (options.mode === "uri" && options.uri) jobs.push(["-m", "spotify_to_tidal", "--uri", options.uri]);
    else jobs.push(["-m", "spotify_to_tidal", ...(SYNC_FLAGS[options.mode] || [])]);
  } else if (route === "yt") {
    for (const id of options.playlists || []) {
      if (id === "LM") jobs.push(["-m", "spotify_to_tidal", "--ytmusic-liked"]);
      else jobs.push(["-m", "spotify_to_tidal", "--ytmusic-sync", id]);
    }
  } else if (route === "tt") {
    // REQ-106/D7: la ruta tt ejecuta la copia ENTRE DOS CUENTAS
    // (--tidal-copy-playlist con .session_source.yml/.session_target.yml),
    // no la exportación single-account de antes.
    const source = options.source || TidalCopy.FAVORITES_SENTINEL;
    jobs.push(TidalCopy.buildTidalCopyArgs({ source, targetName: options.targetName }));
  } else {
    return { ok: false, error: "Ruta desconocida" };
  }

  if (jobs.length === 0) return { ok: false, error: "No hay nada que sincronizar" };

  const startedAt = Date.now();
  const elapsedSeconds = () => Math.round((Date.now() - startedAt) / 1000);
  let lastSummary = null;
  for (const [i, args] of jobs.entries()) {
    if (jobs.length > 1) event.sender.send("sync:line", `[${i + 1}/${jobs.length}]`);
    const result = await runPython(args, {
      onLine: (line) => {
        const summary = parseSummaryLine(line);
        if (summary) lastSummary = summary;
        event.sender.send("sync:line", line);
      },
    });
    if (!result.ok) {
      event.sender.send("sync:exit", {
        ok: false,
        code: result.code,
        error: result.error || `El proceso terminó con código ${result.code}`,
        summary: lastSummary,
        elapsed: elapsedSeconds(),
      });
      return { ok: false };
    }
  }

  event.sender.send("sync:exit", {
    ok: true,
    code: 0,
    summary: lastSummary,
    elapsed: elapsedSeconds(),
  });
  return { ok: true };
});

ipcMain.handle("sync:cancel", () => {
  if (activeChild && !activeChild.killed) {
    activeChild.kill();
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
  // Modo diagnóstico: --env imprime el estado del entorno y sale
  if (process.argv.includes("--env")) {
    app.whenReady().then(() => {
      console.log(JSON.stringify({ ...envSnapshot(), configKeys: configKeys() }, null, 2));
      app.exit(0);
    });
    return;
  }

  createWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});
