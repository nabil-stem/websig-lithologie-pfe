import { test, expect, fixturePath } from "./fixtures/test";

test("Un CSV Lambert signale précisément la ligne invalide en français", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: /Annotation/ }).click();
  await page.getByText("Importer des forages (CSV)", { exact: true }).click();
  await page.getByLabel("Fichier CSV", { exact: true }).setInputFiles(fixturePath("graines_lambert_erreur.csv"));
  await page.getByRole("combobox", { name: "Référentiel des coordonnées", exact: true })
    .selectOption("EPSG:26191");
  const importedResponse = page.waitForResponse((response) =>
    new URL(response.url()).pathname === "/api/processing/seeds/csv" && response.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Valider le CSV", exact: true }).click();
  const response = await importedResponse;
  expect(response.ok()).toBe(true);
  const result = await response.json();
  expect(result.crs).toBe("EPSG:26191");
  expect(result.seeds).toHaveLength(1);
  expect(result.errors).toEqual([{ line: 3, error: "Coordonnées numériques obligatoires" }]);
  await expect(page.getByText("2 lignes lues · 1 graines acceptées · 1 erreurs · EPSG:26191", { exact: true }))
    .toBeVisible();
  await expect(page.getByRole("listitem").filter({ hasText: "Ligne 3 : Coordonnées numériques obligatoires" }))
    .toBeVisible();
});
