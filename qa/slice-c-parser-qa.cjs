"use strict";
/* ============================================================
   QA manual - Slice C - summary-parser.js (design: "manual script
   assertions"; no JS test harness exists).

   Run:  node qa/slice-c-parser-qa.cjs
   Fixtures: SUMMARY lines byte-identical to what the real CLI emits
   (verified by pytest capsys in test_spotify_sync.py and
   test_ytmusic_sync.py).
   ============================================================ */

const assert = require("node:assert/strict");
const P = require("../desktop-ui/summary-parser.js");

/* 1. parseSummaryLine: exact contract ----------------------------- */
const payload = P.parseSummaryLine(
  'SUMMARY {"status":"ok","matched":124,"total":128,"rate":12.5,"cancelled":false,"not_found":4}'
);
assert.deepEqual(payload, {
  status: "ok", matched: 124, total: 128, rate: 12.5, cancelled: false, not_found: 4,
});
assert.equal(P.parseSummaryLine("INFO:spotify_sync: Opening Spotify session"), null);
assert.equal(P.parseSummaryLine("SUMMARY not-json{"), null);

/* 2. Single st job: one SUMMARY line -> aggregated stats ------------ */
const st = P.createStats();
P.handleLine(
  st,
  'SUMMARY {"status":"ok","matched":182,"total":188,"rate":14.0,"cancelled":false,"not_found":6}'
);
assert.equal(st.matched, 182);
assert.equal(st.total, 188);
assert.equal(st.not_found, 6);
assert.equal(st.status, "ok");
assert.ok(P.progressPct(st) <= 100);

/* 3. yt multi-playlist: per-job buckets never overflow (REQ-103) --- */
const yt = P.createStats();
P.handleLine(yt, "[1/3]");
P.handleLine(yt, 'SUMMARY {"status":"ok","matched":48,"total":50,"rate":32.0,"cancelled":false,"not_found":2}');
P.handleLine(yt, "[2/3]");
P.handleLine(yt, 'SUMMARY {"status":"ok","matched":210,"total":213,"rate":22.8,"cancelled":false,"not_found":3}');
P.handleLine(yt, "[3/3]");
P.handleLine(yt, 'SUMMARY {"status":"ok","matched":1,"total":1,"rate":5.0,"cancelled":false,"not_found":0}');
assert.equal(yt.matched, 259);
assert.equal(yt.total, 264);
assert.equal(yt.not_found, 5);
assert.equal(yt.playlists, 3);
assert.ok(P.progressPct(yt) <= 100);
// Re-running a job REPLACES its bucket: matched never accumulates across playlists
P.handleLine(yt, "[2/3]");
P.handleLine(yt, 'SUMMARY {"status":"ok","matched":200,"total":213,"rate":20.0,"cancelled":false,"not_found":13}');
assert.equal(yt.matched, 249); // 48 + 200 + 1
assert.equal(yt.total, 264);
assert.ok(P.progressPct(yt) <= 100);

/* 4. Legacy fallback: SYNCED/ANALYZE lines still bucket (REQ-101) --- */
const legacy = P.createStats();
P.handleLine(legacy, "[1/2]");
assert.equal(
  P.handleLine(legacy, "Synced to Tidal playlist 'Me gusta': 48/50 tracks added"),
  true
);
assert.equal(legacy.matched, 48);
assert.equal(legacy.total, 50);
assert.equal(legacy.not_found, 2);
P.handleLine(legacy, "[2/2]");
P.handleLine(legacy, "Analyzed 213 tracks in 9.2s: 210 matched, 3 not found");
assert.equal(legacy.matched, 258);
assert.equal(legacy.total, 263);
assert.equal(legacy.not_found, 5);
assert.equal(legacy.playlists, 2);
assert.ok(P.progressPct(legacy) <= 100);

/* 5. Cancel vs failure resolution (D6 / REQ-104) ------------------- */
// User pressed cancel + hard kill (close code null) -> "Cancelado", NOT "código null"
assert.equal(P.resolveExitStatus(P.createStats(), { ok: false, code: null }, true), "cancelled");
// Real failure (no cancel requested) -> "error"
assert.equal(P.resolveExitStatus(P.createStats(), { ok: false, code: 1 }, false), "error");
// Graceful CLI cancel (summary status=cancelled, clean exit) -> "cancelled"
const cancelledRun = P.createStats();
cancelledRun.status = "cancelled";
assert.equal(P.resolveExitStatus(cancelledRun, { ok: true, code: 0 }, false), "cancelled");
// Success -> "ok"
assert.equal(P.resolveExitStatus(P.createStats(), { ok: true, code: 0 }, false), "ok");

/* 6. not-found files glob (REQ-105 / T-13) ------------------------ */
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const NF = require("../electron/not-found-files.js");

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "slice-c-qa-"));
try {
  const legacy = path.join(tmp, "songs not found.txt");
  const fresh = path.join(tmp, "songs not found - Me gusta 20260808_1200.txt");
  const unrelated = path.join(tmp, "unrelated.txt");
  fs.writeFileSync(legacy, "old run");
  fs.writeFileSync(fresh, "fresh run");
  fs.writeFileSync(unrelated, "not a match");
  const nowMs = Date.now();
  fs.utimesSync(fresh, new Date(nowMs), new Date(nowMs));
  fs.utimesSync(legacy, new Date(nowMs - 60000), new Date(nowMs - 60000));
  // mtime desc -> the timestamped per-playlist file wins (REQ-105)
  assert.equal(path.basename(NF.latestNotFoundFile(tmp)), path.basename(fresh));
  assert.equal(NF.latestNotFoundFile(path.join(tmp, "missing-dir")), null);
  assert.equal(NF.listNotFoundFiles(tmp).length, 2); // unrelated.txt ignored
} finally {
  fs.rmSync(tmp, { recursive: true, force: true });
}

console.log("slice-c parser QA: all assertions passed");
