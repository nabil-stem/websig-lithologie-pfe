import { test, expect, fixturePath, saveFigure } from "./fixtures/test";

// The config's cube project runs first and saves the app's localStorage in storageState.
// This also works when only this spec is selected: Playwright runs its dependency.
test("Les forages guident la propagation et le clic affiche le spectre", async ({ page, request }, testInfo) => {
  test.slow();
  test.setTimeout(6 * 60_000);
  await page.goto("/");
  const cubeJobId = await page.evaluate(() => localStorage.getItem("websig.lastCubeJob"));
  expect(cubeJobId, "Le projet cube doit fournir un recalage terminé").toBeTruthy();
  const files = await request.get(`/api/processing/files/${cubeJobId}`);
  expect(files.ok()).toBe(true);
  expect(await files.json()).toEqual(expect.arrayContaining([
    expect.objectContaining({ name: "fused_cube.tif" }),
  ]));

  await page.getByRole("tab", { name: /Annotation/ }).click();
  await page.getByText("Importer des forages (CSV)", { exact: true }).click();
  await page.getByLabel("Fichier CSV", { exact: true }).setInputFiles(fixturePath("graines_demo.csv"));
  await page.getByRole("combobox", { name: "Référentiel des coordonnées", exact: true })
    .selectOption("EPSG:4326");
  await page.getByRole("button", { name: "Valider le CSV", exact: true }).click();
  await expect(page.getByText("18 lignes lues · 18 graines acceptées · 0 erreurs · EPSG:4326", { exact: true }))
    .toBeVisible();
  await page.getByRole("button", { name: "Ajouter 18 graines", exact: true }).click();
  const seeds = page.getByRole("region", { name: "Table des graines", exact: true });
  await expect(seeds.locator("tbody tr")).toHaveCount(18);
  const classes = ["Phosphate", "Calcaire / dolomie", "Marne / argile"];
  for (const name of classes) {
    await expect(seeds.getByRole("cell", { name, exact: true })).toHaveCount(6);
  }

  const geojsonResponse = page.waitForResponse((response) =>
    /^\/api\/processing\/segmentation\/[^/]+\/geojson$/.test(new URL(response.url()).pathname),
    { timeout: 5 * 60_000 },
  );
  await page.getByRole("button", { name: "Lancer la propagation", exact: true }).click();
  const response = await geojsonResponse;
  expect(response.ok()).toBe(true);
  const geojson = await response.json();
  expect(geojson.type).toBe("FeatureCollection");
  expect(geojson.features.length).toBeGreaterThan(0);
  expect(geojson.features).toEqual(expect.arrayContaining([
    expect.objectContaining({ geometry: expect.objectContaining({ type: expect.stringMatching(/^(Multi)?Polygon$/) }) }),
  ]));

  const results = page.getByRole("region", { name: "Résultats par classe", exact: true });
  await expect(results).toBeVisible();
  await expect(results.locator("tbody tr")).toHaveCount(3);
  await expect(results.getByRole("columnheader", { name: "Surface (ha)", exact: true })).toBeVisible();
  for (const name of classes) {
    const row = results.getByRole("row").filter({ has: page.getByRole("rowheader", { name, exact: true }) });
    await expect(row).toHaveCount(1);
    await expect(row.getByRole("cell").nth(2)).toHaveText(/^\d[\d\s\u202f\u00a0]*,\d{2}$/);
  }
  await expect(page.locator("canvas.maplibregl-canvas")).toBeVisible();
  await results.scrollIntoViewIfNeeded();
  await saveFigure(page, testInfo, "annotation-resultat.png");

  // Validation de terrain : plan stratifié → fiche remplie → précision mesurée.
  const validation = page.getByRole("region", { name: "Validation de terrain", exact: true });
  await validation.getByLabel("Points par classe").fill("5");
  await validation.getByRole("button", { name: /Préparer le plan/ }).click();
  await expect(validation.getByText(/^\d+ points$/)).toBeVisible({ timeout: 30_000 });
  const csvHref = await validation.getByRole("link", { name: /Fiche de terrain/ }).getAttribute("href");
  const form = await (await page.request.get(csvHref!)).text();
  const lines = form.replace(/^﻿/, "").trim().split(/\r?\n/);
  const filled = [lines[0], ...lines.slice(1).map((line) => {
    const cells = line.split(";");
    cells[6] = cells[1]; // observed = mapped (field check simulated)
    return cells.join(";");
  })].join("\n");
  await validation.getByLabel(/Importer la fiche remplie/).setInputFiles({
    name: "terrain.csv", mimeType: "text/csv", buffer: Buffer.from(filled, "utf-8") });
  await expect(validation.getByText(/Précision globale pondérée : 100,0 %/)).toBeVisible({ timeout: 30_000 });
  await validation.scrollIntoViewIfNeeded();
  await saveFigure(page, testInfo, "validation-terrain.png");

  // Rapport géologique : texte du géologue → HTML imprimable + dossier ZIP.
  const reportPanel = page.getByRole("region", { name: "Rapport géologique", exact: true });
  await reportPanel.getByLabel("Interprétation du géologue").fill(
    "# Observations\nTest E2E <b>échappé</b>.\n\n- point à vérifier sur le terrain");
  await reportPanel.getByRole("button", { name: /Générer le rapport/ }).click();
  await expect(reportPanel.getByText("Rapport prêt")).toBeVisible({ timeout: 120_000 });
  const reportLink = reportPanel.getByRole("link", { name: /Ouvrir le rapport/ });
  const reportHref = await reportLink.getAttribute("href");
  expect(reportHref).toMatch(/^\/api\/processing\/rapports\/[0-9a-f]{32}$/);
  const reportPage = await page.request.get(reportHref!);
  expect(reportPage.ok()).toBe(true);
  expect(reportPage.headers()["content-security-policy"]).toContain("default-src 'none'");
  const reportHtml = await reportPage.text();
  expect(reportHtml).toContain("Test E2E &lt;b&gt;échappé&lt;/b&gt;.");
  expect(reportHtml).toContain("Figure 1");
  expect(reportHtml).toContain("7. Validation de terrain");
  await expect(reportPanel.getByRole("link", { name: /Dossier complet ZIP/ })).toBeVisible();
  await reportPanel.scrollIntoViewIfNeeded();
  await saveFigure(page, testInfo, "rapport-geologue-panneau.png");
  const viewer = await page.context().newPage();
  await viewer.goto(reportHref!);
  await expect(viewer.getByRole("heading", { level: 1 })).toBeVisible();
  await saveFigure(viewer, testInfo, "rapport-geologue-html.png");
  await viewer.close();

  await page.getByRole("button", { name: "Inspecter", exact: true }).click();
  await expect(page.locator(".js-plotly-plot .main-svg").first()).toBeVisible();
  await expect.poll(() => page.locator(".map.maplibregl-map").evaluate((element) => element.clientHeight), {
    message: "La carte doit conserver une hauteur visible après le chargement de Plotly",
  }).toBeGreaterThan(0);
  const spectrumResponse = page.waitForResponse((response) =>
    new URL(response.url()).pathname === "/api/processing/spectrum",
  );
  await page.locator("canvas.maplibregl-canvas").click();
  const spectrum = await spectrumResponse;
  expect(spectrum.ok()).toBe(true);
  const pixel = await spectrum.json();
  expect(pixel.cube).toBe(cubeJobId);
  expect(pixel.valid).toBe(true);
  expect(pixel.hsi.length).toBeGreaterThan(0);
  const chart = page.locator(".js-plotly-plot .main-svg").first();
  await expect(chart).toBeVisible();
  await expect(page.getByText("Sentinel-2 (dernier)", { exact: true })).toBeVisible();
  await chart.scrollIntoViewIfNeeded();
  await saveFigure(page, testInfo, "inspecteur-spectral.png");
});
