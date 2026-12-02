import { expect, test, type Page } from "@playwright/test";
import { fileURLToPath } from "node:url";

// Narrated walkthrough recorded as a video for the supervisor (≈ 6 min). Captions are injected in the
// page; a fake cursor makes clicks visible (Playwright videos do not draw the system cursor).

const seedsCsv = fileURLToPath(new URL("../e2e/fixtures/graines_demo.csv", import.meta.url));

async function caption(page: Page, title: string, text: string, holdMs = 6000) {
  await page.evaluate(([t, x]) => {
    let box = document.getElementById("demo-caption");
    if (!box) {
      box = document.createElement("div");
      box.id = "demo-caption";
      Object.assign(box.style, {
        position: "fixed", left: "50%", bottom: "22px", transform: "translateX(-50%)", zIndex: "99999",
        maxWidth: "1100px", padding: "14px 22px", borderRadius: "10px", background: "rgba(20,20,24,.88)",
        color: "#fff", font: "17px/1.45 system-ui, 'Segoe UI', sans-serif", boxShadow: "0 6px 24px rgba(0,0,0,.35)",
        pointerEvents: "none",
      });
      document.body.appendChild(box);
    }
    box.innerHTML = `<div style="font-weight:700;font-size:15px;letter-spacing:.04em;text-transform:uppercase;color:#8fc1ff;margin-bottom:4px">${t}</div>${x}`;
  }, [title, text]);
  await page.waitForTimeout(holdMs);
}

/** Presses a shortcut and shows it on screen (videos do not show the keyboard). */
async function key(page: Page, combo: string, shown: string) {
  // Shortcuts are ignored while a form field has the focus (e.g. a select just used).
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur?.());
  await page.evaluate((text) => {
    let badge = document.getElementById("demo-key");
    if (!badge) {
      badge = document.createElement("div");
      badge.id = "demo-key";
      Object.assign(badge.style, {
        position: "fixed", right: "24px", top: "72px", zIndex: "99999", padding: "10px 18px",
        borderRadius: "10px", background: "rgba(20,20,24,.9)", color: "#fff", pointerEvents: "none",
        font: "600 22px/1.2 ui-monospace, 'Cascadia Mono', Consolas, monospace", transition: "opacity .25s",
        boxShadow: "0 6px 24px rgba(0,0,0,.35)", border: "2px solid #8fc1ff",
      });
      document.body.appendChild(badge);
    }
    badge.textContent = `⌨ ${text}`;
    badge.style.opacity = "1";
    clearTimeout((window as unknown as { __k?: number }).__k);
    (window as unknown as { __k?: number }).__k = window.setTimeout(() => { badge!.style.opacity = "0"; }, 1800);
  }, shown);
  await page.waitForTimeout(450);
  await page.keyboard.press(combo);
  await page.waitForTimeout(500);
}

async function installCursor(page: Page) {
  await page.addInitScript(() => {
    window.addEventListener("DOMContentLoaded", () => {
      const dot = document.createElement("div");
      Object.assign(dot.style, {
        position: "fixed", width: "22px", height: "22px", marginLeft: "-11px", marginTop: "-11px",
        borderRadius: "50%", border: "3px solid #ff7a1a", background: "rgba(255,122,26,.25)",
        zIndex: "100000", pointerEvents: "none", transition: "transform .12s", left: "-50px", top: "-50px",
      });
      document.body.appendChild(dot);
      document.addEventListener("mousemove", (e) => { dot.style.left = `${e.clientX}px`; dot.style.top = `${e.clientY}px`; }, true);
      document.addEventListener("mousedown", () => { dot.style.transform = "scale(.6)"; }, true);
      document.addEventListener("mouseup", () => { dot.style.transform = "scale(1)"; }, true);
    });
  });
}

