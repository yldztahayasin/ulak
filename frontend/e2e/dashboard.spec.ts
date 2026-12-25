import { expect, login, test } from "./fixtures";


test.beforeEach(async ({ page }) => {
  await login(page);
});

test("dashboard shows KPIs, map, timeline and the event list", async ({ page }) => {
  await expect(page.getByText(/^(Olay|Events)$/).first()).toBeVisible();
  await expect(page.locator("canvas.maplibregl-canvas")).toBeVisible();
  await expect(page.getByText(/ZAMAN ÇİZELGESİ|Zaman çizelgesi|Timeline/i).first()).toBeVisible();
  // map honesty notes are always shown
  await expect(page.getByText(/olayın tam noktası değil|not the exact spot/i).first()).toBeVisible();
  await expect(page.getByText(/kuvvet konumları haritada yoktur|force positions are never on the map/i).first()).toBeVisible();
});

/** A fresh installation (CI) has no events yet: event-dependent tests are skipped, not failed. */
async function requireEvents(page: import("@playwright/test").Page) {
  await page.waitForLoadState("domcontentloaded");

  const eventLinks = page.locator('a[href^="/events/"]');

  await expect(eventLinks.first()).toBeVisible({
    timeout: 15000
  });
}

test("map legend sits below the map, not over it", async ({ page }) => {
  const legend = page.getByTestId("map-legend");
  await expect(legend).toBeVisible();
  // polled: MapLibre resizes its canvas a moment after the legend text has taken its height
  await expect
    .poll(async () => {
      const map = (await page.locator("canvas.maplibregl-canvas").boundingBox())!;
      const box = (await legend.boundingBox())!;
      return box.y - (map.y + map.height);
    })
    .toBeGreaterThanOrEqual(-1);
});

test("map layers start uncluttered, are remembered, and the map goes fullscreen", async ({ page }) => {
  const layers = page.getByTestId("map-layers");
  await expect(layers.getByLabel("Ülke bağlantıları")).not.toBeChecked();
  await expect(layers.getByLabel("Ülke baloncukları")).not.toBeChecked();
  await layers.getByLabel("Ülke bağlantıları").check();
  await page.reload();
  await expect(page.getByTestId("map-layers").getByLabel("Ülke bağlantıları")).toBeChecked();
  await page.getByTestId("map-layers").getByLabel("Ülke bağlantıları").uncheck(); // leave the browser state as found

  await page.getByRole("button", { name: /Tam ekran/ }).click();
  await expect.poll(() => page.evaluate(() => !!document.fullscreenElement)).toBe(true);
  await expect(page.getByTestId("map-legend")).toBeVisible();
  await page.getByRole("button", { name: /Tam ekrandan çık/ }).click();
  await expect.poll(() => page.evaluate(() => !!document.fullscreenElement)).toBe(false);
});

test("event rows show the report time the list is sorted by", async ({ page }) => {
  await requireEvents(page);
  const first = page.getByTestId("event-dates").first();
  await expect(first).toContainText(/Haber: \d{2}\.\d{2}\.\d{4} \d{2}:\d{2}/);
});

test("breaking ticker scrolls the latest events and links to them", async ({ page }) => {
  await requireEvents(page);
  // reduced motion: the band stands still (scrolls by hand), so the link is stable to click
  await page.emulateMedia({ reducedMotion: "reduce" });
  const ticker = page.getByTestId("news-ticker");
  await expect(ticker).toBeVisible();
  await expect(ticker).toContainText(/Son dakika|Latest/i);
  const first = ticker.locator('a[href^="/events/"]:not([aria-hidden])').first();
  const href = await first.getAttribute("href");
  await first.click();
  await expect(page).toHaveURL(new RegExp(`${href}$`));
});

test("event detail opens from the list and shows its sources", async ({ page }) => {
  await requireEvents(page);
  // the event list's rows (the ticker above also links to events)
  const first = page.locator('a[href^="/events/"]:not([data-testid="news-ticker"] *)').first();
  const title = (await first.locator("div").nth(1).innerText()).trim();
  await first.click();
  await expect(page).toHaveURL(/\/events\/[0-9a-f-]{36}$/);
  await expect(page.locator("h1")).toBeVisible();
  expect(title.length).toBeGreaterThan(0);
  // source links leave the app only via explicit external anchors (never auto-loaded)
  for (const a of await page.locator('a[target="_blank"]').all()) {
    expect(await a.getAttribute("rel")).toContain("noopener");
  }
});

test("category filter narrows the event query", async ({ page }) => {
  const req = page.waitForRequest((r) => r.url().includes("/api/v1/events") && /category/.test(r.url()));
  // by name (seeded category): a positional pick could hit the map's already-checked layer toggles
  await page.getByRole("checkbox", { name: "Savunma anlaşmaları" }).check();
  const url = new URL((await req).url());
  expect([...url.searchParams.keys()].some((k) => k.startsWith("category"))).toBe(true);
});

test("video filter adds has_video to the event query", async ({ page }) => {
  const req = page.waitForRequest((r) => r.url().includes("/api/v1/events?") && r.url().includes("has_video=true"));
  await page.getByLabel("Yalnız videolu haberler").check();
  expect(new URL((await req).url()).searchParams.get("has_video")).toBe("true");
});

test("language switch EN/TR changes the interface", async ({ page }) => {
  await page.getByRole("button", { name: "en", exact: true }).click();
  await expect(page.locator("nav")).toContainText("Dashboard");
  await page.getByRole("button", { name: "tr", exact: true }).click();
  await expect(page.locator("nav")).toContainText("Gösterge Paneli");
});

test("event-site layers (points, province/district areas) load from our own API", async ({ page }) => {
  await page.waitForLoadState("networkidle"); // do not catch the first load's responses
  const [places, areas] = await Promise.all([
    page.waitForResponse((r) => r.url().includes("/api/v1/map/locations")),
    page.waitForResponse((r) => r.url().includes("/api/v1/map/areas")),
    page.reload(),
  ]);
  expect(places.ok() && areas.ok()).toBeTruthy();
  const fc = await areas.json();
  expect(fc.type).toBe("FeatureCollection");
  for (const f of (await places.json()).features) expect(typeof f.properties.is_new).toBe("boolean");
  await expect(page.getByTestId("map-legend")).toContainText("YENİ");
  await expect(page.getByLabel("Olay yerleri")).toBeChecked();
});

test("world basemap (if installed) is read from our own server in ranges", async ({ page, request }) => {
  const head = await request.head("/basemap/world.pmtiles");
  test.skip(!head.ok(), "basemap not installed (OPERATIONS.md §9)");
  const ranged = page.waitForResponse((r) => r.url().endsWith("/basemap/world.pmtiles") && r.status() === 206);
  const glyphs = page.waitForResponse((r) => r.url().includes("/basemap/assets/fonts/") && r.ok());
  await page.reload();
  await ranged;
  await glyphs;
  await expect(page.getByText(/OpenStreetMap/).first()).toBeAttached();
  expect((await request.get("/basemap/")).status()).toBe(404); // nothing else in the folder is served
});
