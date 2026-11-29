import { test, expect, cubeStatePath, saveFigure } from "./fixtures/test";

test("Le recalage réel produit un rapport RMSE et un cube téléchargeable", async ({ page, context }, testInfo) => {
  test.slow();
  test.setTimeout(6 * 60_000);
  await page.goto("/");
  await page.getByRole("tab", { name: /Recalage/ }).click();
  // Choose the development area explicitly (the full AOI may also be listed and sorts first).
  const hsi = page.getByRole("combobox", { name: "Image hyperspectrale", exact: true });
  const msi = page.getByRole("combobox", { name: "Référence Sentinel-2", exact: true });
  await hsi.selectOption("emit_20220819T140214_khouribga-center");
  await msi.selectOption("s2b_20220819T110619_khouribga-center");
  await expect(hsi).toHaveValue("emit_20220819T140214_khouribga-center");
  await expect(msi).toHaveValue("s2b_20220819T110619_khouribga-center");

  const cubeTileResponse = page.waitForResponse((response) =>
    /\/api\/processing\/tiles\/[^/]+\/(?:preview_rgb|fused_cube)\.tif\//.test(new URL(response.url()).pathname) &&
    response.ok(),
    { timeout: 5 * 60_000 },
  );
  const acceptedResponse = page.waitForResponse((response) =>
    new URL(response.url()).pathname === "/api/processing/coregistration" &&
    response.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Lancer le recalage", exact: true }).click();
  const response = await acceptedResponse;
  expect(response.status()).toBe(202);
  const { job_id: jobId } = await response.json();
  await expect(page.getByLabel("Progression", { exact: true })).toBeVisible();

  const heading = page.getByRole("heading", { name: "Rapport de calage", exact: true });
  await expect(heading).toBeVisible({ timeout: 5 * 60_000 });
  const report = page.locator(".report").filter({ has: heading });
  await expect(report.getByText(/^(Translation|Affine)\b/)).toBeVisible();
  await expect(report.getByText("RMSE avant → après", { exact: true })).toBeVisible();
  await expect(report.locator("dd").filter({ hasText: /\d+\.\d+ m →/ })).toBeVisible();
  await expect(report.getByRole("link", { name: "fused_cube.tif", exact: true }))
    .toHaveAttribute("href", `/api/processing/files/${jobId}/fused_cube.tif`);

  await expect.poll(() => page.evaluate(() => localStorage.getItem("websig.lastCubeJob")))
    .toBe(jobId);
  const storedJobId = await page.evaluate(() => localStorage.getItem("websig.lastCubeJob"));
  expect(storedJobId).toBe(jobId);
  await context.storageState({ path: cubeStatePath });
  await testInfo.attach("cube-job-id", { body: storedJobId!, contentType: "text/plain" });
  await cubeTileResponse;
  await heading.scrollIntoViewIfNeeded();
  await saveFigure(page, testInfo, "recalage-rapport.png");

  // Before/after comparator (T-007): two synchronised maps with a draggable divider.
  await page.getByRole("button", { name: "Comparer avant / après" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog.locator("canvas.maplibregl-canvas")).toHaveCount(2);
  const tile60 = page.waitForResponse((response) =>
    /\/api\/processing\/tiles\/[^/]+\/(?:reference|moving|corrected)_60m\.tif\//.test(
      new URL(response.url()).pathname) && response.ok());
  await tile60;
  await page.waitForTimeout(1500);
  await saveFigure(page, testInfo, "comparateur-avant-apres.png");
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
});
