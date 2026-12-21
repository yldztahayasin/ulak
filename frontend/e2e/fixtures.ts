import {
  type Page,
  test as base,
  expect,
} from "@playwright/test";

// ============================================================
// TYPES
// ============================================================

type Watch = {
  consoleErrors: string[];
  external: string[];
  serverErrors: string[];
  expectStatus: Set<number>;
};

type Credentials = {
  email: string;
  password: string;
};

// ============================================================
// AUTOMATIC TEST MONITORING
// ============================================================

export const test = base.extend<{ watch: Watch }>({
  watch: [
    async ({ page, baseURL }, use) => {
      if (!baseURL) {
        throw new Error(
          "Playwright baseURL is not configured."
        );
      }

      const origin = new URL(baseURL).origin;

      const w: Watch = {
        consoleErrors: [],
        external: [],
        serverErrors: [],
        expectStatus: new Set([401, 403]),
      };

      // ------------------------------------------------------
      // Browser console errors
      // ------------------------------------------------------

      page.on("console", (message) => {
        if (message.type() !== "error") {
          return;
        }

        const code = Number(
          /status of (\d{3})/.exec(message.text())?.[1]
        );

        if (!w.expectStatus.has(code)) {
          w.consoleErrors.push(
            `${message.text()} ${message.location().url}`
          );
        }
      });

      // ------------------------------------------------------
      // Unhandled JavaScript errors
      // ------------------------------------------------------

      page.on("pageerror", (error) => {
        w.consoleErrors.push(String(error));
      });

      // ------------------------------------------------------
      // External network requests
      // ------------------------------------------------------

      page.on("request", (request) => {
        const url = request.url();

        if (
          url.startsWith("data:") ||
          url.startsWith("blob:")
        ) {
          return;
        }

        try {
          const requestOrigin = new URL(url).origin;

          if (requestOrigin !== origin) {
            w.external.push(url);
          }
        } catch {
          w.external.push(url);
        }
      });

      // ------------------------------------------------------
      // Backend server errors
      // ------------------------------------------------------

      page.on("response", (response) => {
        if (response.status() >= 500) {
          w.serverErrors.push(
            `${response.status()} ${response.url()}`
          );
        }
      });

      // ------------------------------------------------------
      // Execute test
      // ------------------------------------------------------

      await use(w);

      // ------------------------------------------------------
      // Post-test validation
      // ------------------------------------------------------

      expect(
        w.external,
        "Unexpected requests to external origins"
      ).toEqual([]);

      expect(
        w.serverErrors,
        "Backend returned HTTP 5xx responses"
      ).toEqual([]);

      expect(
        w.consoleErrors.filter(
          (error) => !error.includes("world.pmtiles")
        ),
        "Unexpected browser console errors"
      ).toEqual([]);
    },
    {
      auto: true,
    },
  ],
});

export { expect };

// ============================================================
// AUTHENTICATION HELPER
// ============================================================

export async function login(
  page: Page,
  creds?: Credentials
): Promise<void> {
  const email =
    creds?.email ?? process.env.E2E_EMAIL;

  const password =
    creds?.password ?? process.env.E2E_PASSWORD;

  if (!email || !password) {
    throw new Error(
      "E2E_EMAIL / E2E_PASSWORD environment variables are not set."
    );
  }

  // Open login page.

  await page.goto("/", {
    waitUntil: "domcontentloaded",
  });

  // Locate login controls.

  const emailInput = page.locator(
    'input[type="email"]'
  );

  const passwordInput = page.locator(
    'input[type="password"]'
  );

  const submitButton = page.locator(
    'form button[type="submit"]'
  );

  // Wait for login form.

  await expect(emailInput).toBeVisible();
  await expect(emailInput).toBeEnabled();

  await expect(passwordInput).toBeVisible();
  await expect(passwordInput).toBeEnabled();

  await expect(submitButton).toBeVisible();
  await expect(submitButton).toBeEnabled();

  // Enter credentials.

  await emailInput.fill(email);
  await passwordInput.fill(password);

  // Submit login form.

  await submitButton.click();

  // Verify successful authentication.

  await expect(
    page.locator("nav"),
    "Navigation was not displayed after login."
  ).toBeVisible({
    timeout: 15000,
  });

  await expect(
    passwordInput,
    "Login form is still displayed after authentication."
  ).toHaveCount(0, {
    timeout: 15000,
  });
}