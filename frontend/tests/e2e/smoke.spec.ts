import { test, expect } from "./fixtures/test";

test("Le WebSIG affiche sa carte, ses quatre onglets et le journal des traitements", async ({ page }) => {
  // Regression guard: a missing/mis-typed MapLibre worker makes every GeoJSON layer (AOI, seeds,
  // polygons) silently disappear while rasters still render.
  const problems: string[] = [];
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error" && /Worker failed|worker/i.test(message.text())) problems.push(message.text());
  });
  const workerLoaded = page.waitForResponse((response) =>
    /maplibre-gl-worker.*\.mjs$/.test(new URL(response.url()).pathname) && response.ok() &&
    /javascript/.test(response.headers()["content-type"] ?? ""));
  await page.goto("/");
  await workerLoaded;
  await expect(page).toHaveTitle(/WebSIG Lithologie/);
  await expect(page.getByRole("heading", { name: /WebSIG Lithologie/, level: 1 })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Traitements/ })).toBeVisible();
  await expect(page.getByRole("tab")).toHaveCount(4);
  for (const name of [/Données/, /Recalage/, /Annotation/, /Démélange/]) {
    await expect(page.getByRole("tab", { name })).toBeVisible();
  }
  const canvas = page.locator("canvas.maplibregl-canvas");
  await expect(canvas).toBeVisible();
  await expect.poll(() => canvas.evaluate((element: HTMLCanvasElement) =>
    element.width > 0 && element.height > 0 &&
    !!(element.getContext("webgl2") || element.getContext("webgl")),
  )).toBe(true);
  await expect(page.getByRole("button", { name: "Zoom in", exact: true })).toBeVisible();
  await page.waitForTimeout(1500);
  expect(problems, "MapLibre worker / page errors").toEqual([]);
});
