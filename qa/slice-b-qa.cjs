"use strict";
/* ============================================================
   QA manual - Slice B - tt two-account wiring (T-14..T-16)
   Design: "manual script assertions"; no JS test harness exists.

   Run:  node qa/slice-b-qa.cjs           (sections 1-2, contract + wiring)
         RELAY_ELECTRON=<path>\electron.exe node qa/slice-b-qa.cjs   (+ section 3, renderer smoke)

   Contracts come from the CLI already shipped in Slice A
   (--tidal-copy-playlist / .session_source.yml / .session_target.yml,
   FAVORITES_SENTINEL "Favorites / Tracks") and from design D7/D8.
   ============================================================ */

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawnSync } = require("node:child_process");

const ROOT = path.resolve(__dirname, "..");
const ELECTRON = process.env.RELAY_ELECTRON || "";

const failures = [];
let section = "setup";
function check(name, fn) {
  try {
    fn();
    console.log(`  ok  ${name}`);
  } catch (err) {
    failures.push(`${section} :: ${name} :: ${err.message}`);
    console.log(`FAIL  ${name} :: ${err.message}`);
  }
}

/* ============================================================
   Section 1 - pure module desktop-ui/tt-copy.js (window.TidalCopy)
   ============================================================ */
section = "s1-module";
let T = null;
check("module loads", () => { T = require("../desktop-ui/tt-copy.js"); });

/* 1a. Favorites sentinel = the backend string (FAVORITES_SENTINEL) */
check("1a favorites sentinel", () => {
  assert.equal(T.FAVORITES_SENTINEL, "Favorites / Tracks");
});

/* 1b. Account -> session file (D7/D8: auth per account) */
check("1b session file mapping", () => {
  assert.equal(T.sessionFileForAccount("source"), ".session_source.yml");
  assert.equal(T.sessionFileForAccount("target"), ".session_target.yml");
  assert.equal(T.sessionFileForAccount(undefined), ".session.yml");
  assert.equal(T.sessionFileForAccount("tidal"), ".session.yml");
  assert.equal(T.sessionFileForAccount(""), ".session.yml");
});

/* 1c. auth snippet embeds open_tidal_session(session_file=...) */
check("1c tidal auth snippet per account", () => {
  const src = T.tidalAuthSnippet("source");
  assert.ok(src.includes('open_tidal_session(session_file=".session_source.yml")'), src);
  assert.ok(src.includes("print('AUTH_OK tidal')"), src);
  const tgt = T.tidalAuthSnippet("target");
  assert.ok(tgt.includes('open_tidal_session(session_file=".session_target.yml")'), tgt);
  assert.ok(T.tidalAuthSnippet().includes('open_tidal_session(session_file=".session.yml")'));
});

/* 1d. Exact CLI args for the two-account copy (REQ-001) */
check("1d buildTidalCopyArgs exact args", () => {
  assert.deepEqual(
    T.buildTidalCopyArgs({ source: "Favorites / Tracks", targetName: "Chill2" }),
    [
      "-m", "spotify_to_tidal", "--tidal-copy-playlist", "Favorites / Tracks",
      "--tidal-copy-target-name", "Chill2",
      "--tidal-copy-source-file", ".session_source.yml",
      "--tidal-copy-target-file", ".session_target.yml",
    ]
  );
  assert.deepEqual(
    T.buildTidalCopyArgs({ source: "Road Trip" }),
    [
      "-m", "spotify_to_tidal", "--tidal-copy-playlist", "Road Trip",
      "--tidal-copy-source-file", ".session_source.yml",
      "--tidal-copy-target-file", ".session_target.yml",
    ]
  );
});

/* 1e. per-account env check (REQ-107/D8); spotify token = .cache-* glob,
       never the dead .cache dir */
check("1e checkSessions per-account", () => {
  const none = T.checkSessions({ exists: () => false, dirEntries: [] });
  assert.deepEqual(none, { tidalSource: false, tidalTarget: false, tidalSession: false, spotifyToken: false });
  const tgtOnly = T.checkSessions({
    exists: (n) => n === ".session_target.yml",
    dirEntries: [],
  });
  assert.deepEqual(tgtOnly, { tidalSource: false, tidalTarget: true, tidalSession: false, spotifyToken: false });
  const all = T.checkSessions({
    exists: (n) => [".session_source.yml", ".session_target.yml", ".session.yml"].includes(n),
    dirEntries: [".cache-qa-user", ".cache.db"],
  });
  assert.deepEqual(all, { tidalSource: true, tidalTarget: true, tidalSession: true, spotifyToken: true });
  // .cache.dir and .cache.db alone must NOT count as a spotify token
  const dead = T.checkSessions({
    exists: (n) => n === ".cache",
    dirEntries: [".cache", ".cache.db"],
  });
  assert.equal(dead.spotifyToken, false);
});

