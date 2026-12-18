import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const plugin = await readFile(
  resolve(root, "native/android/app/src/main/java/com/synapse/game/SecureVaultPlugin.java"),
  "utf8",
);

test("vault uses Android Keystore AES-256-GCM with randomized IV", () => {
  assert.match(plugin, /AndroidKeyStore/);
  assert.match(plugin, /KeyGenParameterSpec/);
  assert.match(plugin, /KeyProperties\.KEY_SIZE/);
  assert.match(plugin, /Cipher\.getInstance\("AES\/GCM\/NoPadding"\)/);
  assert.match(plugin, /setRandomizedEncryptionRequired\(true\)/);
  assert.match(plugin, /GCMParameterSpec/);
});

test("vault persists refresh token and session ID but not access token", () => {
  assert.match(plugin, /session\.put\("sessionId", sessionId\)/);
  assert.match(plugin, /session\.put\("refreshToken", refreshToken\)/);
  assert.doesNotMatch(plugin, /session\.put\("accessToken"/);
});

test("vault uses authenticated additional data and versioned ciphertext format", () => {
  assert.match(plugin, /cipher\.updateAAD\(KEY_ALIAS\.getBytes/);
  assert.match(plugin, /FORMAT_VERSION/);
  assert.match(plugin, /TAG_LENGTH_BITS/);
});

test("clearing a session removes both ciphertext and its Keystore key", () => {
  const clearMethod = plugin.slice(plugin.indexOf("private boolean clearStoredSession()"));
  assert.match(clearMethod, /remove\(SESSION_PREF\)/);
  assert.match(clearMethod, /keyStore\.deleteEntry\(KEY_ALIAS\)/);
});
