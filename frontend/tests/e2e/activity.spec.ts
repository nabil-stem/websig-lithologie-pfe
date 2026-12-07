import { expect, test } from "./fixtures/test";

test("Le recalage reste suivi entre onglets et le journal retrouve les tâches après rechargement", async ({ page }) => {
  let submitted = 0;
  const job = { job_id: "abc", kind: "coregistration", created_at: "2026-12-07T12:00:00Z",
    state: "running", progress: 0.63, step: "fusion", message: "Fusion hybride · bloc 7/20" };
  const acquisition = { ...job, job_id: "def", kind: "acquisition", state: "queued", progress: 0, message: "" };
  await page.route("**/api/data/scenes", (r) => r.fulfill({ json: [
    { scene_id: "emit", kind: "hsi", sensor: "EMIT", acquired_at: job.created_at, bands: [] },
    { scene_id: "s2", kind: "msi", sensor: "SENTINEL2", acquired_at: job.created_at, bands: [] },
  ] }));
  await page.route("**/api/processing/coregistration", (r) => {
    submitted++;
    return r.fulfill({ status: 202, json: { job_id: job.job_id, kind: job.kind } });
  });
  await page.route("**/api/processing/jobs/abc", (r) => r.fulfill({ json: job }));
  await page.route(/\/api\/processing\/jobs(\?.*)?$/, (r) =>
    r.fulfill({ json: submitted ? [job, acquisition] : [] }));
  await page.goto("/");
  await page.getByRole("button", { name: "Lancer le recalage" }).click();
  const progress = page.locator(".sidebar").getByText(job.message);
  await expect(progress).toBeVisible();
  await page.getByRole("tab", { name: /Données/ }).click();
  await page.keyboard.press("Control+Enter");
  const activity = page.getByRole("button", { name: /Traitements · Recalage 63 %/ });
  await activity.click();
  const journal = page.getByRole("region", { name: "Journal des traitements" });
  await expect(journal.getByText(job.message)).toBeVisible();
  await expect(journal.getByText("En file d'attente")).toBeVisible();
  await journal.getByRole("button", { name: "Fermer" }).click();
  await page.getByRole("tab", { name: /Recalage/ }).click();
  await expect(progress).toBeVisible();
  await expect(page.getByRole("button", { name: "Recalage en cours…" })).toBeDisabled();
  await page.reload();
  await expect(activity).toBeVisible();
  job.state = "succeeded";
  await page.getByRole("button", { name: /Traitements · Acquisition/ }).click();
  await expect(journal.getByText("Historique récent")).toBeVisible();
  await expect(journal.getByText(/Recalage · Terminé/)).toBeVisible();
  expect(submitted).toBe(1);
});

test("Le panneau défile dans la fenêtre de la carte sur ordinateur et mobile", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: /Annotation/ }).click();
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 620 });
    const sidebar = page.locator(".sidebar");
    await sidebar.hover();
    await page.mouse.wheel(0, 700);
    await expect.poll(() => sidebar.evaluate((el) => el.scrollTop)).toBeGreaterThan(0);
    await page.evaluate(() => window.scrollTo(300, 300));
    const geometry = await page.evaluate(() => ({
      scroll: [window.scrollX, window.scrollY],
      mapBottom: document.querySelector(".mapwrap")!.getBoundingClientRect().bottom,
      height: window.innerHeight,
    }));
    expect(geometry.scroll).toEqual([0, 0]);
    expect(geometry.mapBottom).toBeLessThanOrEqual(geometry.height);
    await sidebar.evaluate((el) => el.scrollTo(0, 0));
  }
});

test("Le journal demande une confirmation avant d’annuler tous les traitements", async ({ page }) => {
  let requested = false;
  await page.route(/\/api\/processing\/jobs(\?.*)?$/, (route) => {
    if (route.request().method() === "DELETE") {
      requested = true;
      return route.fulfill({ status: 202, json: { requested: 2 } });
    }
    return route.fulfill({ json: ["acquisition", "coregistration"].map((kind) => ({
      job_id: kind, kind, state: requested ? "cancelled" : "running", progress: 0.5,
      step: "", message: "", created_at: "2026-12-07T12:00:00Z",
    })) });
  });
  await page.goto("/");
  await page.getByRole("button", { name: /Traitements · Acquisition/ }).click();
  const journal = page.getByRole("region", { name: "Journal des traitements" });
  const cancel = journal.getByRole("button", { name: "Annuler tous les traitements" });
  page.once("dialog", (dialog) => dialog.dismiss());
  await cancel.click();
  expect(requested).toBe(false);
  page.once("dialog", (dialog) => dialog.accept());
  await cancel.click();
  await expect(journal.getByText("Annulation demandée pour 2 traitements.")).toBeVisible();
  await expect(journal.getByText("Aucun traitement en cours.")).toBeVisible();
  await expect(journal.getByText(/· Annulé/)).toHaveCount(2);
});
