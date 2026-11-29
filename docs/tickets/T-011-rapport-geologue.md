# T-011 — Rapport géologique (figures, schéma, graphiques) depuis une segmentation

- **Demande :** le géologue doit pouvoir produire un rapport avec figures, schéma et graphiques à
  partir de son travail dans l'outil (graines, propagation, interprétation).
- **Réalisé par :** Claude (orchestrateur), sans délégation : le format touche l'API, le worker,
  la science (spectres, profondeurs de bande) et l'UI à la fois.

## Interface
- `POST /api/processing/segmentation/{job_id}/rapport` · body `ReportRequest {title, author,
  organisation, notes}` → `202 JobAccepted(kind="report")`; tâche Celery `m4.report`.
- `GET /api/processing/rapports/{job_id}` → HTML autonome, CSP `default-src 'none'; img-src data:`.
- Produits de la tâche : `rapport.html`, `rapport_lithologique.zip`, `rapport_meta.json`
  (téléchargement par `/api/processing/files/{job_id}/{name}`).

## Contenu
7 figures (matplotlib, API objet, thread-safe) : schéma de traitement M3→M4 avec chiffres par
étape ; recalage (vecteurs par fenêtre, dispersion, modèle, RMSE) ; carte (fond couleurs naturelles,
classes, graines, échelle, nord, UTM) ; surfaces + effet de chaque contrainte ; spectres moyens
(enveloppe 10–90 %) + SWIR continuum supprimé (enveloppe convexe) ; profondeurs de bande
(médiane ± MAD, ADR-001) ; sensibilité NDVI. Synthèse chiffrée automatique (formulation prudente),
interprétation libre du géologue (échappée : aucun HTML accepté), limites, paramètres.
ZIP : PNG 300 dpi + SVG, CSV (`;`, virgule décimale, BOM UTF-8), couches SIG.

## Vérification
- `pytest` 154 ✔ (dont `test_geologist_report_html_and_dossier`, `test_reporting.py`,
  `test_io_cube.py`) ; ruff ✔ ; `tsc`/oxlint ✔ ; Playwright 5/5 ✔ (l'E2E génère un rapport réel).
- Données réelles Benguerir : 7 figures relues visuellement.
- Performance : 105 s → 10 s. Cause : lecture décimée (`out_shape` + moyenne) d'un COG 248 bandes
  entrelacé PIXEL (98 s). Correction à la source dans `geocore/io/cube.py` : lecture directe du
  niveau d'aperçu du COG (≈ 1 s) — profite aussi à la segmentation des grandes zones.
