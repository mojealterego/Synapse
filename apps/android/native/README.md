# Native Android overrides

The build script copies these Android source overrides into the generated Capacitor project after `cap add android` and before `cap sync android`.

- `MainActivity.java` registers the custom `SecureVault` Capacitor plugin.
- `SecureVaultPlugin.java` stores only the refresh token and session ID encrypted with AES-256-GCM. The AES key is generated and retained by Android Keystore. The access token is never persisted.

Do not copy this source into a second manually maintained Android app. The generated platform remains under `apps/android/android/` and is ignored by Git.
