import { readFileSync } from "node:fs";
import { defineConfig } from "@playwright/test";

// ============================================================
// ENVIRONMENT CONFIGURATION
// ============================================================

const isCI =
  process.env.CI === "true" ||
  process.env.CI === "1";

// ============================================================
// ENVIRONMENT FILE READER
// ============================================================

function fromDotEnv(key: string): string | undefined {
  try {
    const content = readFileSync(
      new URL("../.env", import.meta.url),
      "utf-8"
    );

    const line = content
      .split(/\r?\n/)
      .find((item) =>
        item.trimStart().startsWith(`${key}=`)
      );

    if (!line) {
      return undefined;
    }

    const value = line
      .trimStart()
      .slice(key.length + 1)
      .trim();

    // Remove matching surrounding quotes.

    if (
      (value.startsWith('"') && value.endsWith('"')) ||
      (value.startsWith("'") && value.endsWith("'"))
    ) {
      return value.slice(1, -1);
    }

    return value;
  } catch {
    return undefined;
  }
}

// ============================================================
// LOCAL AUTHENTICATION CONFIGURATION
// ============================================================

// Local development may use credentials from ../.env.
// CI must provide dedicated E2E credentials explicitly.

if (!isCI) {
  process.env.E2E_EMAIL ??=
    fromDotEnv("BOOTSTRAP_ADMIN_EMAIL");

  process.env.E2E_PASSWORD ??=
    fromDotEnv("BOOTSTRAP_ADMIN_PASSWORD");
}

// ============================================================
// CI ENVIRONMENT VALIDATION
// ============================================================

if (isCI) {
  const requiredVariables = [
    "E2E_EMAIL",
    "E2E_PASSWORD",
  ];

  const missingVariables = requiredVariables.filter(
    (key) => !process.env[key]?.trim()
  );

  if (missingVariables.length > 0) {
    throw new Error(
      `Missing CI environment variables: ${
        missingVariables.join(", ")
      }`
    );
  }
}

// ============================================================
// BASE URL
// ============================================================

const baseURL =
  process.env.E2E_BASE_URL ??
  "http://127.0.0.1:8090";

// Validate the configured URL.

try {
  const parsedURL = new URL(baseURL);

  if (
    parsedURL.protocol !== "http:" &&
    parsedURL.protocol !== "https:"
  ) {
    throw new Error("Unsupported protocol");
  }
} catch {
  throw new Error(
    `Invalid E2E_BASE_URL: ${baseURL}`
  );
}

// ============================================================
// BROWSER CONFIGURATION
// ============================================================

// Local environment:
// Use the installed Google Chrome.
//
// CI environment:
// Use Playwright-managed Chromium unless explicitly overridden.

const browserChannel =
  process.env.E2E_CHANNEL ??
  (isCI ? undefined : "chrome");

// ============================================================
// PLAYWRIGHT CONFIGURATION
// ============================================================

export default defineConfig({
  // Test discovery

  testDir: "./e2e",

  // Prevent accidentally committed test.only statements.

  forbidOnly: isCI,

  // Test timeout

  timeout: 45_000,

  // Assertion timeout

  expect: {
    timeout: 10_000,
  },

  // Execution configuration

  fullyParallel: false,

  workers: 1,

  // Retry failed tests once in CI.

  retries: isCI ? 1 : 0,

  // ==========================================================
  // REPORTING
  // ==========================================================

  reporter: [
    ["list"],

    [
      "html",
      {
        open: "never",
        outputFolder: "e2e-report",
      },
    ],

    [
      "junit",
      {
        outputFile: "e2e-results/junit.xml",
      },
    ],
  ],

  outputDir: "e2e-results",

  // ==========================================================
  // BROWSER AND TEST SETTINGS
  // ==========================================================

  use: {
    baseURL,

    browserName: "chromium",

    ...(browserChannel
      ? { channel: browserChannel }
      : {}),

    headless: true,

    viewport: {
      width: 1500,
      height: 950,
    },

    locale: "tr-TR",

    // Failure diagnostics

    screenshot: "only-on-failure",

    trace: "retain-on-failure",

    video: "retain-on-failure",
  },
});