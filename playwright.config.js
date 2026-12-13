import { fileURLToPath } from "node:url";
import { defineConfig } from "@playwright/test";

const windows = process.platform === "win32";
const localPython = fileURLToPath(
  new URL(windows ? ".venv/Scripts/python.exe" : ".venv/bin/python", import.meta.url),
);
const yandex = process.env.AVIAPRO_YANDEX_EXECUTABLE;
const projects = [
  windows ? { name: "edge", use: { channel: "msedge" } } : { name: "chromium" },
];

if (yandex) {
  projects.push({ name: "yandex", use: { launchOptions: { executablePath: yandex } } });
}

export default defineConfig({
  testDir: "./tests/browser",
  fullyParallel: false,
  workers: 1,
  projects,
  use: {
    baseURL: "http://127.0.0.1:8011",
    viewport: { width: 1366, height: 768 },
    locale: "ru-RU",
    screenshot: "only-on-failure",
  },
  webServer: {
    command: `"${localPython}" -m uvicorn aviapro.main:create_app --factory --host 127.0.0.1 --port 8011`,
    env: { AVIAPRO_LOCAL_HTTP: "1", AVIAPRO_DISABLE_EXTERNAL: "1" },
    url: "http://127.0.0.1:8011",
    reuseExistingServer: false,
  },
});
