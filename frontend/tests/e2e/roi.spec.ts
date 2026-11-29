import { test, expect, saveFigure } from "./fixtures/test";

// Spec M1/M2: ROI drawn as a polygon on the map; the acquisition request carries it for a strict clip.
// Catalogue search and acquisition are mocked (no network, no download): this checks the drawing UI
// and the request contract; the clipping itself is tested server-side (test_polygon_roi_clips_strictly…).
const square = (w: number, s: number, e: number, n: number) =>
  ({ type: "Polygon", coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]] });

test("Polygone d'emprise : dessin, contour qui se recoupe refusé, envoi à l'acquisition", async ({ page }, testInfo) => {
  let acquireBody: Record<string, unknown> | null = null;
  await page.route("**/api/data/search", (route) => route.fulfill({ json: {
    emit: [{ id: "EMIT_L3_RFL_002_20231127T140054", datetime: "2023-11-27T14:00:54Z", cloud_cover: 2,
      coverage_pct: 100, footprint: square(-8.2, 31.8, -7.6, 32.4), size_bytes: 1.2e9, requires_auth: true }],
    sentinel2: [{ id: "S2A_29SPR_20231127_0_L2A", datetime: "2023-11-27T11:22:10Z", cloud_cover: 0,
      coverage_pct: 100, footprint: square(-8.3, 31.7, -7.5, 32.5), mgrs: "29SPR", requires_auth: false }],
    pairs: [{ emit_id: "EMIT_L3_RFL_002_20231127T140054", s2_ids: ["S2A_29SPR_20231127_0_L2A"], gap_hours: 2.6,
      emit_cloud: 2, s2_cloud_max: 0, coverage_pct: 100, score: 0.1 }],
  } }));
  await page.route("**/api/data/acquire", (route) => {
    acquireBody = route.request().postDataJSON();
    return route.fulfill({ status: 202, json: { job_id: "roi-e2e", kind: "acquisition",
      status_url: "/api/processing/jobs/roi-e2e" } });
  });
  await page.route("**/api/processing/jobs/roi-e2e", (route) => route.fulfill({ json: {
    job_id: "roi-e2e", kind: "acquisition", state: "succeeded", progress: 1, step: "terminé", message: "",
    created_at: "2026-11-29T00:00:00Z", result: { scenes: [], roi: "polygone" }, error: null } }));

  await page.goto("/");
  await page.getByRole("tab", { name: /Données/ }).click();
  await page.getByRole("combobox", { name: /^Site/ }).selectOption("benguerir"); // frames the map
  await page.waitForTimeout(1500);

  const canvas = page.locator(".maplibregl-canvas");
  const box = (await canvas.boundingBox())!;
  const at = (fx: number, fy: number) => ({ x: box.x + box.width * fx, y: box.y + box.height * fy });
  const click = async (fx: number, fy: number) => {
    const p = at(fx, fy);
    await page.mouse.click(p.x, p.y);
    await page.waitForTimeout(350); // longer than the double-click delay
  };

  await page.getByRole("button", { name: "Polygone", exact: true }).click();
  const vertices = page.getByText(/\d+ sommet\(s\)/);
  // A bow-tie (edges cross) is refused with a French message, then fixed with Retour arrière.
  await click(0.40, 0.35); await click(0.60, 0.65); await click(0.60, 0.35); await click(0.40, 0.65);
  await expect(vertices).toHaveText("4 sommet(s)");
  await page.getByRole("button", { name: "Terminer le polygone" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "se recoupe" })).toBeVisible();
  await page.keyboard.press("Backspace");
  await page.keyboard.press("Backspace");
  await expect(vertices).toHaveText("2 sommet(s)");
  // Keep A, B; add two vertices for a simple quadrilateral, then close on the first vertex A.
  await click(0.30, 0.65); await click(0.30, 0.45);
  await expect(vertices).toHaveText("4 sommet(s)");
  await saveFigure(page, testInfo, "emprise-polygone-dessin.png");
  await click(0.40, 0.35); // first vertex → closes

  await expect(page.getByText(/polygone, 4 sommets — découpage strict/)).toBeVisible();
  await expect(page.getByText("Emprise englobante (O, S, E, N)")).toBeVisible();
  await expect(page.getByRole("button", { name: "Polygone", exact: true })).toHaveAttribute("aria-pressed", "false");

  const searched = page.waitForRequest("**/api/data/search");
  await page.getByRole("button", { name: "Rechercher", exact: true }).click();
  const searchBody = (await searched).postDataJSON();
  await page.getByRole("button", { name: "Acquérir et préparer" }).click();
  await expect(page.getByText(/polygone \(4 sommets\) : pixels hors polygone/)).toBeVisible();
  await page.getByRole("button", { name: "Lancer l'acquisition" }).click();
  await expect.poll(() => acquireBody).not.toBeNull();

  const body = acquireBody as unknown as { roi: { type: string; coordinates: number[][][] }; bbox?: unknown };
  expect(body.bbox).toBeUndefined();           // the server derives the bbox from the polygon
  expect(body.roi.type).toBe("Polygon");
  const ring = body.roi.coordinates[0];
  expect(ring).toHaveLength(5);
  expect(ring[0]).toEqual(ring[4]);            // closed ring
  // The search used the polygon's bounding box.
  const xs = ring.map((c) => c[0]), ys = ring.map((c) => c[1]);
  const [w, s, e, n] = searchBody.bbox as number[];
  expect(w).toBeCloseTo(Math.min(...xs), 6); expect(e).toBeCloseTo(Math.max(...xs), 6);
  expect(s).toBeCloseTo(Math.min(...ys), 6); expect(n).toBeCloseTo(Math.max(...ys), 6);
  await saveFigure(page, testInfo, "emprise-polygone-acquisition.png");
});
