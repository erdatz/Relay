"use strict";

const fs = require("fs");
const path = require("path");

function createSecureTokenStore({ directory, safeStorage }) {
  const tokenPath = path.join(directory, "youtube-oauth.bin");

  async function encryptionReady() {
    if (!safeStorage || typeof safeStorage.isAsyncEncryptionAvailable !== "function") {
      return false;
    }
    return safeStorage.isAsyncEncryptionAvailable();
  }

  async function save(token) {
    if (!(await encryptionReady())) {
      throw new Error("El almacenamiento seguro del sistema no está disponible.");
    }
    await fs.promises.mkdir(directory, { recursive: true });
    const encrypted = await safeStorage.encryptStringAsync(JSON.stringify(token));
    const temporaryPath = `${tokenPath}.${process.pid}.tmp`;
    try {
      await fs.promises.writeFile(temporaryPath, encrypted, { mode: 0o600 });
      await fs.promises.rename(temporaryPath, tokenPath);
    } finally {
      await fs.promises.rm(temporaryPath, { force: true }).catch(() => {});
    }
  }

  async function load() {
    let encrypted;
    try {
      encrypted = await fs.promises.readFile(tokenPath);
    } catch (error) {
      if (error && error.code === "ENOENT") return null;
      throw error;
    }
    if (!(await encryptionReady())) {
      throw new Error("El almacenamiento seguro del sistema no está disponible.");
    }
    const decrypted = await safeStorage.decryptStringAsync(encrypted);
    const token = JSON.parse(decrypted.result);
    if (decrypted.shouldReEncrypt) await save(token);
    return token;
  }

  function exists() {
    try { return fs.statSync(tokenPath).isFile(); } catch { return false; }
  }

  async function remove() {
    await fs.promises.rm(tokenPath, { force: true });
  }

  return { exists, load, remove, save, tokenPath };
}

module.exports = { createSecureTokenStore };
