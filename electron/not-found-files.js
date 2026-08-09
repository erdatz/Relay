/* ============================================================
   Relay - not-found-files.js
   Resolución del archivo de "no encontradas" más reciente
   (REQ-105 / design D12): el flujo yt escribe un archivo por
   playlist con timestamp ("songs not found - <name> <ts>.txt",
   txt_writer.py), así que el glob elige el más nuevo por mtime
   descendente. Módulo puro (sin electron) para poder verificarlo
   con node: qa/slice-c-parser-qa.cjs sección 6.
   ============================================================ */

"use strict";

const fs = require("fs");
const path = require("path");

const NOT_FOUND_RE = /^songs not found.*\.txt$/i;

function listNotFoundFiles(dir) {
  let names;
  try {
    names = fs.readdirSync(dir);
  } catch {
    return [];
  }
  return names
    .filter((name) => NOT_FOUND_RE.test(name))
    .map((name) => {
      const full = path.join(dir, name);
      let mtimeMs = 0;
      try {
        mtimeMs = fs.statSync(full).mtimeMs;
      } catch {
        mtimeMs = 0;
      }
      return { name, full, mtimeMs };
    });
}

/* El archivo más nuevo (mtime desc) o null si no hay ninguno. */
function latestNotFoundFile(dir) {
  const files = listNotFoundFiles(dir);
  if (files.length === 0) return null;
  files.sort((a, b) => b.mtimeMs - a.mtimeMs);
  return files[0].full;
}

module.exports = { listNotFoundFiles, latestNotFoundFile };