/* ============================================================
   Section 2 - wiring contract greps (static evidence)
   ============================================================ */
const mainSrc = fs.readFileSync(path.join(ROOT, "electron", "main.js"), "utf8");
const preloadSrc = fs.readFileSync(path.join(ROOT, "electron", "preload.js"), "utf8");
const appSrc = fs.readFileSync(path.join(ROOT, "desktop-ui", "app.js"), "utf8");
const htmlSrc = fs.readFileSync(path.join(ROOT, "desktop-ui", "index.html"), "utf8");

/* 2a. T-14: auth:start("tidal", {account}) -> open_tidal_session(session_file=...) */
section = "s2a-t14-auth";
check("main requires tt-copy module", () => {
  assert.ok(mainSrc.includes('require("../desktop-ui/tt-copy.js")'));
});
check("preload passes options through authStart", () => {
  assert.ok(preloadSrc.includes('authStart: (service, options) => ipcRenderer.invoke("auth:start", service, options)'));
});
check("main auth:start accepts (event, service, options)", () => {
  assert.ok(/ipcMain\.handle\("auth:start", async \(event, service, options\)/.test(mainSrc));
});
check("main tidal snippet uses tidalAuthSnippet", () => {
  assert.ok(mainSrc.includes("tidalAuthSnippet("));
});

/* 2b. T-15: env:check per-account (REQ-107) */
section = "s2b-t15-env";
check("envSnapshot uses checkSessions", () => {
  assert.ok(mainSrc.includes("checkSessions({"));
});
check("env exposes tidalSource/tidalTarget/tidalSession", () => {
  assert.ok(mainSrc.includes("tidalSource:"), "tidalSource");
  assert.ok(mainSrc.includes("tidalTarget:"), "tidalTarget");
  assert.ok(mainSrc.includes("tidalSession:"), "tidalSession");
});
check("spotify token globs .cache-*", () => {
  const ttSrc = fs.readFileSync(path.join(ROOT, "desktop-ui", "tt-copy.js"), "utf8");
  assert.ok(ttSrc.includes('startsWith(".cache-")'));
});
check("dead .cache dir check removed", () => {
  assert.ok(!mainSrc.includes('existsSync(path.join(PROJECT_ROOT, ".cache"))'));
  assert.ok(!/sessionFileExists/.test(mainSrc));
});

/* 2c. T-16: renderer tt cards + sync args (REQ-106) */
section = "s2c-t16-renderer";
check("html has source/target tidal cards", () => {
  assert.ok(htmlSrc.includes('id="cardTidalSource"'));
  assert.ok(htmlSrc.includes('id="cardTidalTarget"'));
  assert.ok(htmlSrc.includes('id="btnConnectTidalSource"'));
  assert.ok(htmlSrc.includes('id="btnConnectTidalTarget"'));
  assert.ok(htmlSrc.includes('id="stateTidalSource"'));
  assert.ok(htmlSrc.includes('id="stateTidalTarget"'));
});
check("html has tt source selector + honest tile desc", () => {
  assert.ok(htmlSrc.includes('id="ttSourceSelect"'));
  assert.ok(htmlSrc.includes("Entre dos cuentas"));
});
check("app ROUTES.tt connects both tidal accounts", () => {
  assert.ok(appSrc.includes('connect: ["tidalSource", "tidalTarget"]'));
});
check("app sends source + targetName for tt sync", () => {
  assert.ok(appSrc.includes("source: state.ttSource"));
  assert.ok(appSrc.includes("targetName: state.playlistName"));
});
check("main sync tt uses buildTidalCopyArgs (no single-account export)", () => {
  assert.ok(mainSrc.includes("buildTidalCopyArgs("));
  assert.ok(!mainSrc.includes("--tidal-favorites-to-playlist"));
});

/* ============================================================
   Section 3 - renderer smoke (real preload + index.html, fake
   IPC backend, real app.js flow). Needs RELAY_ELECTRON.
   ============================================================ */
section = "s3-smoke";
let resultsSmoke = null;
if (!ELECTRON) {
  console.log("  SKIP  s3-smoke (RELAY_ELECTRON not set)");
} else {
  const TMP = fs.mkdtempSync(path.join(os.tmpdir(), "relay-slice-b-"));
  const smokeMain = path.join(TMP, "smoke-main.js");
  const outFile = path.join(TMP, "smoke-out.json");
  const project = ROOT.replace(/\\/g, "/");

  const smokeSource = `
"use strict";
const { app, BrowserWindow, ipcMain } = require("electron");
const path = require("path");
const fs = require("fs");
const PROJECT = ${JSON.stringify(project)};
const OUT = ${JSON.stringify(outFile)};
const results = { auth: [], sync: [], dom: {}, consoleErrors: [], errors: [] };
const fakeEnv = {
  pythonOk: true, pythonPath: "qa", configPath: "qa", spotifyOk: true,
  spotifyToken: false, tidalSession: false, tidalSource: false, tidalTarget: false,
  ytmusicOk: false, projectRoot: PROJECT, notFoundFile: null,
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const js = (win, code) => win.webContents.executeJavaScript(code);
async function until(win, code, timeoutMs) {
  const start = Date.now();
  for (;;) {
    const v = await js(win, code).catch(() => null);
    if (v) return v;
    if (Date.now() - start > timeoutMs) return null;
    await sleep(120);
  }
}
function write() { fs.writeFileSync(OUT, JSON.stringify(results, null, 2)); }

ipcMain.handle("env:check", () => fakeEnv);
ipcMain.handle("auth:start", (e, service, options) => {
  results.auth.push({ service, options });
  if (service === "tidal" && options && options.account === "source") fakeEnv.tidalSource = true;
  if (service === "tidal" && options && options.account === "target") fakeEnv.tidalTarget = true;
  return { ok: true, error: null };
});
ipcMain.handle("sync:start", async (e, req) => {
  results.sync.push(req);
  e.sender.send("sync:started", { route: req.route });
  e.sender.send("sync:line", 'SUMMARY {"status":"ok","matched":2,"total":2,"rate":4.0,"cancelled":false,"not_found":0}');
  e.sender.send("sync:exit", { ok: true, code: 0,
    summary: { status: "ok", matched: 2, total: 2, rate: 4.0, cancelled: false, not_found: 0 }, elapsed: 1 });
  return { ok: true };
});
ipcMain.handle("sync:cancel", () => ({ ok: false }));
ipcMain.handle("export:open", () => ({ ok: true }));
ipcMain.handle("files:notFound", () => ({ lines: [] }));
ipcMain.handle("list:ytmusic", () => ({ ok: true, items: [] }));
ipcMain.on("win:minimize", () => {});
ipcMain.on("win:maximize", () => {});
ipcMain.on("win:close", () => {});

app.whenReady().then(async () => {
  const win = new BrowserWindow({
    width: 1180, height: 880, show: false,
    webPreferences: {
      preload: path.join(PROJECT, "electron", "preload.js"),
      contextIsolation: true, nodeIntegration: false,
    },
  });
  win.webContents.on("console-message", (e, level, message) => {
    if (level >= 3 && !/Failed to load resource|fonts\.googleapis|fonts\.gstatic/i.test(message)) {
      results.consoleErrors.push(message);
    }
  });
  // Colector de errores con stack (instalado en dom-ready; los errores
  // del flujo son async, así que se capturan).
  win.webContents.once("dom-ready", () => {
    win.webContents.executeJavaScript("(function(){"
      + ' window.__qaErrors = [];'
      + ' window.addEventListener("error", function(e){'
      + '  window.__qaErrors.push("error: " + (e.message||"") + " @ " + (e.filename||"") + ":" + (e.lineno||0)); });'
      + ' window.addEventListener("unhandledrejection", function(e){ var r = e.reason || {};'
      + '  window.__qaErrors.push("rejection: " + (r && r.stack || r)); });'
      + " })();");
  });
  try {
    await Promise.race([
      win.loadFile(path.join(PROJECT, "desktop-ui", "index.html")),
      sleep(8000).then(() => { throw new Error("loadFile timeout"); }),
    ]);
    await sleep(400);

    results.dom.boot = await js(win, '({ hasRelay: !!window.relay, hasTT: typeof window.TidalCopy !== "undefined" })');
    if (!results.dom.boot.hasRelay) throw new Error("window.relay missing");
    if (!results.dom.boot.hasTT) throw new Error("window.TidalCopy missing");

    results.dom.ttCards = await js(win, '(function(){ selectRoute("tt"); return {'
      + 'spot: document.getElementById("cardSpotify").hidden,'
      + 'yt: document.getElementById("cardYouTube").hidden,'
      + 'tidal: document.getElementById("cardTidal").hidden,'
      + 'srcVisible: !document.getElementById("cardTidalSource").hidden,'
      + 'tgtVisible: !document.getElementById("cardTidalTarget").hidden,'
      + 'tileDesc: document.querySelector(\\'.route-tile[data-route="tt"] .route-tile__desc\\').textContent'
      + '}; })()');

    await js(win, 'document.getElementById("btnConnectTidalTarget").click(); true');
    if (!(await until(win, 'document.getElementById("btnConnectTidalTarget").textContent === "Conectado" ? true : null', 6000))) {
      throw new Error("target connect never completed");
    }
    await js(win, 'document.getElementById("btnConnectTidalSource").click(); true');
    if (!(await until(win, 'document.getElementById("btnConnectTidalSource").textContent === "Conectado" ? true : null', 6000))) {
      throw new Error("source connect never completed");
    }

    await js(win, 'document.getElementById("btnNext").click(); true');
    await sleep(250);
    results.dom.step2 = await js(win, '(function(){ var n = null;'
      + ' for (var i=1;i<=4;i++){ var s = document.querySelector(\\'[data-step="\\'+i+\\'"]\\'); if (!s.hidden) n = i; }'
      + ' return { step: n,'
      + ' sourceBlockVisible: !document.getElementById("ttSourceBlock").hidden,'
      + ' nameBlockVisible: !document.getElementById("nameBlock").hidden,'
      + ' selectValue: document.getElementById("ttSourceSelect").value,'
      + ' targetNameValue: document.getElementById("playlistName").value }; })()');

    await js(win, '(function(){ var i = document.getElementById("playlistName");'
      + ' i.value = "QA Destino"; i.dispatchEvent(new Event("input"));'
      + ' document.getElementById("btnNext").click(); return true; })()');
    if (!(await until(win, 'document.getElementById("btnShowResults").hidden === false ? true : null', 9000))) {
      throw new Error("sync never finished");
    }
    await js(win, 'document.getElementById("btnShowResults").click(); true');
    await sleep(250);
    results.dom.results = await js(win, '({'
      + ' big: document.getElementById("resultBig").textContent,'
      + ' rate: document.getElementById("resultRate").textContent,'
      + ' ttName: document.getElementById("ttPlaylistName").textContent,'
      + ' hero: document.getElementById("resultHeroLabel").textContent })');
  } catch (err) {
    results.errors.push(String(err && err.stack || err));
  }
  results.dom.qaErrors = await js(win, "(window.__qaErrors || [])").catch(() => []);
  write();
  app.exit(results.errors.length ? 2 : 0);
});
`;
  fs.writeFileSync(smokeMain, smokeSource, "utf8");

  check("smoke electron run completes", () => {
    const res = spawnSync(ELECTRON, [smokeMain], { encoding: "utf8", timeout: 90000 });
    assert.equal(res.status, 0, `electron exited ${res.status}: ${res.stderr}`);
    const data = JSON.parse(fs.readFileSync(outFile, "utf8"));
    assert.deepEqual(data.errors, [], `smoke errors: ${JSON.stringify(data.errors)}`);
    assert.deepEqual(data.consoleErrors, [], `renderer console errors: ${JSON.stringify(data.consoleErrors)}`);
    resultsSmoke = data;
  });
}

check("smoke: boot exposes relay + TidalCopy", () => {
  assert.ok(resultsSmoke && resultsSmoke.dom.boot);
  assert.equal(resultsSmoke.dom.boot.hasRelay, true);
  assert.equal(resultsSmoke.dom.boot.hasTT, true);
});
check("smoke: tt route shows source+target cards, hides single", () => {
  assert.ok(resultsSmoke && resultsSmoke.dom.ttCards);
  const c = resultsSmoke.dom.ttCards;
  assert.equal(c.spot, true);
  assert.equal(c.yt, true);
  assert.equal(c.tidal, true);
  assert.equal(c.srcVisible, true);
  assert.equal(c.tgtVisible, true);
  assert.equal(c.tileDesc, "Entre dos cuentas");
});
check("smoke: auth per account (T-14)", () => {
  assert.ok(resultsSmoke && resultsSmoke.auth);
  assert.deepEqual(resultsSmoke.auth, [
    { service: "tidal", options: { account: "target" } },
    { service: "tidal", options: { account: "source" } },
  ]);
});
check("smoke: step 2 source selector defaults to favorites sentinel", () => {
  assert.ok(resultsSmoke && resultsSmoke.dom.step2);
  const s = resultsSmoke.dom.step2;
  assert.equal(s.step, 2);
  assert.equal(s.sourceBlockVisible, true);
  assert.equal(s.nameBlockVisible, true);
  assert.equal(s.selectValue, "Favorites / Tracks");
});
check("smoke: tt sync args are the two-account copy (T-16)", () => {
  assert.ok(resultsSmoke && resultsSmoke.sync);
  assert.deepEqual(resultsSmoke.sync, [
    { route: "tt", options: { source: "Favorites / Tracks", targetName: "QA Destino" } },
  ]);
});
check("smoke: results show real summary stats for tt", () => {
  assert.ok(resultsSmoke && resultsSmoke.dom.results);
  const r = resultsSmoke.dom.results;
  assert.equal(r.big, "2 / 2");
  assert.equal(r.rate, "4.0/s");
  assert.equal(r.ttName, "QA Destino");
});

/* ---------- exit ---------- */
if (failures.length) {
  console.log(`\n${failures.length} assertion(s) failed:`);
  for (const f of failures) console.log(" - " + f);
  process.exit(1);
}
console.log("\nAll slice-b QA assertions passed.");
