import { test, expect } from "./fixtures/test";

// Keyboard shortcuts: help dialog, tabs, ROI polygon (Échap closes, Ctrl+Z undoes, Suppr cancels),
// annotation click mode and active class. Nothing is submitted to the server.
test("Raccourcis clavier : aide, onglets, polygone et annotation", async ({ page }) => {
  await page.goto("/");
  const tab = (name: RegExp) => page.getByRole("tab", { name });

  // « ? » opens the reference; Échap closes it.
  await page.keyboard.press("?");
  const help = page.getByRole("dialog", { name: "Raccourcis clavier" });
  await expect(help).toBeVisible();
  await expect(help.getByText("Polygone : terminer (annuler s'il a moins de 3 sommets)")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(help).toBeHidden();

  // Alt+1 / Alt+3 / Alt+2 switch tabs.
  await page.keyboard.press("Alt+Digit1");
  await expect(tab(/Données/)).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("Alt+Digit3");
  await expect(tab(/Annotation/)).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("Alt+Digit2");
  await expect(tab(/Recalage/)).toHaveAttribute("aria-selected", "true");

  // Données: P starts a polygon, Échap closes it once it has 3 vertices.
  await page.keyboard.press("Alt+Digit1");
  await page.getByRole("combobox", { name: /^Site/ }).selectOption("benguerir");
  await page.waitForTimeout(1500);
  const polygon = page.getByRole("button", { name: "Polygone", exact: true });
  const box = (await page.locator(".maplibregl-canvas").boundingBox())!;
  const click = async (fx: number, fy: number) => {
    await page.mouse.click(box.x + box.width * fx, box.y + box.height * fy);
    await page.waitForTimeout(350);
  };
  const vertices = page.getByText(/\d+ sommet\(s\)/);
  await page.locator("body").press("p");
  await expect(page.getByRole("button", { name: "Annuler le polygone", exact: true })).toBeVisible();
  await click(0.40, 0.35); await click(0.60, 0.40); await click(0.50, 0.65);
  await expect(vertices).toHaveText("3 sommet(s)");
  await page.keyboard.press("Escape");
  await expect(page.getByText(/polygone, 3 sommets — découpage strict/)).toBeVisible();
  await expect(polygon).toHaveAttribute("aria-pressed", "false");

  // Ctrl+Z removes the last vertex; Suppr cancels the drawing.
  await page.locator("body").press("p");
  await click(0.30, 0.30); await click(0.70, 0.30);
  await expect(vertices).toHaveText("2 sommet(s)");
  await page.keyboard.press("Control+z");
  await expect(vertices).toHaveText("1 sommet(s)");
  await page.keyboard.press("Delete");
  await expect(polygon).toHaveAttribute("aria-pressed", "false");

  // Typing in a field never triggers a shortcut.
  await page.keyboard.press("Alt+Digit3");
  await page.getByRole("button", { name: "Autre classe…" }).click();
  await page.getByLabel("Nom de la classe").fill("gip");
  await expect(page.getByLabel("Nom de la classe")).toHaveValue("gip");
  await page.getByLabel("Nom de la classe").press("Escape");
  await page.locator("body").click({ position: { x: 5, y: 5 } });

  // Annotation: G / I switch the click mode, digits pick the active class.
  const seedMode = page.getByRole("button", { name: "Placer des graines", exact: true });
  const inspect = page.getByRole("button", { name: "Inspecter", exact: true });
  await page.locator("body").press("g");
  await expect(seedMode).toHaveAttribute("aria-pressed", "true");
  const palette = page.getByRole("group", { name: "Classe active" });
  await page.locator("body").press("2");
  await expect(palette.getByRole("button").nth(1)).toHaveAttribute("aria-pressed", "true");
  await page.locator("body").press("1");
  await expect(palette.getByRole("button").nth(0)).toHaveAttribute("aria-pressed", "true");
  await page.locator("body").press("i");
  await expect(inspect).toHaveAttribute("aria-pressed", "true");
});
