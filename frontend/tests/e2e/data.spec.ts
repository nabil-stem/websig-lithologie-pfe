import { test, expect, saveFigure } from "./fixtures/test";

// PFE 1 « Données » tab against the LIVE public catalogues (NASA CMR + Earth Search STAC).
test("Benguerir : recherche des paires EMIT × Sentinel-2 et aperçu d'une scène préparée", async ({ page }, testInfo) => {
  test.setTimeout(120_000);
  await page.goto("/");
  await page.getByRole("tab", { name: /Données/ }).click();

  await page.getByRole("combobox", { name: /^Site/ }).selectOption("benguerir");
  const searched = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/data/search",
    { timeout: 60_000 });
  await page.getByRole("button", { name: "Rechercher", exact: true }).click();
  const response = await searched;
  expect(response.status()).toBe(200);
  const body = await response.json();
  // The same-day pair of 27/11/2023 (EMIT 14:00 UTC, S2A 11:22 UTC) must rank first.
  expect(body.pairs[0].emit_id).toBe("EMIT_L3_RFL_002_20231127T140054");
  expect(body.pairs[0].gap_hours).toBeLessThan(3);
  await expect(page.getByText("Paires recommandées")).toBeVisible();

  // Library: the Sentinel-2 scene acquired for the mine area can be previewed on the map.
  const preview = page.getByRole("button", { name: "Aperçu de s2a_20231127T112218_benguerir-center" });
  await preview.scrollIntoViewIfNeeded();
  const tile = page.waitForResponse((r) =>
    /\/api\/data\/scenes\/s2a_20231127T112218_benguerir-center\/tiles\//.test(r.url()) && r.ok());
  await preview.click();
  await tile;
  await page.waitForTimeout(2000);
  await saveFigure(page, testInfo, "donnees-benguerir.png");
});
