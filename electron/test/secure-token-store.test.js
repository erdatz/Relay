"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const { createSecureTokenStore } = require("../secure-token-store.js");

test("token store encrypts at rest and supports load/remove", async (t) => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "relay-token-test-"));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const safeStorage = {
    isAsyncEncryptionAvailable: async () => true,
    encryptStringAsync: async (value) => Buffer.from(
      Buffer.from(value, "utf8").toString("base64"),
      "utf8"
    ),
    decryptStringAsync: async (buffer) => ({
      result: Buffer.from(buffer.toString("utf8"), "base64").toString("utf8"),
      shouldReEncrypt: false,
    }),
  };
  const store = createSecureTokenStore({ directory, safeStorage });
  const token = { access_token: "secret-access", refresh_token: "secret-refresh" };

  await store.save(token);

  const onDisk = fs.readFileSync(path.join(directory, "youtube-oauth.bin"), "utf8");
  assert.equal(onDisk.includes("secret-access"), false);
  assert.deepEqual(await store.load(), token);
  assert.equal(store.exists(), true);

  await store.remove();
  assert.equal(store.exists(), false);
  assert.equal(await store.load(), null);
});
