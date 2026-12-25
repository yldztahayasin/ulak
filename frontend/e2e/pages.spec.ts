import { readFileSync } from "node:fs";
import { expect, login, test } from "./fixtures";

// ============================================================
// PAGE RENDER TESTS
// ============================================================

const pages: [string, RegExp][] = [
  ["/analysis", /Analiz/],
  ["/graph", /Bilgi Grafiği/],
  ["/verification", /İnceleme|Doğrulama/],
  ["/reports", /Raporlar/],
  ["/sources", /Kaynak/],
  ["/assistant", /Asistan|Soru/],
  ["/countries/TR", /Türkiye/],
  ["/documents", /Belge yükle/],
  ["/image-geo", /Görsel yükle/],
  ["/users", /Kullanıcı listesi/],
  ["/queue", /YZ işleme kuyruğu/],
  ["/safety", /Güvenlikle ilgili olay yoğunluğu/],
];

for (const [path, heading] of pages) {
  test(`page ${path} renders without errors`, async ({ page }) => {
    await login(page);

    await page.goto(path, {
      waitUntil: "domcontentloaded",
    });

    await expect(
      page.getByRole("button", { name: "Çıkış" })
    ).toBeVisible();

    await expect(
      page.locator("main")
    ).toContainText(heading);
  });
}

// ============================================================
// AI QUEUE TEST
// ============================================================

test("admin sees the AI queue: summary, filters, pending list (read only)", async ({ page }) => {
  await login(page);

  await page.getByRole("link", {
    name: "Kuyruk",
    exact: true,
  }).click();

  const summary = page.getByTestId("queue-summary");

  await expect(summary).toBeVisible();
  await expect(summary).toContainText("Sırada");

  const prio = page.getByTestId("queue-priority");

  await expect(prio).toBeVisible();

  await expect(
    prio.getByTestId("priority-group-turkiye")
  ).toContainText("Türkiye ×");

  await expect(prio).toContainText(
    "hiçbir haber silinmez"
  );

  const cap = page.getByTestId("queue-capacity");

  await expect(cap).toBeVisible();

  await expect(cap).toContainText(
    "Gereken kapasite"
  );

  await expect(cap).toContainText(
    "GPU kullanımı donanımdan okunamıyor"
  );

  const usage = page.getByTestId("queue-usage");

  await expect(usage).toContainText("Girdi token");
  await expect(usage).toContainText("fatura değildir");

  await expect(
    page.getByTestId("queue-what-if")
  ).toContainText("liste fiyatı");

  await expect(
    page.getByLabel("Yalnız videolu")
  ).toBeVisible();

  await expect(
    page.locator("main table, main").first()
  ).toContainText(/Sıra|Bu süzgeçle haber yok/);
});

// ============================================================
// KNOWLEDGE GRAPH TEST
// ============================================================

