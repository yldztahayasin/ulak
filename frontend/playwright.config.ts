import { readFileSync } from "node:fs";
import { defineConfig } from "@playwright/test";

/**
 * E2E against a running stack (docker compose: http://127.0.0.1:8090). Uses the system Chrome
 * (channel "chrome") so no browser download is needed. Credentials come from E2E_EMAIL /
 * E2E_PASSWORD, falling back to BOOTSTRAP_ADMIN_* in ../.env (never written in the tests).
 * Tests are read-only on the live data.
 */
function fromDotEnv(key: string): string | undefined {
  try {
    const line = readFileSync(new URL("../.env", import.meta.url), "utf-8")
      .split(/\r?\n/)
      .find((l) => l.startsWith(`${key}=`));
    return line?.slice(key.length + 1).trim();
  } catch {
    return undefined;
  }
}
process.env.E2E_EMAIL ??= fromDotEnv("BOOTSTRAP_ADMIN_EMAIL");
process.env.E2E_PASSWORD ??= fromDotEnv("BOOTSTRAP_ADMIN_PASSWORD");

export default defineConfig({
  testDir: "./e2e",
  timeout: 45_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"], ["html", { open: "never", outputFolder: "e2e-report" }]],
  outputDir: "e2e-results",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:8090",
    channel: process.env.E2E_CHANNEL ?? "chrome",
    headless: true,
    viewport: { width: 1500, height: 950 },
    locale: "tr-TR",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
});
