# T-008 — Playwright end-to-end tests of the geologist journey (against the Docker stack)

- **Milestone:** J10
- **Assignee:** Codex B — reviewed by Claude. In parallel: Codex A edits `frontend/src/**` (T-007);
  Claude edits `backend/`. Do not edit `frontend/src`.
- **Status:** in progress

## Context
The full stack runs with `docker compose up -d` at **http://localhost:8080** (nginx → api → redis → worker).
Real prepared scenes exist: `emit_20220819T140214_khouribga-center` (hsi) and
`s2b_20220819T110619_khouribga-center` (msi). A real coregistration takes ~80 s; a segmentation ~12 s.
Playwright browsers are already cached in `%LOCALAPPDATA%\ms-playwright` (chromium-1255 among others):
pin `@playwright/test` to a version whose chromium build is already cached if possible (check
`npx playwright --version` / the cache); otherwise `npx playwright install chromium` is acceptable.
UI text is French; read `frontend/src/**` (read-only) to find labels/roles. Prefer role/label selectors.

## Files allowed to change
- `frontend/playwright.config.ts` (create), `frontend/tests/e2e/*.spec.ts` (create),
  `frontend/tests/e2e/fixtures/*` (create, e.g. a small seeds CSV)
- `frontend/package.json` + `frontend/package-lock.json` (add `@playwright/test` devDependency and a
  `"test:e2e": "playwright test"` script only)
- `docs/figures/e2e/*.png` (screenshots produced by the tests, for the PFE report)

## Tests (each independent, French UI, generous timeouts for real processing)
1. `smoke.spec.ts`: page loads, title « WebSIG Lithologie », health badge reads « API + file Celery OK »,
   three tabs present, the map canvas renders.
2. `coregistration.spec.ts` (`test.slow()`, timeout 6 min): Recalage tab → both selects pre-filled with the
   real scenes → « Lancer le recalage » → progress bar appears → wait for « Rapport de calage » → assert the
   report shows « Translation » or « Affine », an RMSE line and a « fused_cube.tif » download link; screenshot
   `docs/figures/e2e/recalage-rapport.png`. Store the job id for the next spec via `localStorage` key
   `websig.lastCubeJob` (already written by the app) — read it with `page.evaluate`.
3. `annotation.spec.ts` (depends on a cube: if `websig.lastCubeJob` is empty, call the API to find one —
   `GET /api/processing/files/{id}` — or run test 2 first via `test.describe.serial` in one file; your choice,
   document it): Annotation tab → import `fixtures/graines_demo.csv` (WGS 84, 3 classes × 6 points; copy the
   coordinates from `docs/tickets/T-008-fixture-seeds.json` which Claude provides) → table shows 18 seeds →
   launch segmentation → wait for the results table → each class row has a surface in ha → polygons drawn
   (assert the GeoJSON request returned features via `page.waitForResponse`) → screenshot
   `docs/figures/e2e/annotation-resultat.png`. Also: mode « Inspecter » + click on the map → spectral chart
   visible (Plotly `.main-svg`) → screenshot `docs/figures/e2e/inspecteur-spectral.png`.
4. `csv-errors.spec.ts`: import a CSV with one bad line in Lambert mode → per-line error is listed in French.

## Acceptance criteria
- [ ] `cd frontend; npx playwright test` passes against the running stack (report the exact output).
- [ ] Config: `baseURL` from `E2E_BASE_URL` env (default http://localhost:8080), 1 worker, retries 0 locally,
      traces/screenshots on failure, HTML report to `frontend/playwright-report/` (already git-ignored).
- [ ] No change outside allowed files.

## Notes (delegate fills in)

- 2026-11-29 — Codex B : défaut de l'interface observé sur le Docker existant,
  sans modification de `frontend/src` : après chargement du graphique Plotly,
  une feuille de style injectée ajoute `.maplibregl-map { position: relative; }`
  après la règle applicative `.map { position: absolute; inset: 0; }`.
  Le conteneur de la carte passe de 1055 px à 0 px de hauteur (viewport 1680 × 1100),
  le canvas déborde avec une hauteur de repli de 300 px et le clic spectral ne peut
  pas aboutir. Reproduction : ouvrir Annotation avec un cube en localStorage puis
  attendre `.main-svg`; `getComputedStyle(document.querySelector('.map')).position`
  vaut `relative` et `document.querySelector('.map').clientHeight` vaut `0`.
  À corriger par l'agent frontend/orchestrateur, puis reconstruire le frontend Docker.
  Les tests ne doivent pas injecter un correctif CSS qui masquerait cette régression.

- Implémentation : `frontend/playwright.config.ts`, les quatre fichiers
  `frontend/tests/e2e/{smoke,coregistration,annotation,csv-errors}.spec.ts`,
  `frontend/tests/e2e/fixtures/test.ts`, `graines_demo.csv` et
  `graines_lambert_erreur.csv`; `frontend/package.json` et `frontend/package-lock.json`
  ajoutent uniquement `@playwright/test` 1.65.1 et le script `test:e2e`.
  Cette version utilise Chromium et chromium-headless-shell révision 1255 déjà en cache.
- Dépendance du cube : le projet Playwright `annotation` dépend du projet `cube`,
  donc sélectionner `annotation.spec.ts` exécute aussi le recalage préalable.
  Chaque test a un contexte isolé; le recalage lit `websig.lastCubeJob` avec
  `page.evaluate`, vérifie cet identifiant, puis sauvegarde le storageState dans
  `frontend/test-results/cube-state.json` (ignoré par Git). L'annotation recharge
  cet état et vérifie le fichier `fused_cube.tif` via `GET /api/processing/files/{id}`.
  Aucun identifiant existant n'est codé en dur et aucune liste de jobs inexistante
  dans le contrat n'est supposée disponible.
- Les 18 coordonnées et classes du CSV sont reprises de `T-008-fixture-seeds.json`.
  Les requêtes de fonds de carte externes sont bloquées; l'API, Celery, les rasters,
  la segmentation et le spectre restent réels. Cette suite d'intégration nécessite
  les scènes préparées et Docker indiqués dans le ticket; elle ne télécharge aucune
  donnée fournisseur et ne lit aucun secret.
- Aucun fichier `frontend/src` ni backend n'a été modifié par Codex B. Leurs diffs
  présents dans le répertoire partagé appartiennent aux travaux concurrents.
  Aucun commit ni push exécuté.

## Review (orchestrator fills in)
- **High value: the suite exposed two production bugs that unit tests could not see:**
  1. The map collapsed to 0 px after the lazy Plotly chunk injected MapLibre CSS later in the cascade. Fixed by raising specificity.
  2. Found while reviewing the screenshots: the **MapLibre 6 worker was never shipped** in the production bundle, and nginx served `.mjs` as octet-stream. Every GeoJSON layer (AOI, seeds, polygons) silently did not render. Fixed with `setWorkerUrl(?url)` and an nginx `.mjs` MIME rule. A regression guard was added to `smoke.spec.ts` (worker request must be OK and JavaScript, no page errors).
- Orchestrator changes: the recalage spec selects the development scene explicitly (the full AOI now sorts first), the tile regex accepts `preview_rgb.tif`, and a comparator step was added.
- Result: `npx playwright test` → **4 passed** against the Docker stack (real registration 1.3 min, annotation 20 s).
- Decision: **accepted**.
