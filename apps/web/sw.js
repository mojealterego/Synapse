name: SYNAPSE Android Debug APK

on:
  workflow_dispatch:
    inputs:
      api_base:
        description: "Public HTTPS API origin (leave empty to enter it in the lobby)"
        required: false
        type: string
  push:
    branches: [main]
    paths:
      - "apps/android/**"
      - "apps/web/**"
      - ".github/workflows/android.yml"

permissions:
  contents: read

concurrency:
  group: synapse-android-${{ github.ref }}
  cancel-in-progress: true

jobs:
  build-debug-apk:
    name: Capacitor Android debug APK
    runs-on: ubuntu-latest
    timeout-minutes: 45
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
      - uses: actions/setup-node@49933ea5288caeca8642d1e84afbd3f7d6820020 # v4.4.0
        with:
          node-version: "24.19.0"
      - uses: actions/setup-java@b843ebf9b913146b38da2eaa7aeddf76074ae1ad # v6.1.0
        with:
          distribution: temurin
          java-version: "21"
          cache: gradle
      - uses: android-actions/setup-android@be39fa834029ff78f1a44aa3bb0819b8fc2bd8fd # v4.0.4
      - name: Install Android SDK 37
        run: sdkmanager "platform-tools" "platforms;android-37" "build-tools;37.0.0"
      - name: Install pinned Capacitor dependencies
        run: npm install --no-audit --no-fund
        working-directory: apps/android
      - name: Validate and inject the optional public API origin
        env:
          SYNAPSE_API_BASE: ${{ inputs.api_base }}
        run: npm run configure
        working-directory: apps/android
      - name: Generate Android project and sync PWA assets
        run: npm run android:prepare
        working-directory: apps/android
      - name: Build debug APK
        run: ./gradlew --no-daemon --stacktrace assembleDebug
        working-directory: apps/android/android
      - name: Verify APK artifact
        run: |
          set -euo pipefail
          test -s apps/android/android/app/build/outputs/apk/debug/app-debug.apk
          sha256sum apps/android/android/app/build/outputs/apk/debug/app-debug.apk
      - uses: actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02 # v4.6.2
        with:
          name: SYNAPSE-Android-debug
          path: apps/android/android/app/build/outputs/apk/debug/app-debug.apk
          if-no-files-found: error
          retention-days: 14
