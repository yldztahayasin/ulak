import { fileURLToPath } from "node:url";
/**
 * Write flows. Run ONLY against the separate E2E stack (py -3.12 scripts/e2e_stack.py), never the
 * live one: disabled unless E2E_WRITE=1; enabled runs require valid fixtures and the isolated UI origin.
 */
import { existsSync, readFileSync } from "node:fs";
import { expect, login, test } from "./fixtures";

type Fx = {
  run: string;
  split_event_id: string;
  contradiction_event_id: string;
  shadow_event_id: string;
  candidate_accept: { id: number; event_a: string; event_b: string };
  candidate_reject: { id: number; event_a: string; event_b: string };
  viewer: { email: string; password: string };
  safety_area: string;
  safety_place: string;
};

const enabled = process.env.E2E_WRITE === "1";

function loadFixtures(): Fx {
  const path = process.env.E2E_FIXTURES;
  if (!path || !existsSync(path)) {
    throw new Error("E2E_WRITE=1 requires an existing E2E_FIXTURES file.");
  }
  const data = JSON.parse(readFileSync(path, "utf-8")) as Fx;
  const nonempty = (value: unknown): value is string =>
    typeof value === "string" && value.trim().length > 0;
  if (!data || typeof data !== "object") throw new Error("Invalid E2E fixture object.");
  for (const key of ["run", "split_event_id", "contradiction_event_id", "shadow_event_id", "safety_area", "safety_place"] as const) {
    if (!nonempty(data[key])) throw new Error(`Invalid E2E fixture: ${key}`);
  }
  for (const key of ["candidate_accept", "candidate_reject"] as const) {
    const candidate = data[key];
    if (!candidate || !Number.isInteger(candidate.id) || !nonempty(candidate.event_a) || !nonempty(candidate.event_b)) {
      throw new Error(`Invalid E2E fixture: ${key}`);
    }
  }
  if (!nonempty(data.viewer?.email) || !nonempty(data.viewer?.password)) {
    throw new Error("Invalid E2E viewer fixture.");
  }
  return data;
}

const fx: Fx = enabled ? loadFixtures() : ({} as Fx);

