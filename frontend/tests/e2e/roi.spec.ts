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
    pairs: [{ emit_id: "EMIT_L3_RFL_002_20231127T140054", s2_ids: ["S2A_29SPR_20231127_0_L2A"],
      s2_dates: ["2023-11-27"], window_days: 5, gap_hours: 2.6, emit_cloud: 2, emit_coverage_pct: 100,
      s2_cloud_max: 0, coverage_pct: 100, eligible: true }],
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

// C1 (réunion du 01/12/2026): EMIT d'abord, puis composite Sentinel-2 de la fenêtre ±5 → ±10 jours.
test("Recherche EMIT d'abord : composite Sentinel-2 proposé, médiane ou moyenne envoyée", async ({ page }, testInfo) => {
  let searchBody: Record<string, unknown> | null = null;
  let acquireBody: Record<string, unknown> | null = null;
  const emitId = "EMIT_L3_RFL_002_20220819T140214";
  const s2 = (id: string, day: string) => ({ id, datetime: `${day}T11:06:19Z`, cloud_cover: 3, coverage_pct: 70,
    footprint: square(-7.0, 32.6, -6.6, 32.9), mgrs: id.split("_")[1], requires_auth: false });
  await page.route("**/api/data/search", (route) => {
    searchBody = route.request().postDataJSON();
    return route.fulfill({ json: {
      emit: [
        { id: emitId, datetime: "2022-08-19T14:02:14Z", cloud_cover: 4, coverage_pct: 89,
          footprint: square(-7.0, 32.6, -6.6, 32.9), size_bytes: 1.2e9, requires_auth: true },
        { id: "EMIT_L3_RFL_002_20230731T130706", datetime: "2023-07-31T13:07:06Z", cloud_cover: 12, coverage_pct: 60,
          footprint: square(-7.0, 32.6, -6.6, 32.9), size_bytes: 1.2e9, requires_auth: true },
      ],
      sentinel2: [s2("S2B_29SPS_20220819_0_L2A", "2022-08-19"), s2("S2A_29SPS_20220824_0_L2A", "2022-08-24"),
        s2("S2A_29SPS_20230730_0_L2A", "2023-07-30")],
      pairs: [
        { emit_id: emitId, s2_ids: ["S2B_29SPS_20220819_0_L2A", "S2A_29SPS_20220824_0_L2A"],
          s2_dates: ["2022-08-19", "2022-08-24"], window_days: 5, gap_hours: 2.7, emit_cloud: 4,
          emit_coverage_pct: 89.3, s2_cloud_max: 3, coverage_pct: 89, eligible: true },
        { emit_id: "EMIT_L3_RFL_002_20230731T130706", s2_ids: ["S2A_29SPS_20230730_0_L2A"],
          s2_dates: ["2023-07-30"], window_days: 10, gap_hours: 25.7, emit_cloud: 12,
          emit_coverage_pct: 60, s2_cloud_max: 3, coverage_pct: 60, eligible: false },
      ],
    } });
  });
  await page.route("**/api/data/acquire", (route) => {
    acquireBody = route.request().postDataJSON();
    return route.fulfill({ status: 202, json: { job_id: "c1-e2e", kind: "acquisition",
      status_url: "/api/processing/jobs/c1-e2e" } });
  });
  await page.route("**/api/processing/jobs/c1-e2e", (route) => route.fulfill({ json: {
    job_id: "c1-e2e", kind: "acquisition", state: "succeeded", progress: 1, step: "terminé", message: "",
    created_at: "2026-12-02T00:00:00Z", result: { scenes: [] }, error: null } }));

  await page.goto("/");
  await page.getByRole("tab", { name: /Données/ }).click();
  // New regions (C1): provisional boxes are flagged and show their expected geology.
  const siteMenu = page.getByRole("combobox", { name: /^Site/ });
  await expect(siteMenu.locator("option[value=youssoufia]")).toHaveText("Youssoufia — exploitations (provisoire)");
  await siteMenu.selectOption("azrou");
  await expect(page.getByText(/Vérifiez que cette emprise provisoire/)).toBeVisible();
  await expect(page.getByText(/coulées basaltiques quaternaires/)).toBeVisible();
  await siteMenu.selectOption("khouribga-center");
  await expect(page.getByText(/Vérifiez que cette emprise provisoire/)).toHaveCount(0);
  await expect(page.getByText(/Couverture EMIT min : 80 %/)).toBeVisible();
  await page.getByRole("spinbutton", { name: /Fenêtre Sentinel-2/ }).fill("4");
  await page.getByRole("button", { name: "Rechercher", exact: true }).click();
  await expect.poll(() => searchBody).not.toBeNull();
  expect(searchBody).toMatchObject({ min_emit_coverage: 80, s2_window_days: 4, s2_max_window_days: 10 });
  expect(searchBody).not.toHaveProperty("max_pair_gap_days");

  const cards = page.locator(".data-cards > li");
  await expect(cards.first()).toContainText("Meilleure image EMIT");
  await expect(cards.first()).toContainText("composite de 2 dates à ±5 j : 19/08/2022, 24/08/2022");
  await expect(cards.nth(1)).toContainText("Couverture < 80 %");
  await expect(cards.nth(1)).toContainText("1 date à ±10 j");
  await saveFigure(page, testInfo, "recherche-emit-dabord.png");

  await cards.first().getByRole("button", { name: "Acquérir et préparer" }).click();
  const method = page.getByRole("combobox", { name: /Combinaison des dates Sentinel-2/ });
  await expect(method).toHaveValue("median");
  await method.selectOption("mean");
  await page.getByRole("button", { name: "Lancer l'acquisition" }).click();
  await expect.poll(() => acquireBody).not.toBeNull();
  expect(acquireBody).toMatchObject({ emit_id: emitId, s2_composite: "mean",
    s2_ids: ["S2B_29SPS_20220819_0_L2A", "S2A_29SPS_20220824_0_L2A"] });
  await saveFigure(page, testInfo, "acquisition-composite.png");
});
