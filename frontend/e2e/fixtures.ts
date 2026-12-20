import { type Page, test as base, expect } from "@playwright/test";

type Watch = { consoleErrors: string[]; external: string[]; serverErrors: string[]; expectStatus: Set<number> };


/** Every test fails if the page logs an error, calls another origin, or gets a 5xx. */
export const test = base.extend<{ watch: Watch }>({
  watch: [
    async ({ page, baseURL }, use) => {
      // expectStatus: HTTP errors a test provokes on purpose (e.g. 409 duplicate); 401/403 always allowed
      const w: Watch = { consoleErrors: [], external: [], serverErrors: [], expectStatus: new Set([401, 403]) };
      const origin = new URL(baseURL!).origin;
      page.on("console", (m) => {
        const code = Number(/status of (\d{3})/.exec(m.text())?.[1]);
        if (m.type() === "error" && !w.expectStatus.has(code)) {
          w.consoleErrors.push(`${m.text()} ${m.location().url}`);
        }
      });
      page.on("pageerror", (e) => w.consoleErrors.push(String(e)));
      page.on("request", (r) => {
        const u = r.url();
        if (!u.startsWith(origin) && !u.startsWith("data:") && !u.startsWith("blob:")) w.external.push(u);
      });
      page.on("response", (r) => {
        if (r.status() >= 500) w.serverErrors.push(`${r.status()} ${r.url()}`);
      });
      await use(w);
      expect(w.external, "requests to other origins").toEqual([]);
      expect(w.serverErrors, "5xx responses").toEqual([]);
      expect(
        w.consoleErrors.filter((e) => !e.includes("world.pmtiles")),
        "console errors"
      ).toEqual([]);
    },
    { auto: true },
  ],
});
export { expect };

export async function login(page: Page, creds?: { email: string; password: string }): Promise<void> {
  const email = creds?.email ?? process.env.E2E_EMAIL;
  const password = creds?.password ?? process.env.E2E_PASSWORD;
  if (!email || !password) throw new Error("E2E_EMAIL / E2E_PASSWORD not set");
  await page.goto("/");
  await page.locator('input[type="email"]').fill(email);
  await page.locator('input[type="password"]').fill(password);
  await page.locator('form button[type="submit"]').click();
  await expect(page.locator("nav")).toBeVisible();
  await expect(page.locator('input[type="password"]')).toHaveCount(0);
}