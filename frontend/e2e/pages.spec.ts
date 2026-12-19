import { expect, login, test } from "./fixtures";

const pages: [string, RegExp][] = [
  ["/analysis", /Analiz/],
  ["/graph", /Bilgi Grafiği/],
  ["/verification", /İnceleme|Doğrulama/],
  ["/reports", /Raporlar/],
  ["/sources", /Kaynak/],
  ["/assistant", /Asistan|Soru/],
  ["/countries/TR", /Türkiye/],
  ["/documents", /Belge yükle/],
  ["/users", /Kullanıcı listesi/],
  ["/queue", /YZ işleme kuyruğu/],
  ["/safety", /Güvenlikle ilgili olay yoğunluğu/],
];

for (const [path, heading] of pages) {
  test(`page ${path} renders without errors`, async ({ page }) => {
    await login(page);
    await page.goto(path);
    await expect(page.getByRole("button", { name: "Çıkış" })).toBeVisible(); // still signed in
    await expect(page.locator("main")).toContainText(heading);
    await page.waitForLoadState("networkidle");
  });
}

test("admin sees the AI queue: summary, filters, pending list (read only)", async ({ page }) => {
  await login(page);
  await page.getByRole("link", { name: "Kuyruk", exact: true }).click();
  await expect(page.getByTestId("queue-summary")).toContainText("Sırada");
  const prio = page.getByTestId("queue-priority");
  await expect(prio.getByTestId("priority-group-turkiye")).toContainText("Türkiye ×");
  await expect(prio).toContainText("hiçbir haber silinmez"); // order only, stated on the page
  const cap = page.getByTestId("queue-capacity");
  await expect(cap).toContainText("Gereken kapasite");
  await expect(cap).toContainText("GPU kullanımı donanımdan okunamıyor"); // the proxy is labelled as such
  await expect(page.getByTestId("queue-usage")).toContainText("Girdi token");
  await expect(page.getByTestId("queue-usage")).toContainText("fatura değildir"); // estimate, labelled
  await expect(page.getByTestId("queue-what-if")).toContainText("liste fiyatı"); // dated list prices, approximate
  await expect(page.getByLabel("Yalnız videolu")).toBeVisible();
  await expect(page.locator("main table, main").first()).toContainText(/Sıra|Bu süzgeçle haber yok/);
});

test("graph: topic → event → party opens step by step, a party narrows to the pair (read only)", async ({ page }) => {
  await login(page);
  await page.goto("/graph");
  await page.getByLabel("Ülke veya kuruluş yaz…").fill("türki");
  await page.getByTestId("party-options").getByRole("button", { name: /^Türkiye/ }).first().click();
  await expect(page).toHaveURL(/center=country(:|%3A)TR/);
  await page.getByLabel(/ikinci taraf/).click(); // offers who appears with Türkiye, no typing needed
  await page.getByTestId("party-options").getByRole("button").first().click();
  await expect(page).toHaveURL(/with=/);
  await page.getByTestId("graph-event").first().click();
  await expect(page.getByRole("link", { name: "Olay sayfası" })).toHaveAttribute("href", /^\/events\//);
  await page.locator('[data-testid="graph-party"][aria-pressed="true"]').click(); // clicking the second party again releases it
  await expect(page).not.toHaveURL(/with=/);
  const topic = page.getByTestId("graph-topic").first();
  await expect(topic).toHaveAttribute("aria-expanded", "true");
  await topic.click();
  await expect(page.getByTestId("graph-event")).toHaveCount(0);
});

test("statistics always carry their data provenance", async ({ page }) => {
  await login(page);
  await page.goto("/analysis");
  await expect(page.getByText(/Veri:|Data:/).first()).toBeVisible();
});

test("safety page: area layer and trip check from our own API (read only)", async ({ page }) => {
  await login(page);
  const layer = page.waitForResponse((r) => r.url().includes("/api/v1/safety/danger"));
  await page.getByRole("link", { name: "Güvenlik" }).click();
  expect((await layer).ok()).toBeTruthy();
  await expect(page.getByText(/olasılık, risk puanı ya da resmî seyahat tavsiyesi değildir/)).toBeVisible();
  await expect(page.getByTestId("safety-map")).toBeVisible();
  const searched = page.waitForResponse((r) => r.url().includes("/api/v1/safety/search"));
  await page.getByLabel("Yer ara").fill("Ankara");
  expect((await searched).ok()).toBeTruthy();
  const check = page.getByTestId("search-results").getByRole("button", { name: "Kontrol et" });
  await expect(page.getByTestId("search-results")).toBeVisible();
  test.skip((await check.count()) === 0, "no gazetteer loaded in this database");
  await check.first().click();
  await expect(page.getByTestId("trip-windows")).toContainText("Son 7 gün");
});

test("country page shows what states did with each other", async ({ page }) => {
  await login(page);
  await page.goto("/countries/TR");
  const box = page.getByTestId("state-topics");
  await expect(box).toBeVisible();
  await expect(box.locator("details, .text-slate-500").first()).toBeVisible();
});

test("past ties and patterns are shown with the years they cover", async ({ page }) => {
  await login(page);
  await page.goto("/relations/TR/US");
  await expect(page.getByTestId("past-ties")).toContainText("veri setlerinden");
  await expect(page.getByTestId("assessment")).toContainText("doğrulanmış bilgi değildir");
  await page.goto("/analysis");
  await expect(page.getByTestId("patterns")).toContainText("Kuralla üretilir");
});

test("all categories can be selected and cleared at once", async ({ page }) => {
  await login(page);
  await page.goto("/");
  await page.getByRole("button", { name: "Tümünü seç" }).click();
  const clear = page.getByRole("button", { name: "Seçimi kaldır" });
  await expect(clear).toBeVisible();
  await clear.click();
  await expect(page.getByRole("button", { name: "Tümünü seç" })).toBeVisible();
});
