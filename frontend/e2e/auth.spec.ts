import { expect, login, test } from "./fixtures";

function requireEmail(): string {
  const email = process.env.E2E_EMAIL;

  if (!email?.trim()) {
    throw new Error("E2E_EMAIL is not configured.");
  }

  return email;
}

// ============================================================
// 1. INVALID PASSWORD
// ============================================================

test("wrong password shows an error and stays on the login form", async ({
  page,
}) => {
  const email = requireEmail();

  await page.goto("/", {
    waitUntil: "domcontentloaded",
  });

  const emailInput = page.locator('input[type="email"]');
  const passwordInput = page.locator('input[type="password"]');
  const submitButton = page.locator('form button[type="submit"]');

  await expect(emailInput).toBeVisible();
  await expect(emailInput).toBeEnabled();

  await expect(passwordInput).toBeVisible();
  await expect(passwordInput).toBeEnabled();

  await expect(submitButton).toBeVisible();
  await expect(submitButton).toBeEnabled();

  await emailInput.fill(email);
  await passwordInput.fill("definitely-wrong-password");

  await submitButton.click();

  await expect(
    page.getByText(/E-posta veya parola hatalı|Invalid email or password/i),
    "Invalid credentials must produce an authentication error.",
  ).toBeVisible({
    timeout: 15_000,
  });

  await expect(page.locator("nav")).toHaveCount(0);

  await expect(emailInput).toBeVisible();
  await expect(passwordInput).toBeVisible();
});

// ============================================================
// 2. LOGIN, SESSION PERSISTENCE AND LOGOUT
// ============================================================

test("login, session survives reload, logout ends it", async ({
  page,
}) => {
  const email = requireEmail();

  await login(page);

  const navigation = page.locator("nav");
  const passwordInput = page.locator('input[type="password"]');

  await expect(navigation).toBeVisible();

  await expect(navigation).toContainText(email);

  // Access token is memory-only.
  // The refresh token must restore the authenticated session.

  await page.reload({
    waitUntil: "domcontentloaded",
  });

  await expect(
    navigation,
    "Authenticated session was not restored after reload.",
  ).toBeVisible({
    timeout: 15_000,
  });

  await expect(navigation).toContainText(email);

  await expect(passwordInput).toHaveCount(0);

  const logoutButton = page.getByRole("button", {
    name: /Çıkış|Log out/i,
  });

  await expect(logoutButton).toBeVisible();
  await expect(logoutButton).toBeEnabled();

  await logoutButton.click();

  await expect(passwordInput).toBeVisible({
    timeout: 15_000,
  });

  await expect(navigation).toHaveCount(0);

  // Reloading after logout must not restore the session.

  await page.reload({
    waitUntil: "domcontentloaded",
  });

  await expect(passwordInput).toBeVisible();

  await expect(navigation).toHaveCount(0);
});

// ============================================================
// 3. UNAUTHENTICATED DEEP LINK
// ============================================================

test("deep link without a session asks for login", async ({
  page,
}) => {
  await page.goto("/verification", {
    waitUntil: "domcontentloaded",
  });

  await expect(
    page.locator('input[type="email"]'),
  ).toBeVisible();

  await expect(
    page.locator('input[type="password"]'),
  ).toBeVisible();

  await expect(
    page.locator('form button[type="submit"]'),
  ).toBeVisible();

  await expect(page.locator("nav")).toHaveCount(0);
});

// ============================================================
// 4. ANONYMOUS API ACCESS AND SECURITY HEADERS
// ============================================================

test("API refuses anonymous reads, UI sends security headers", async ({
  page,
  request,
}) => {
  const protectedEndpoints = [
    "/api/v1/events",
    "/api/v1/categories",
    "/api/v1/countries",
    "/api/v1/stats/kpi",
  ];

  for (const path of protectedEndpoints) {
    const response = await request.get(path, {
      failOnStatusCode: false,
      maxRedirects: 0,
    });

    expect(
      response.status(),
      `Anonymous access must be rejected: ${path}`,
    ).toBe(401);
  }

  const response = await page.goto("/", {
    waitUntil: "domcontentloaded",
  });

  if (!response) {
    throw new Error("The frontend did not return an HTTP response.");
  }

  expect(
    response.ok(),
    "The frontend returned an unsuccessful HTTP response.",
  ).toBe(true);

  const headers = response.headers();

  const csp = headers["content-security-policy"];

  expect(
    csp,
    "Content-Security-Policy header is missing.",
  ).toBeTruthy();

  expect(csp).toContain("default-src 'self'");

  expect(csp).toContain("connect-src 'self'");

  expect(
    headers["x-frame-options"],
    "Clickjacking protection is missing or incorrect.",
  ).toBe("DENY");
});