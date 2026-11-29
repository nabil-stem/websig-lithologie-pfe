import { test as base, expect, type Page, type TestInfo } from "@playwright/test";
import { fileURLToPath } from "node:url";

export const cubeStatePath = fileURLToPath(
  new URL("../../../test-results/cube-state.json", import.meta.url),
);

// Keep the real local API and raster requests; external map backgrounds are optional.
export const test = base.extend({
  page: async ({ page, baseURL }, use) => {
    const appOrigin = new URL(baseURL!).origin;
    await page.route("**/*", (route) => {
      const url = new URL(route.request().url());
      return /^https?:$/.test(url.protocol) && url.origin !== appOrigin
        ? route.abort("blockedbyclient")
        : route.continue();
    });
    await use(page);
  },
});

export { expect };

export function fixturePath(name: string): string {
  return fileURLToPath(new URL(name, import.meta.url));
}

export async function saveFigure(page: Page, testInfo: TestInfo, name: string) {
  const path = fileURLToPath(new URL(`../../../../docs/figures/e2e/${name}`, import.meta.url));
  await page.screenshot({ path, fullPage: true, animations: "disabled" });
  await testInfo.attach(name, { path, contentType: "image/png" });
}
