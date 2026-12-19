import { expect, login, test } from "./fixtures";

test("wrong password shows an error and stays on the login form", async ({ page }) => {
  await page.goto("/");
  await page.locator('input[type="email"]').fill(process.env.E2E_EMAIL!);
  await page.locator('input[type="password"]').fill("definitely-wrong-password");
  await page.locator('form button[type="submit"]').click();
  await expect(page.getByText(/E-posta veya parola hatalı|Too many failed|Çok fazla başarısız/)).toBeVisible();
  await expect(page.locator("nav")).toHaveCount(0);
});

test("login, session survives reload, logout ends it", async ({ page }) => {
  await login(page);
  await expect(page.locator("nav")).toContainText(process.env.E2E_EMAIL!);
  await page.reload(); // access token is memory-only; the refresh token restores the session
  await expect(page.locator("nav")).toBeVisible();
  await page.getByRole("button", { name: /Çıkış|Log out/ }).click();
  await expect(page.locator('input[type="password"]')).toBeVisible();
  await page.reload();
  await expect(page.locator('input[type="password"]')).toBeVisible();
});

test("deep link without a session asks for login", async ({ page }) => {
  await page.goto("/verification");
  await expect(page.locator('input[type="password"]')).toBeVisible();
});

test("API refuses anonymous reads, UI sends security headers", async ({ page, request }) => {
  for (const path of ["/api/v1/events", "/api/v1/categories", "/api/v1/countries", "/api/v1/stats/kpi"]) {
    expect((await request.get(path)).status(), path).toBe(401);
  }
  const res = await page.goto("/");
  const csp = res!.headers()["content-security-policy"];
  expect(csp).toContain("default-src 'self'");
  expect(csp).toContain("connect-src 'self'");
  expect(res!.headers()["x-frame-options"]).toBe("DENY");
});
