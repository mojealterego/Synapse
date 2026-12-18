import type { CapacitorConfig } from "@capacitor/cli";

const config: CapacitorConfig = {
  appId: "com.synapse.game",
  appName: "SYNAPSE",
  webDir: "../web",
  backgroundColor: "#090d16",
  android: {
    allowMixedContent: false,
    webContentsDebuggingEnabled: false
  }
};

export default config;
