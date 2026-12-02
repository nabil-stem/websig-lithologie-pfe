import { test, expect, saveFigure } from "./fixtures/test";

// M5 against the real API and a prepared EMIT scene: EMIT-only cube (no Sentinel-2, recalage or
// fusion), then spectral unmixing with its abundance maps. Skipped when no EMIT scene is prepared.
test("EMIT seul puis démélange : cube hyperspectral, spectres purs, cartes d'abondance", async ({ page }, testInfo) => {
  test.setTimeout(240_000);
  const scenes = await (await page.request.get("/api/data/scenes")).json() as { scene_id: string; kind: string }[];
  const emit = scenes.find((s) => s.kind === "hsi" && s.scene_id.includes("youssoufia"))
    ?? scenes.find((s) => s.kind === "hsi");
  test.skip(!emit, "Aucune scène EMIT préparée");

  await page.goto("/");
  await page.keyboard.press("Alt+Digit2");
  await page.getByRole("radio", { name: /EMIT seul/ }).check();
  await expect(page.getByRole("combobox", { name: /Référence Sentinel-2/ })).toHaveCount(0);
  await page.getByRole("combobox", { name: /Image hyperspectrale/ }).selectOption(emit!.scene_id);
  await page.getByRole("button", { name: "Préparer le cube hyperspectral" }).click();
  await expect(page.getByRole("heading", { name: "Cube hyperspectral (EMIT seul)" })).toBeVisible({ timeout: 120_000 });
  await expect(page.getByText(/Cube actif pour l'annotation/)).toBeVisible();

  await page.keyboard.press("Alt+Digit4");
  await expect(page.getByRole("heading", { name: "Démélange spectral (M5)" })).toBeVisible();
  await page.getByRole("combobox", { name: /Domaine spectral/ }).selectOption("swir");
  await page.keyboard.press("Control+Enter");
  const table = page.locator(".m5-table");
  await expect(table).toBeVisible({ timeout: 120_000 });
  expect(await table.locator("tbody tr").count()).toBeGreaterThanOrEqual(2);
  await expect(table).toContainText(/Al-OH|CO₃/);                 // a SWIR absorption family is read
  await expect(page.getByText(/Erreur de reconstruction : médiane/)).toBeVisible();

  const tiles = page.waitForResponse((r) => /\/abundances\.tif\/\d+\/\d+\/\d+\.png\?bands=1,2,3/.test(r.url()) && r.ok());
  await page.getByRole("radio", { name: /EM1 \/ EM2 \/ EM3/ }).check();
  await tiles;
  await page.waitForTimeout(1500);
  await saveFigure(page, testInfo, "m5-demelange-youssoufia.png");
});