test("graph: topic → event → party opens step by step, a party narrows to the pair (read only)", async ({ page }) => {
  await login(page);

  await page.goto("/graph", {
    waitUntil: "domcontentloaded",
  });

  // ----------------------------------------------------------
  // Step 1: Locate the primary country input.
  // ----------------------------------------------------------

  const countryInput = page.getByLabel(
    "Ülke veya kuruluş yaz…"
  );

  await expect(countryInput).toBeVisible();
  await expect(countryInput).toBeEnabled();

  // Search using the complete country name.

  await countryInput.fill("Türkiye");

  // ----------------------------------------------------------
  // Step 2: Wait for the country search results.
  // ----------------------------------------------------------

  const countryOptions = page.getByTestId(
    "party-options"
  );

  await expect(countryOptions).toBeVisible({
    timeout: 10000,
  });

  // Select Türkiye using an exact accessible-name match.
  // This prevents selecting organisations beginning with Türkiye.

  const turkeyOption = countryOptions.getByRole(
    "button",
    {
      name: "Türkiye",
      exact: true,
    }
  );

  await expect(
    turkeyOption,
    "Türkiye ülke seçeneği arama sonuçlarında bulunamadı."
  ).toHaveCount(1, {
    timeout: 10000,
  });

  await expect(turkeyOption).toBeVisible();
  await expect(turkeyOption).toBeEnabled();

  await turkeyOption.click();

  // ----------------------------------------------------------
  // Step 3: Verify that Türkiye was selected as a country.
  // ----------------------------------------------------------

  await expect(
    page,
    "Türkiye yerine farklı bir ülke veya kuruluş seçildi."
  ).toHaveURL(
    /[?&]center=country(?::|%3A)TR(?:&|$)/i,
    {
      timeout: 10000,
    }
  );

  // ----------------------------------------------------------
  // Step 4: Wait for graph data to be rendered.
  // ----------------------------------------------------------

  const graphTopics = page.getByTestId(
    "graph-topic"
  );

  await expect(
    graphTopics.first(),
    "Türkiye ile ilişkili grafik konusu bulunamadı."
  ).toBeVisible({
    timeout: 10000,
  });

  // ----------------------------------------------------------
  // Step 5: Open the second-party selector.
  // ----------------------------------------------------------

  const secondPartyInput = page.getByLabel(
    /ikinci taraf/i
  );

  await expect(secondPartyInput).toBeVisible();
  await expect(secondPartyInput).toBeEnabled();

  await secondPartyInput.click();

  // ----------------------------------------------------------
  // Step 6: Wait for related party options.
  // ----------------------------------------------------------

  const partyOptions = page.getByTestId(
    "party-options"
  );

  const secondPartyButton = partyOptions
    .getByRole("button")
    .first();

  await expect(
    secondPartyButton,
    "Türkiye ile ilişkili ikinci taraf bulunamadı. Graph API ve test veritabanını kontrol edin."
  ).toBeVisible({
    timeout: 10000,
  });

  await expect(secondPartyButton).toBeEnabled();

  await secondPartyButton.click();

  // ----------------------------------------------------------
  // Step 7: Verify the selected pair.
  // ----------------------------------------------------------

  await expect(page).toHaveURL(
    /[?&]with=[^&]+/
  );

  await expect(page).toHaveURL(
    /[?&]center=country(?::|%3A)TR(?:&|$)/i
  );

  // ----------------------------------------------------------
  // Step 8: Open an event belonging to the selected pair.
  // ----------------------------------------------------------

  const graphEvent = page
    .getByTestId("graph-event")
    .first();

  await expect(
    graphEvent,
    "Seçilen taraflara ait olay bulunamadı."
  ).toBeVisible({
    timeout: 10000,
  });

  await expect(graphEvent).toBeEnabled();

  await graphEvent.click();

  // ----------------------------------------------------------
  // Step 9: Verify the event details link.
  // ----------------------------------------------------------

  const eventLink = page.getByRole("link", {
    name: "Olay sayfası",
  });

  await expect(eventLink).toBeVisible();

  await expect(eventLink).toHaveAttribute(
    "href",
    /^\/events\//
  );

  // ----------------------------------------------------------
  // Step 10: Release the selected second party.
  // ----------------------------------------------------------

  const selectedParty = page.locator(
    '[data-testid="graph-party"][aria-pressed="true"]'
  );

  await expect(selectedParty).toBeVisible();
  await expect(selectedParty).toBeEnabled();

  await selectedParty.click();

  await expect(page).not.toHaveURL(
    /[?&]with=/
  );

  // ----------------------------------------------------------
  // Step 11: Collapse the expanded topic.
  // ----------------------------------------------------------

  const topic = page
    .getByTestId("graph-topic")
    .first();

  await expect(topic).toBeVisible();

  await expect(topic).toHaveAttribute(
    "aria-expanded",
    "true"
  );

  await topic.click();

  await expect(topic).toHaveAttribute(
    "aria-expanded",
    "false"
  );

  await expect(
    page.getByTestId("graph-event")
  ).toHaveCount(0);
});

// ============================================================
// STATISTICS PROVENANCE TEST
// ============================================================

test("statistics always carry their data provenance", async ({ page }) => {
  await login(page);

  await page.goto("/analysis", {
    waitUntil: "domcontentloaded",
  });

  await expect(
    page.getByText(/Veri:|Data:/).first()
  ).toBeVisible();
});