test("Démonstration WebSIG lithologique — Khouribga", async ({ page }) => {
  await installCursor(page);
  await page.goto("/");
  await expect(page.locator("canvas.maplibregl-canvas").first()).toBeVisible();
  await caption(page, "WebSIG lithologique · Ouled Abdoun (Khouribga)",
    "Objectif : aider le géologue à cartographier les faciès phosphatés en combinant <b>EMIT</b> " +
    "(hyperspectral, 285 bandes, 60 m) et <b>Sentinel-2</b> (10 bandes, 10 m). Tout calcul long tourne en " +
    "tâche de fond : l'interface ne se bloque jamais.", 9000);
  await key(page, "?", "?");
  await expect(page.getByRole("dialog", { name: "Raccourcis clavier" })).toBeVisible();
  await caption(page, "Raccourcis clavier",
    "Tout se fait aussi au clavier : <b>?</b> ouvre cette aide (ou le bouton « Raccourcis » en haut), " +
    "<b>Alt+1 à 4</b> change d'onglet, <b>Ctrl+Entrée</b> lance un calcul. Les touches sont inactives " +
    "pendant la saisie dans un champ.", 8000);
  await key(page, "Escape", "Échap");

  // 1. Données
  await key(page, "Alt+Digit1", "Alt+1");
  await caption(page, "1 · Données",
    "On choisit un site ou on dessine l'emprise (rectangle ou polygone). L'application interroge les " +
    "catalogues NASA et ESA, choisit d'abord <b>la meilleure image EMIT</b> puis les images Sentinel-2 à ±5 jours.", 7000);
  await page.getByRole("combobox", { name: /^Site/ }).selectOption("youssoufia");
  await expect(page.getByText(/Emprise provisoire/)).toBeVisible();
  await page.waitForTimeout(1500);
  await caption(page, "Nouveaux sites",
    "Youssoufia, Fès et Azrou rejoignent Khouribga et Benguerir. Chaque emprise a été placée sur une image " +
    "Sentinel-2 et vérifiée sur l'archive EMIT ; elle reste <b>provisoire</b> jusqu'à confirmation. La liste " +
    "des sites se modifie sans toucher au code.", 8000);
  await page.getByRole("combobox", { name: /^Site/ }).selectOption("khouribga-center");
  await page.waitForTimeout(2500);
  const mapBox = (await page.locator(".maplibregl-canvas").first().boundingBox())!;
  const vertex = async (fx: number, fy: number) => {
    await page.mouse.move(mapBox.x + mapBox.width * fx, mapBox.y + mapBox.height * fy, { steps: 12 });
    await page.mouse.click(mapBox.x + mapBox.width * fx, mapBox.y + mapBox.height * fy);
    await page.waitForTimeout(450);
  };
  await key(page, "p", "P");
  await expect(page.getByRole("button", { name: "Annuler le polygone", exact: true })).toBeVisible();
  await vertex(0.42, 0.34); await vertex(0.60, 0.38); await vertex(0.63, 0.60); await vertex(0.45, 0.66);
  await caption(page, "Polygone au clavier",
    "<b>P</b> commence un polygone, un clic par sommet ; <b>Ctrl+Z</b> retire le dernier sommet. " +
    "Plus besoin d'aller chercher le bouton : <b>Échap</b> (ou <b>Entrée</b>) termine le polygone.", 6500);
  await key(page, "Escape", "Échap");
  await expect(page.getByText(/polygone, 4 sommets/)).toBeVisible();
  await caption(page, "Emprise fermée",
    "Le polygone est fermé : l'emprise sert au découpage strict des données. Avec moins de 3 sommets, " +
    "Échap annule le dessin.", 5500);

  // 2. Recalage
  await key(page, "Alt+Digit2", "Alt+2");
  await page.getByRole("combobox", { name: "Image hyperspectrale", exact: true })
    .selectOption("emit_20220819T140214_khouribga-center");
  await page.getByRole("combobox", { name: "Référence Sentinel-2", exact: true })
    .selectOption("s2b_20220819T110619_khouribga-center");
  await caption(page, "2 · Recalage",
    "Les deux images ne se superposent pas exactement : EMIT est décalé de 15 à 25 m. On mesure ce décalage " +
    "par <b>corrélation de phase</b> sur des fenêtres de 7,7 km, on rejette les fenêtres peu fiables, puis on " +
    "choisit translation ou affine selon des fenêtres <b>tenues à l'écart</b> (hold-out).", 9000);
  await page.getByRole("radio", { name: /EMIT seul/ }).check();
  await caption(page, "Nouveau : EMIT seul",
    "Le géologue peut aussi travailler <b>directement sur l'image hyperspectrale</b> : ni Sentinel-2, ni " +
    "recalage, ni fusion. Le cube EMIT sert alors tel quel à l'annotation et au démélange.", 7000);
  await page.getByRole("radio", { name: /Fusion EMIT/ }).check();
  await page.getByText("Paramètres avancés", { exact: true }).first().click();
  await caption(page, "Passage de l'EMIT à 10 m : hybride",
    "Le bilinéaire ne fait que lisser les pixels de 60 m. L'<b>hybride</b> reprend les contours vus par " +
    "Sentinel-2 à 10 m, mais garde intacts les creux d'absorption SWIR mesurés par EMIT : aucun creux " +
    "n'est inventé. Les bandes EMIT voisines sont moyennées deux à deux (≈ 15 nm).", 9000);
  await key(page, "Control+Enter", "Ctrl+Entrée");
  await expect(page.getByLabel("Progression", { exact: true })).toBeVisible();
  await caption(page, "Calcul en cours (≈ 1 min)",
    "La mesure du décalage prend moins d'une seconde ; le temps est dans l'écriture du cube fusionné " +
    "(135 bandes, Cloud-Optimized GeoTIFF lisible dans QGIS). Pic mémoire ≈ 2 Go, contre 6,6 Go avant " +
    "l'optimisation.", 8000);
  const heading = page.getByRole("heading", { name: "Rapport de calage", exact: true });
  await expect(heading).toBeVisible({ timeout: 6 * 60_000 });
  await heading.scrollIntoViewIfNeeded();
  await caption(page, "Rapport de calage",
    "Modèle retenu, décalage en mètres, <b>RMSE avant → après</b> (dispersion des fenêtres, pas une précision " +
    "sur points GPS) et <b>résidu hold-out ≈ 13 m</b> : c'est le chiffre honnête à citer.", 9000);
  await page.getByRole("button", { name: "Comparer avant / après" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.locator("canvas.maplibregl-canvas")).toHaveCount(2);
  await page.waitForTimeout(2500);
  const box = await dialog.boundingBox();
  if (box) {
    await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.5);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.25, box.y + box.height * 0.5, { steps: 25 });
    await page.mouse.move(box.x + box.width * 0.75, box.y + box.height * 0.5, { steps: 40 });
    await page.mouse.up();
  }
  await caption(page, "Contrôle visuel",
    "On glisse le séparateur : routes et gradins doivent se superposer après correction.", 6000);
  await page.keyboard.press("Escape");

  // 3. Annotation
  await key(page, "Alt+Digit3", "Alt+3");
  await caption(page, "3 · Annotation : le géologue guide la machine",
    "Le principe : le géologue désigne quelques pixels sûrs (<b>graines</b>) par lithologie ; l'outil " +
    "cherche les pixels voisins dont le <b>spectre ressemble</b> à celui des graines, puis vérifie les creux " +
    "d'absorption. On ne « détecte » pas le phosphate : on propage un savoir de terrain.", 10000);
  await page.locator("canvas.maplibregl-canvas").first().click();
  await expect(page.locator(".js-plotly-plot .main-svg").first()).toBeVisible();
  await page.locator(".js-plotly-plot").first().scrollIntoViewIfNeeded();
  await caption(page, "Inspecteur spectral",
    "Un clic = le spectre du pixel. Repères : Fe³⁺ 900 nm, Al-OH 2205 nm (argiles), CO₃ 2330 nm (carbonates). " +
    "La francolite n'a pas de creux SWIR fort : un pixel compatible phosphate montre des creux CO₃ et Al-OH " +
    "<b>faibles</b>. Les bandes grisées sont absorbées par l'atmosphère.", 11000);
  await page.getByText("Importer des forages (CSV)", { exact: true }).click();
  await page.getByLabel("Fichier CSV", { exact: true }).setInputFiles(seedsCsv);
  await page.getByRole("combobox", { name: "Référentiel des coordonnées", exact: true }).selectOption("EPSG:4326");
  await page.getByRole("button", { name: "Valider le CSV", exact: true }).click();
  await caption(page, "Graines depuis des forages",
    "Import CSV (Lambert Nord Maroc, UTM ou WGS 84). Chaque ligne fautive est signalée en français. " +
    "Ici : 18 graines de démonstration, 6 par classe.", 6500);
  await page.getByRole("button", { name: "Ajouter 18 graines", exact: true }).click();
  await key(page, "g", "G");
  await expect(page.getByRole("button", { name: "Placer des graines", exact: true })).toHaveAttribute("aria-pressed", "true");
  const palette = page.getByRole("group", { name: "Classe active" });
  await key(page, "Digit2", "2");
  await expect(palette.getByRole("button").nth(1)).toHaveAttribute("aria-pressed", "true");
  await caption(page, "Graines au clavier",
    "<b>G</b> passe en mode graines, <b>I</b> revient à l'inspection ; <b>1</b> à <b>9</b> choisissent la classe " +
    "active (le numéro est affiché sur chaque classe) ; <b>Ctrl+Z</b> retire la dernière graine posée.", 7500);
  await key(page, "Digit1", "1");
  await caption(page, "Paramètres de propagation",
    "Croissance de région, <b>seuil d'angle spectral (SAM) 3°</b>, exclusion de la végétation (NDVI > 0,3), " +
    "validation des creux SWIR (médiane des graines ± 3 MAD), surface minimale 1 ha.", 8000);
  const geojson = page.waitForResponse((r) => /\/segmentation\/[^/]+\/geojson$/.test(new URL(r.url()).pathname),
    { timeout: 5 * 60_000 });
  await key(page, "Control+Enter", "Ctrl+Entrée");
  await geojson;
  const results = page.getByRole("region", { name: "Résultats par classe", exact: true });
  await expect(results).toBeVisible();
  await results.scrollIntoViewIfNeeded();
  await caption(page, "Résultat",
    "Polygones par lithologie et tableau <b>propagé → après SWIR → final</b> : chaque filtre est traçable. " +
    "Ces zones sont « compatibles » avec les graines, pas une carte validée.", 9000);
  // 4. Classification SVM with the same seeds
  await page.getByRole("radio", { name: /Classification SVM/ }).check();
  await caption(page, "4 · Classification SVM",
    "Même graines, autre méthode : le <b>SVM</b>, meilleur classifieur de nos essais, apprend chaque lithologie " +
    "à partir des graines et classe toute la zone. Son exactitude est estimée en mettant de côté des " +
    "<b>graines entières</b> : une validation au hasard serait trop optimiste.", 9000);
  const svmGeojson = page.waitForResponse((r) => /\/segmentation\/[^/]+\/geojson$/.test(new URL(r.url()).pathname),
    { timeout: 5 * 60_000 });
  await key(page, "Control+Enter", "Ctrl+Entrée");
  await svmGeojson;
  const accuracy = page.getByText("Exactitude estimée", { exact: true });
  await expect(accuracy).toBeVisible();
  await accuracy.scrollIntoViewIfNeeded();
  await caption(page, "Exactitude estimée",
    "Part des exemples bien classés, mesurée près des graines : la carte entière se vérifie sur le terrain.", 8000);
  await key(page, "i", "I");

  // 5. Démélange (unmixing) on the same cube
  await key(page, "Alt+Digit4", "Alt+4");
  await expect(page.getByRole("heading", { name: "Démélange spectral (M5)" })).toBeVisible();
  await page.getByRole("combobox", { name: /Domaine spectral/ }).selectOption("swir");
  await page.getByRole("combobox", { name: /Minéraux candidats/ }).selectOption("sedimentary");
  await caption(page, "5 · Démélange",
    "Chaque pixel est décomposé en <b>proportions</b> de quelques matériaux purs. Chaque matériau est lu par la " +
    "position de son creux d'absorption (argiles, carbonates…) puis comparé à la bibliothèque minérale de " +
    "l'USGS (577 spectres), ici limitée aux minéraux des bassins sédimentaires.", 9000);
  await key(page, "Control+Enter", "Ctrl+Entrée");
  const table = page.locator(".m5-table");
  await expect(table).toBeVisible({ timeout: 5 * 60_000 });
  await page.getByRole("radio", { name: /EM1 \/ EM2 \/ EM3/ }).check();
  await page.waitForTimeout(2500);
  await caption(page, "Matériaux et cartes d'abondance",
    "Spectres des matériaux, famille d'absorption, minéraux candidats et part de la zone. La carte montre trois " +
    "matériaux en rouge, vert et bleu. La <b>famille</b> est fiable ; le nom exact reste à confirmer sur le terrain.", 10000);
  await table.scrollIntoViewIfNeeded();
  await page.waitForTimeout(3000);
  await caption(page, "Et ensuite",
    "Plan de <b>validation de terrain</b> (fiche CSV/GPX), précision par lithologie, rapport géologique et exports " +
    "SIG. Il manque une seule chose : des <b>points de terrain</b> pour valider les cartes ; une fiche de collecte " +
    "est prête pour la cliente.", 11000);
});