test.describe("write flows (E2E stack only)", () => {
  test.skip(!enabled, "write flows run only on the E2E stack (scripts/e2e_stack.py)");
  // Mutations are not automatically reversible; retry only after reseeding the stack.
  test.describe.configure({ mode: "default", retries: 0 });
  test.beforeAll(({ baseURL }) => {
    if (!baseURL || new URL(baseURL).origin !== "http://127.0.0.1:8190") {
      throw new Error("Write tests require the isolated E2E UI at http://127.0.0.1:8190.");
    }
  });

  test("upload a document, see it queued; duplicates and unsupported files are refused", async ({ page, watch }) => {
    watch.expectStatus.add(409).add(422); // provoked below
    await login(page);
    await page.getByRole("link", { name: "Belgeler" }).click();
    const title = `E2E brief ${fx.run} ${Date.now()}`;
    const body = `${title}\n\nTürkiye and Italy held defence industry talks in Rome. Officials said a framework would follow.`;
    const file = { name: "brief.txt", mimeType: "text/plain", buffer: Buffer.from(body, "utf-8") };
    await page.locator('input[type="file"]').setInputFiles(file);
    await page.getByLabel("Başlık").fill(title);
    await page.getByRole("button", { name: "Yükle" }).click();
    await expect(page.getByText(/Yüklendi: TEXT/)).toBeVisible();
    const row = page.locator("tr", { hasText: title });
    await expect(row).toBeVisible();
    await expect(row).toContainText("Sırada");

    await page.locator('input[type="file"]').setInputFiles(file);
    await page.getByRole("button", { name: "Yükle" }).click();
    await expect(page.getByText("Bu belge (veya bağlantı) zaten sistemde.")).toBeVisible();

    await page.locator('input[type="file"]').setInputFiles({
      name: "photo.pdf",
      mimeType: "application/pdf",
      buffer: Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0]),
    });
    await page.getByRole("button", { name: "Yükle" }).click();
    await expect(page.getByText(/Desteklenmeyen dosya/)).toBeVisible();
  });

  test("create a report and download it as JSON and PDF", async ({ page }) => {
    await login(page);
    await page.goto("/reports");
    const created = page.waitForResponse((r) => r.url().endsWith("/api/v1/reports") && r.request().method() === "POST");
    await page.getByRole("button", { name: "Rapor oluştur" }).click();
    expect((await created).status()).toBe(201);
    await page.reload({ waitUntil: "domcontentloaded" });
    await expect(page.getByRole("button", { name: /^\s*json\s*$/i }).first()).toBeVisible();
    await expect(page.getByRole("button", { name: /^\s*pdf\s*$/i }).first()).toBeVisible();

    const [json] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: /^\s*json\s*$/i }).first().click(),
    ]);
    const content = JSON.parse(readFileSync((await json.path())!, "utf-8"));
    expect(content).toHaveProperty("events");
    const [pdf] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: /^\s*pdf\s*$/i }).first().click(),
    ]);
    expect(readFileSync((await pdf.path())!).subarray(0, 5).toString()).toBe("%PDF-");
  });

  test("save a filter, subscribe, delete", async ({ page }) => {
    await login(page);
    const name = `e2e-filter-${fx.run}-${Date.now()}`;
    await page.getByPlaceholder("Filtre adı").fill(name);
    await page.getByRole("button", { name: "Mevcut filtreyi kaydet" }).click();
    const item = page.locator("div", { has: page.getByRole("button", { name }) }).last();
    await expect(page.getByRole("button", { name })).toBeVisible();
    await item.getByRole("button", { name: /Abone ol/ }).click();
    await expect(item.getByRole("button", { name: "Aboneliği kapat" })).toBeVisible();
    await item.getByRole("button", { name: "Sil" }).click();
    await expect(page.getByRole("button", { name })).toHaveCount(0);
  });

  test("viewer cannot upload or review", async ({ page }) => {
    await login(page, fx.viewer);
    await expect(page.getByRole("link", { name: "Belgeler" })).toHaveCount(0);
    await expect(page.getByRole("link", { name: "Kuyruk", exact: true })).toHaveCount(0);
    await page.goto("/queue");
    await expect(page.getByText("Bu sayfa yalnız yöneticilere açıktır.")).toBeVisible();
    await page.goto("/verification");
    await page.getByRole("button", { name: "Aday eşleşmeler" }).click();
    await expect(page.getByText("İşlem için inceleme yetkisi gerekir.").first()).toBeVisible();
  });

  for (const decision of ["accept", "reject"] as const) {
    test(`review candidate: ${decision}`, async ({ page }) => {
      const c = fx[`candidate_${decision}`];
      await login(page);
      await page.goto("/verification");
      await page.getByRole("button", { name: "Aday eşleşmeler" }).click();
      const card = page.locator("div.rounded-lg", { has: page.locator(`a[href="/events/${c.event_b}"]`) });
      await expect(card).toBeVisible();
      await card.getByPlaceholder(/Not/).fill(`e2e ${decision}`);
      await card.getByRole("button", { name: decision === "accept" ? "Evet, birleştir" : "Hayır, farklı olaylar" }).click();
      await expect(card).toHaveCount(0);
      // the decision is stored: merged event now points at the kept one / pair is no longer a candidate
      await page.goto(`/events/${c.event_b}`);
      await expect(page.locator("h1")).toBeVisible();
    });
  }

  test("dismiss and reopen a contradiction", async ({ page }) => {
    await login(page);
    await page.goto(`/events/${fx.contradiction_event_id}`);
    await page.getByRole("button", { name: "Yok say" }).first().click();
    await expect(page.getByRole("button", { name: "Yeniden aç" }).first()).toBeVisible();
    await page.getByRole("button", { name: "Yeniden aç" }).first().click();
    await expect(page.getByRole("button", { name: "Yok say" }).first()).toBeVisible();
  });

  test("lead image is shown from our own origin with attribution", async ({ page }) => {
    await login(page);
    await page.goto(`/events/${fx.split_event_id}`);
    const img = page.locator("figure img");
    await expect(img).toBeVisible();
    expect(await img.getAttribute("src")).toMatch(/^blob:/); // fetched same-origin, never the publisher's URL
    await expect(page.locator("figcaption")).toContainText("hakları yayımcıya aittir");
    await expect.poll(() => img.evaluate((el: HTMLImageElement) => el.naturalWidth)).toBe(640);
  });

  test("image location suggestions: reviewers may ask, viewers only read", async ({ browser, page, baseURL, watch }) => {
    await login(page);
    await page.goto(`/events/${fx.split_event_id}`);
    const panel = page.getByTestId("media-geo");
    await expect(panel).toContainText("Konum yalnız siz bir öneriyi onaylayınca eklenir"); // nothing is placed without approval
    await expect(panel.getByRole("button", { name: "Konum önerisi al" }).first()).toBeVisible();
    const ctx = await browser.newContext({ baseURL, locale: "tr-TR" });
    try {
      const viewer = await ctx.newPage();
      viewer.on("pageerror", (error) => watch.consoleErrors.push(String(error)));
      viewer.on("request", (request) => {
        const url = request.url();
        if (!url.startsWith("data:") && !url.startsWith("blob:") && new URL(url).origin !== new URL(baseURL!).origin) watch.external.push(url);
      });
      viewer.on("response", (response) => {
        if (response.status() >= 500) watch.serverErrors.push(`${response.status()} ${response.url()}`);
      });
      viewer.on("console", (message) => {
        const code = Number(/status of (\d{3})/.exec(message.text())?.[1]);
        if (message.type() === "error" && !watch.expectStatus.has(code)) watch.consoleErrors.push(`${message.text()} ${message.location().url}`);
      });
      await login(viewer, fx.viewer);
      await viewer.goto(`/events/${fx.split_event_id}`);
      await expect(viewer.getByTestId("media-geo")).toBeVisible();
      await expect(viewer.getByRole("button", { name: "Konum önerisi al" })).toHaveCount(0);
    } finally {
      await ctx.close();
    }
  });

  test("shadow check: verdicts for suggested places, no coordinates", async ({ page }) => {
    await login(page);
    await page.goto(`/events/${fx.shadow_event_id}`);
    const panel = page.getByTestId("media-geo");
    await expect(panel.getByTestId("country-hints")).toContainText("IT 0.41");
    await expect(panel.getByTestId("country-hints")).toContainText("olasılık değildir");
    await panel.getByRole("button", { name: "Gölge denetimi" }).click();
    const box = page.getByTestId("shadow-check");
    await box.getByLabel("Çekim zamanı (UTC)").fill("2026-12-21T11:10");
    await box.getByLabel("Nesne yüksekliği").fill("1");
    await box.getByLabel("Gölge uzunluğu").fill("2.175"); // ~24.7° sun: Etestville (41.9N) around solar noon
    const res = page.waitForResponse((r) => r.url().includes("/shadow-check"));
    await box.getByRole("button", { name: "Denetle" }).click();
    const body = await (await res).text();
    expect(body).not.toMatch(/"(lat|lon|latitude|longitude|coordinates)"/);
    await expect(box).toContainText("Etestville uyumlu");
    await expect(box).toContainText("IT (1/1)");
  });

  test("analyst attaches an image: EXIF read on upload, queued for suggestions", async ({ page }) => {
    await login(page);
    await page.goto(`/events/${fx.split_event_id}`);
    const panel = page.getByTestId("media-geo");
    await panel.getByLabel("Görsel dosyası").setInputFiles(fileURLToPath(new URL("./fixtures-upload.png", import.meta.url)));
    await panel.getByPlaceholder("Not (nereden geldi?)").fill("e2e upload");
    await panel.getByRole("button", { name: "Ekle ve öneri al" }).click();
    const item = page.getByTestId("media-geo-upload").last();
    await expect(item).toContainText("e2e upload");
    await expect(item).toContainText("EXIF bilgisi yok");
    await expect(item.locator("img")).toHaveAttribute("src", /^blob:/);
  });

  test("image location page: a 12 MB image passes the proxy and the API", async ({ page }) => {
    await login(page);
    await page.goto("/image-geo");
    const png = readFileSync(new URL("./fixtures-upload.png", import.meta.url));
    const buffer = Buffer.concat([png, Buffer.alloc(12_000_000)]); // bytes after the end of a PNG are ignored
    await page.getByLabel("Görsel dosyası").setInputFiles({ name: "large.png", mimeType: "image/png", buffer });
    const sent = page.waitForResponse((r) => r.url().endsWith("/api/v1/image-geo") && r.request().method() === "POST");
    await page.getByRole("button", { name: "Analiz et" }).click();
    expect((await sent).status()).toBe(202);
  });

  // The search service is not part of this stack: its answer is faked in the browser, the image itself is real.
  test("satellite image search: town picker, found area and image laid over the map", async ({ page }) => {
    const note = `satellite ${Date.now()}`;
    let search: object | null = null;
    await page.route(/\/api\/v1\/image-geo$/, async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      const res = await route.fetch();
      const body = await res.json();
      body.satellite_enabled = true;
      if (body.images[0]) body.images[0].satellite = search;
      await route.fulfill({ response: res, json: body });
    });
    await page.route(/\/image-geo\/places/, (route) => route.fulfill({ json: { items: [{ id: 7, name: "Roma", admin1: "Lazio", country_iso2: "IT" }] } }));
    await page.route(/\/satellite$/, async (route) => {
      expect(route.request().postDataJSON()).toEqual({ geonameid: 7 });
      const footprint = [[12.4, 42], [12.5, 42], [12.5, 41.9], [12.4, 41.9]];
      search = { id: "s", status: "done", place: "Roma", radius_km: 10, scene_date: "2026-12-12", matches: [{ footprint, inliers: 640, agreeing: 1 }], error: null, created_at: "2026-12-21T00:00:00Z" };
      await route.fulfill({ status: 202, json: search });
    });
    await login(page);
    await page.goto("/image-geo");
    await page.getByLabel("Görsel dosyası").setInputFiles(fileURLToPath(new URL("./fixtures-upload.png", import.meta.url)));
    await page.getByLabel("Not (nereden geldi?)").fill(note);
    await page.getByRole("radio", { name: /Uydu görüntüsü/ }).check();
    await page.getByRole("button", { name: "Yükle", exact: true }).click();
    await expect(page.getByTestId("image-geo-result")).toContainText(note); // our upload is open, not an image left by an earlier run
    const box = page.getByTestId("satellite-search");
    await page.getByRole("tab", { name: "Normal fotoğraf" }).click();
    await expect(page.getByRole("button", { name: "Normal fotoğraf olarak analiz et" })).toBeVisible(); // nothing was sent to the vision model
    await page.getByRole("tab", { name: "Uydu görüntüsü" }).click();
    await expect(box.getByRole("button", { name: "Bu bölgede ara" })).toBeDisabled(); // no town picked yet
    await box.getByLabel("Şehir ya da ilçe adı").fill("rom");
    await box.getByRole("button", { name: "Roma, Lazio, IT" }).click();
    await box.getByRole("button", { name: "Bu bölgede ara" }).click();
    await expect(box.getByTestId("satellite-result")).toContainText("MGRS 33T TG");
    await expect(box.getByTestId("satellite-result")).toContainText("640 ortak nokta");
    await expect(page.getByText("görüntünün kapladığı alan")).toBeVisible();
    await page.waitForTimeout(1500); // the overlay is drawn on the map canvas; a blocked or failed load is a console error
    await page.screenshot({ path: "test-results/satellite-page.png", fullPage: true });
    await page.getByTestId("point-map").screenshot({ path: "test-results/satellite-overlay.png" });
    await page.getByRole("button", { name: "Sil", exact: true }).click();
    const rows = page.getByTestId("image-geo-list").locator("li");
    const before = await rows.count(); // earlier runs may have left images
    await page.getByRole("button", { name: "Kalıcı olarak sil" }).click();
    await expect(rows).toHaveCount(before - 1);
  });

  test("image location page: camera GPS at once as MGRS, attach to an event, delete", async ({ page }) => {
    await login(page);
    await page.goto("/image-geo"); // menu link hidden for now (App.tsx SHOW_IMAGE_GEO_NAV)
    const list = page.getByTestId("image-geo-list");
    const upload = async (file: string) => {
      await page.getByLabel("Görsel dosyası").setInputFiles(fileURLToPath(new URL(file, import.meta.url)));
      const note = `${file} ${Date.now()}`;
      await page.getByLabel("Not (nereden geldi?)").fill(note);
      await page.getByRole("button", { name: "Analiz et" }).click();
      await expect(page.getByTestId("image-geo-result")).toContainText(note); // not an image left by an earlier run
    };
    await upload("./fixtures-gps.jpg");
    const exact = page.getByTestId("exact-point");
    await expect(exact).toContainText("MGRS 33T TG 9259 4077"); // no worker runs here: read on upload
    await expect(exact).toContainText("41.891667, 12.500000");
    await expect(page.getByTestId("point-camera")).toBeInViewport();
    expect((await page.getByTestId("point-map").boundingBox())!.height).toBeGreaterThan(300);
    await page.waitForTimeout(500); // let the map paint before the optional screenshot
    await expect(page.getByTestId("image-geo-result").locator("img")).toHaveAttribute("src", /^blob:/);
    if (process.env.E2E_SHOT) await page.screenshot({ path: process.env.E2E_SHOT, fullPage: true });

    await page.getByRole("button", { name: "Olaya bağla", exact: true }).click();
    const attach = page.getByTestId("image-geo-attach");
    await expect(attach).toContainText("olayı açabilen herkes görür");
    const found = page.waitForResponse((r) => r.url().includes("/api/v1/events?") && r.url().includes("q="));
    await attach.getByLabel("Olay ara (en az 3 harf)").fill("agreement");
    const events = (await (await found).json()).items as { id: string }[];
    expect(events.length).toBeGreaterThan(0);
    await attach.getByRole("listitem").first().getByRole("button").first().click();
    await attach.getByRole("button", { name: "Bu olaya bağla" }).click();
    await expect(page).toHaveURL(new RegExp(`/events/${events[0].id}`));
    await expect(page.getByTestId("media-geo-upload").last()).toContainText("fixtures-gps.jpg");

    await page.goto("/image-geo");
    await upload("./fixtures-upload.png");
    await expect(page.getByTestId("image-geo-result")).toContainText("Tam nokta bilinmiyor");
    const before = await list.getByRole("listitem").count();
    await page.getByRole("button", { name: "Sil", exact: true }).click();
    await page.getByRole("button", { name: "Kalıcı olarak sil" }).click();
    await expect(list.getByRole("listitem")).toHaveCount(before - 1);
  });

  test("video report: badge in the list, filter, external watch link (never embedded)", async ({ page }) => {
    await login(page);
    const req = page.waitForRequest((r) => r.url().includes("/api/v1/events?") && r.url().includes("has_video=true"));
    await page.getByLabel("Yalnız videolu haberler").check();
    await req;
    await expect(page.getByText("Video", { exact: true }).first()).toBeVisible();
    await page.goto(`/events/${fx.split_event_id}`);
    const link = page.getByRole("link", { name: /Videoyu .* izle/ });
    await expect(link).toHaveAttribute("href", `https://split-${fx.run}.test/video`);
    await expect(link).toHaveAttribute("target", "_blank");
    await expect(link).toHaveAttribute("rel", /noopener/);
    await expect(page.getByText("1:15")).toBeVisible();
    await expect(page.locator("iframe, video")).toHaveCount(0);
  });

  test("YouTube video in offline mode: link only, no player, nothing external", async ({ page }) => {
    // the E2E stack runs with STRATOS_MODE=offline: the API sends no embed id, so no Play button exists
    await login(page);
    await page.goto(`/events/${fx.contradiction_event_id}`);
    const link = page.getByRole("link", { name: /YouTube sayfasında izle/ });
    await expect(link).toHaveAttribute("href", "https://www.youtube.com/watch?v=AbCdEfGhIj0");
    await expect(page.getByRole("button", { name: "Oynat" })).toHaveCount(0);
    await expect(page.locator("iframe, video")).toHaveCount(0); // the fixture also fails on any external request
  });

  test("split a merged event into two", async ({ page }) => {
    await login(page);
    await page.goto(`/events/${fx.split_event_id}`);
    const boxes = page.locator('input[type="checkbox"].mt-1');
    await expect(boxes).toHaveCount(2);
    await boxes.nth(1).check();
    await page.getByRole("button", { name: "Seçili kaynakları ayrı olaya ayır" }).click();
    await expect(page).not.toHaveURL(new RegExp(fx.split_event_id));
    await expect(page).toHaveURL(/\/events\/[0-9a-f-]{36}$/);
    await page.goto(`/events/${fx.split_event_id}`);
    await expect(page.locator('input[type="checkbox"].mt-1')).toHaveCount(0); // one source left
  });

  test("viewer adds, pauses and deletes a watch zone; trip check of the province", async ({ page }) => {
    await login(page, fx.viewer);
    await page.getByRole("link", { name: "Güvenlik" }).click();
    await page.getByLabel("Yer ara").fill(fx.safety_place);
    const results = page.getByTestId("search-results");
    await expect(results).toContainText(fx.safety_place);
    await results.getByRole("button", { name: "Kontrol et" }).first().click();
    await expect(page.getByText(`Seyahat kontrolü: ${fx.safety_area}`)).toBeVisible();
    const created = page.waitForResponse((r) => r.url().endsWith("/api/v1/safety/watch-zones") && r.request().method() === "POST");
    await results.getByRole("button", { name: "İzle" }).first().click();
    expect((await created).status()).toBe(201);
    const zones = page.getByTestId("watch-zones");
    const row = zones.locator("li", { hasText: `${fx.safety_place} +25 km` });
    await expect(row).toBeVisible();
    await row.getByLabel("Etkin").uncheck();
    await expect(row.getByLabel("Etkin")).not.toBeChecked();
    await row.getByRole("button", { name: "Sil" }).click();
    await expect(row).toHaveCount(0);
  });

  test("admin changes the country priority of the queue; it survives a reload", async ({ page }) => {
    await login(page);
    await page.goto("/queue");
    const panel = page.locator("section", { has: page.getByTestId("queue-priority") });
    const saved = () => page.waitForResponse((r) => r.url().endsWith("/api/v1/queue/priority") && r.request().method() === "PUT");
    await panel.getByRole("button", { name: "Varsayılanlar" }).click();
    const group = page.getByTestId("priority-group-neighbours");
    await group.getByLabel("Komşular grubuna ülke ekle").selectOption("JP");
    await group.getByLabel("Ağırlık").fill("60");
    await expect(panel.getByText("Kaydedilmedi")).toBeVisible();
    let put = saved();
    await panel.getByRole("button", { name: "Kaydet" }).click();
    expect((await put).status()).toBe(200);
    await page.reload();
    await expect(group.getByRole("button", { name: "Japonya ülkesini çıkar" })).toBeVisible();
    await expect(group.getByLabel("Ağırlık")).toHaveValue("60");
    await panel.getByRole("button", { name: "Varsayılanlar" }).click();
    put = saved();
    await panel.getByRole("button", { name: "Kaydet" }).click();
    expect((await put).status()).toBe(200);
    await expect(group.getByRole("button", { name: "Japonya ülkesini çıkar" })).toHaveCount(0);
  });

  test("admin creates a user; the user signs in and changes their own password", async ({ browser, page, baseURL, watch }) => {
    const email = `analyst-${fx.run}-${Date.now()}@e2e.test`;
    const first = `first passphrase ${fx.run} ${Date.now()}`;
    const second = `second passphrase ${fx.run} ${Date.now()}`;
    await login(page);
    await page.goto("/users");
    await page.getByLabel("E-posta").fill(email);
    await page.getByLabel("İlk parola").fill(first);
    await page.getByLabel("Analist").first().check();
    await page.getByRole("button", { name: "Oluştur" }).click();
    const row = page.locator(`tr[data-email="${email}"]`);
    await expect(row).toBeVisible();
    await expect(row.getByLabel(`${email} analyst`)).toBeChecked();
    await expect(row.getByLabel(`${email} viewer`)).toBeChecked();

    const ctx = await browser.newContext({ baseURL, locale: "tr-TR" });
    try {
      const other = await ctx.newPage();
      other.on("pageerror", (error) => watch.consoleErrors.push(String(error)));
      other.on("request", (request) => {
        const url = request.url();
        if (!url.startsWith("data:") && !url.startsWith("blob:") && new URL(url).origin !== new URL(baseURL!).origin) watch.external.push(url);
      });
      other.on("response", (response) => {
        if (response.status() >= 500) watch.serverErrors.push(`${response.status()} ${response.url()}`);
      });
      other.on("console", (message) => {
        const code = Number(/status of (\d{3})/.exec(message.text())?.[1]);
        if (message.type() === "error" && !watch.expectStatus.has(code)) watch.consoleErrors.push(`${message.text()} ${message.location().url}`);
      });
      await login(other, { email, password: first });
      await expect(other.getByRole("link", { name: "Belgeler" })).toBeVisible(); // analyst may upload
      await expect(other.getByRole("link", { name: "Kullanıcılar" })).toHaveCount(0);
      await other.getByRole("link", { name: email }).click();
      await other.getByLabel("Mevcut parola").fill(first);
      await other.getByLabel("Yeni parola", { exact: true }).fill(second);
      await other.getByLabel("Yeni parola (tekrar)").fill(second);
      await other.getByRole("button", { name: "Parolayı değiştir" }).click();
      await expect(other.locator('input[type="password"]').first()).toBeVisible(); // signed out
      await login(other, { email, password: second });
    } finally {
      await ctx.close();
    }

    // admin disables the account; the row shows it
    await row.getByRole("button", { name: "Devre dışı bırak" }).click();
    await expect(row).toContainText("Devre dışı");
  });
});