// ============================================================
// SAFETY PAGE TEST
// ============================================================

test("safety page: area layer and trip check from our own API (read only)", async ({ page }) => {
  await login(page);

  const [layer] = await Promise.all([
    page.waitForResponse(
      (response) =>
        response.url().includes(
          "/api/v1/safety/danger"
        )
    ),

    page.getByRole("link", {
      name: "Güvenlik",
    }).click(),
  ]);

  expect(layer.ok()).toBeTruthy();

  await expect(
    page.getByText(
      /olasılık, risk puanı ya da resmî seyahat tavsiyesi değildir/
    )
  ).toBeVisible();

  await expect(
    page.getByTestId("safety-map")
  ).toBeVisible();

  const searchInput = page.getByLabel("Yer ara");

  await expect(searchInput).toBeVisible();
  await expect(searchInput).toBeEnabled();

  const isolated = process.env.E2E_WRITE === "1";
  let place = "Ankara";
  if (isolated) {
    const path = process.env.E2E_FIXTURES;
    if (!path) throw new Error("E2E_FIXTURES is required in isolated mode.");
    const fixture = JSON.parse(readFileSync(path, "utf-8"));
    if (typeof fixture.safety_place !== "string" || !fixture.safety_place.trim()) {
      throw new Error("Missing safety_place in E2E fixtures.");
    }
    place = fixture.safety_place;
  }

  const [searched] = await Promise.all([
    page.waitForResponse(
      (response) =>
        response.url().includes(
          "/api/v1/safety/search"
        )
    ),

    searchInput.fill(place),
  ]);

  expect(searched.ok()).toBeTruthy();

  const searchResults = page.getByTestId(
    "search-results"
  );

  await expect(searchResults).toBeVisible();

  const check = searchResults.getByRole(
    "button",
    {
      name: "Kontrol et",
    }
  );

  if (!isolated) {
    test.skip(
      (await check.count()) === 0,
      "no gazetteer loaded in this database"
    );
  } else {
    await expect(searchResults).toContainText(place);
  }

  await expect(check.first()).toBeVisible();
  await expect(check.first()).toBeEnabled();

  await check.first().click();

  await expect(
    page.getByTestId("trip-windows")
  ).toContainText("Son 7 gün");
});

// ============================================================
// COUNTRY RELATIONS TEST
// ============================================================

test("country page shows what states did with each other", async ({ page }) => {
  await login(page);

  await page.goto("/countries/TR", {
    waitUntil: "domcontentloaded",
  });

  const box = page.getByTestId("state-topics");

  await expect(box).toBeVisible();

  await expect(
    box.locator("details, .text-slate-500").first()
  ).toBeVisible();
});

// ============================================================
// HISTORICAL RELATIONS AND PATTERNS TEST
// ============================================================

test("past ties and patterns are shown with the years they cover", async ({ page }) => {
  await login(page);

  await page.goto("/relations/TR/US", {
    waitUntil: "domcontentloaded",
  });

  await expect(
    page.getByTestId("past-ties")
  ).toContainText("veri setlerinden");

  await expect(
    page.getByTestId("assessment")
  ).toContainText("doğrulanmış bilgi değildir");

  await page.goto("/analysis", {
    waitUntil: "domcontentloaded",
  });

  await expect(
    page.getByTestId("patterns")
  ).toContainText("Kuralla üretilir");
});

// ============================================================
// CATEGORY FILTER TEST
// ============================================================

test("all categories can be selected and cleared at once", async ({ page }) => {
  await login(page);

  await page.goto("/", {
    waitUntil: "domcontentloaded",
  });

  const selectAll = page.getByRole("button", {
    name: "Tümünü seç",
  });

  await expect(selectAll).toBeVisible();
  await expect(selectAll).toBeEnabled();

  await selectAll.click();

  const clear = page.getByRole("button", {
    name: "Seçimi kaldır",
  });

  await expect(clear).toBeVisible();
  await expect(clear).toBeEnabled();

  await clear.click();

  await expect(selectAll).toBeVisible();
});