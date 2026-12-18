# SYNAPSE Android

This directory contains a Capacitor 9.2.0 Android wrapper around the production web client in `apps/web`. Android platform files are generated from the pinned Capacitor toolchain so the source repository does not contain a second, diverging copy of the WebView shell.

## Requirements

- Node.js 24+
- JDK 21
- Android SDK Platform 37 and Android Build Tools 37
- Capacitor 9.2.0 (pinned in package.json), including the App and Haptics native plugins
- Android Studio 2026.1.4 or newer for interactive native development

## Local debug build

```bash
cd apps/android
npm install
npm run configure
npm run android:prepare
cd android
./gradlew --no-daemon assembleDebug
```

The APK is generated at `apps/android/android/app/build/outputs/apk/debug/app-debug.apk`. This is a debug-signed development artifact, not a Play Store release.

## Backend configuration

No public backend hostname is assumed or embedded. Set the API origin at build time:

```bash
SYNAPSE_API_BASE=https://api.your-domain.example npm run configure
```

Or leave it unset and enter the real HTTPS API origin in the game's lobby. The generated `apps/web/native-config.js` contains only the public API origin and is ignored by Git. The API server must include the exact Capacitor WebView origin `https://localhost` in its `CORS_ORIGINS` allowlist; also retain the hosted PWA origin there. Never place JWT secrets, database credentials, signing keys or refresh tokens in this file.

## Release signing

A production AAB/APK must be signed with a release key managed outside the repository. The debug build workflow does not claim release signing or Play Store readiness. Configure a protected keystore secret and a separate release workflow only after the application ID, privacy policy, store listing and production API origin are approved.
