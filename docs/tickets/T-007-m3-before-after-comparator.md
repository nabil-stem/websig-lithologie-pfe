# T-007 — M3 UI: before/after swipe comparator + fast RGB preview layer

- **Milestone:** J4 (see `docs/CONTEXT.md` §8)
- **Assignee:** Codex A — reviewed by Claude. In parallel: Codex B writes Playwright tests (T-008, files under
  `frontend/tests/`, `frontend/playwright.config.ts`, `frontend/package.json`); Claude edits `backend/` only.
- **Status:** in progress

## User
OCP geologist who must *see* that the registration worked before trusting the fused cube: the same mine
benches/roads should line up between Sentinel-2 (reference) and EMIT (before vs after correction).

## Backend facts (already available or delivered by Claude in parallel — do not edit backend)
- Each successful coregistration job folder contains (served by `GET /api/processing/files/{id}` list):
  `reference_60m.tif` (S2 synthetic band, 60 m), `moving_60m.tif` (EMIT before), `corrected_60m.tif`
  (EMIT after), `fused_cube.tif` (258 bands), and NEW **`preview_rgb.tif`** (3-band uint8 true-colour COG at
  10 m from S2 B04/B03/B02, with overviews — fast tiles). Older jobs may lack `preview_rgb.tif`.
- Tiles: `GET /api/processing/tiles/{id}/{name}/{z}/{x}/{y}.png?bands=1` (grey) or `bands=1,2,3` (RGB).
  Bounds: `GET /api/processing/rasters/{id}/{name}` → `{ bounds_wgs84: [w,s,e,n], count, … }`.

## Files allowed to change
- `frontend/src/features/processing/BeforeAfterComparator.tsx` (create), other new files under
  `frontend/src/features/processing/` if needed
- `frontend/src/features/processing/RegistrationReportView.tsx` (add an « Comparer avant / après » button)
- `frontend/src/features/processing/CoregistrationPanel.tsx` (pass job id / open state only)
- `frontend/src/App.tsx` — ONLY the `useCubeLayer` hook: use `preview_rgb.tif` with `bands=1,2,3` when it is in
  the job's file list, else fall back to `fused_cube.tif` with `bands=3,2,1`
- `frontend/src/styles.css` — append only

## Requirements
1. Full-screen overlay (fixed, above the app, `Échap` and a « Fermer » button close it) with **two synchronised
   MapLibre maps** stacked in the same box and a **draggable vertical divider** (mouse + touch + keyboard ←/→):
   left side shows map A clipped (`clip-path: inset(...)`), right side map B. No new npm dependency.
2. A segmented control chooses the pair: « Référence S2 ↔ EMIT avant », « Référence S2 ↔ EMIT après »,
   « EMIT avant ↔ EMIT après ». Layers are grey tiles (`bands=1`) of the 60 m rasters, on top of the existing
   satellite basemap style (copy the BASE_STYLE pattern from `map/MapCanvas.tsx`; you may export it from there
   ONLY by adding `export` to the constant — no other change to MapCanvas).
3. Labels in each half corner (« Sentinel-2 (réf.) », « EMIT avant », « EMIT après »), opacity slider, fit to the
   raster bounds on open. Camera sync both ways without feedback loops.
4. A short caption explains what to look for (French): « Les routes et gradins des carrières doivent se
   superposer ; un décalage résiduel < 1 pixel (60 m) est attendu. ».
5. Clean up both maps on close (no leaks), works at 760 px width.

## Acceptance criteria
- [ ] `cd frontend; npm run build` and `npx oxlint src` pass.
- [ ] No change outside allowed files. Existing panels untouched except the documented hooks.
- [ ] Notes explain the camera-sync approach and any limitation.

## Notes (delegate fills in)

- Implémentation par Codex A, sans commit ni installation de paquet. Fichiers modifiés :
  `frontend/src/features/processing/BeforeAfterComparator.tsx` (nouveau),
  `frontend/src/features/processing/RegistrationReportView.tsx`,
  `frontend/src/features/processing/CoregistrationPanel.tsx`,
  `frontend/src/App.tsx` (uniquement `useCubeLayer`), `frontend/src/styles.css` (ajout en fin de fichier),
  et cette section Notes. Les modifications des autres agents restent intactes.
- Comparateur dans un `<dialog>` modal natif, avec portail vers `document.body`, fermeture par Échap ou
  « Fermer », confinement du focus et restitution du focus au bouton d’ouverture. Deux cartes MapLibre
  de même taille : carte gauche découpée par `clip-path`, carte droite en dessous. Trois paires, libellés,
  opacité commune, séparateur à capture de pointeur (souris/tactile), flèches ←/→, Maj pour un pas de 10 %,
  Début/Fin pour les extrêmes. Le fond satellite reprend le style de `MapCanvas.tsx`, sans modifier ce fichier.
- Synchronisation : chaque événement `move` copie centre, zoom, orientation, inclinaison et roulis via
  `jumpTo` sur l’autre carte. Un verrou partagé avec `try/finally` ignore l’événement réciproque synchrone,
  évitant les boucles. Les cartes restent montées lors du changement de paire ; leurs sources changent de
  tuiles. Le cadrage initial utilise l’emprise WGS84 de `reference_60m.tif`, commune aux trois rasters 60 m.
  Un `ResizeObserver` redimensionne les deux cartes ; sa déconnexion et les deux `map.remove()` ont lieu
  au démontage. Les réponses asynchrones tardives sont ignorées après fermeture.
- `useCubeLayer` consulte la liste des fichiers : `preview_rgb.tif` / `bands=1,2,3` si présent, sinon
  `fused_cube.tif` / `bands=3,2,1` (également si la liste est indisponible). Nettoyage de la couche et garde
  contre les réponses tardives lors d’un changement de tâche.
- Vérifications exécutées depuis `frontend/` :
  - `npm run build` : code de sortie **0** ; `tsc -p tsconfig.json && vite build`, **40 modules transformés**,
    `built in 1.36s`. Avertissement Vite : certains fragments dépassent **500 kB** après minification
    (bundle principal 1 357,24 kB, graphique spectral 4 638,35 kB).
  - `npx oxlint src` avec `npm_config_offline=true` : code de sortie **0**, aucune sortie ni diagnostic.
  - `git diff --check -- frontend/src/App.tsx frontend/src/features/processing/CoregistrationPanel.tsx
    frontend/src/features/processing/RegistrationReportView.tsx frontend/src/styles.css` : code **0**,
    aucun défaut d’espacement ; avertissements Git de normalisation CRLF vers LF.
  - Vérification navigateur ponctuelle via script en mémoire (`node --input-type=module`, Playwright déjà
    installé), réponses API et tuiles synthétiques sans accès réseau externe, sur le serveur Vite existant
    `http://localhost:5173` : code **0**. À **760 px**, les trois paires, séparateur souris/tactile/clavier,
    opacité des deux cartes, fermeture Échap/bouton, réouverture et restitution du focus passent. Deux
    mises à jour de caméra opposées donnent des caméras identiques et exactement **4 événements move** ;
    les deux `map.remove()` sont observés à la fermeture. Prévisualisation RGB et repli pour une ancienne
    tâche vérifiés, aucune erreur JavaScript de page.
  - Essais préliminaires de cette vérification : lancement Vite sur 5187 refusé (code **1**, serveur déjà
    actif sur 5173), navigateur `channel: 'chrome'` absent (code **1**). Chromium fourni avec Playwright
    est disponible (code **0**), utilisé sans installation. Deux essais du script ont échoué côté banc
    de vérification (encodage PowerShell d’un libellé français puis erreur de substitution du script),
    corrigés avant les exécutions réussies ; aucun changement du produit n’en a résulté.
- Limites : validation navigateur sur données synthétiques, sans évaluer visuellement le recalage réel
  ni le backend en cours de modification. WebGL et les API natives modernes (`dialog`, Pointer Events,
  `ResizeObserver`) sont requis ; le fond Esri reste externe comme dans la carte existante. Une erreur
  d’emprise ou de chargement des tuiles est signalée en français. Questions ouvertes : aucune.

## Review (orchestrator fills in)
- Diff read: native `<dialog>`, two synchronised maps (re-entrancy lock + `jumpTo`), clip-path divider with pointer and keyboard support, cleanup on close. `useCubeLayer` now prefers `preview_rgb.tif`.
- Orchestrator fix: `.comparator__map` was at the same specificity as MapLibre's `.maplibregl-map { position: relative }`, the same order-dependent collapse T-008 found on the main map. Specificity raised.
- Checks: build and lint OK. The E2E registration spec now opens the comparator on real data and saves `docs/figures/e2e/comparateur-avant-apres.png`.
- Decision: **accepted with fix**.
