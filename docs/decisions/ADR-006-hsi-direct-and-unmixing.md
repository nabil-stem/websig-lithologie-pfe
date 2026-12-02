# ADR-006 — Mode hyperspectral direct (EMIT seul) et démélange spectral (M5)

- **Statut :** accepté · 2026-12-02 · suite de la réunion avec l'encadrant du 2026-12-01 (chantier C3)
- **Code :** `backend/geocore/m3_coregistration/hsi_direct.py`, `backend/geocore/m5_unmixing/`,
  `backend/app/worker/tasks/m5_tasks.py`, `backend/app/api/processing/unmixing.py`,
  `frontend/src/features/unmixing/UnmixingPanel.tsx`, mode « EMIT seul » de l'onglet Recalage
- **Tests :** `tests/unit/test_m5_unmixing.py`, `tests/api/test_m5_e2e.py`, `frontend/tests/e2e/m5.spec.ts`
- **Validation :** `lab/unmixing/RESULTS.md` (DC1, Samson, Cuprite)

## 1. Contexte
L'encadrant demande que le géologue puisse travailler **directement sur l'image hyperspectrale**,
sans Sentinel-2, recalage ni fusion, et qu'il dispose de **cartes d'abondance** (démélange :
endmembers, proportions par pixel).

## 2. Décisions

### 2.1 Mode « EMIT seul » = mêmes produits que la fusion
Une tâche `m5.hsi_direct` écrit, à partir d'une scène EMIT seule, **exactement les mêmes fichiers**
qu'une tâche de fusion : `fused_cube.tif` (COG int16 × 10 000, entrelacé par pixel, aperçus),
`fused_cube_bands.json` (bandes `source: "HSI"` uniquement, `sharpening.mode: "hsi_direct"`) et
`preview_rgb.tif`. L'annotation (M4), l'inspecteur spectral et le démélange (M5) fonctionnent donc
**sans aucune modification**. Le cube est seulement reprojeté (une interpolation bilinéaire) de la
grille géographique d'EMIT vers la zone UTM locale. La résolution est le **plus grand côté** du
pixel EMIT (0,00054° fait 60 m nord–sud mais ≈ 51 m est–ouest à 33° N) : jamais de suréchantillonnage.

Seule adaptation de M4 : sans bandes B04/B08, le **NDVI** est calculé avec les bandes
hyperspectrales les plus proches de 665 et 833 nm (le masque de végétation reste actif).

### 2.2 Démélange : HySime → VCA → FCLS exact
- **HySime** estime le nombre de matériaux, **plafonné à 8** (il surestime sur scène réelle : 71
  sur Samson sans bruit) ; le géologue peut imposer 2 à 20.
- **VCA** extrait les spectres purs sur un échantillon de 40 000 pixels lu dans un **aperçu stocké
  du COG** (1,2 s au lieu de 57 s par rééchantillonnage à la volée).
- **FCLS** (proportions ≥ 0, somme 1) résolu **exactement** par la méthode de Lawson–Hanson,
  vectorisée (pixels de même ensemble actif résolus ensemble). Une ADMM a été écartée : sur
  Youssoufia, 99,5 % des pixels sont hors du simplexe et elle laissait jusqu'à 0,09 d'erreur.
- Les abondances sont calculées par blocs de lignes à pleine résolution (aperçu ×2, ×4… si l'image
  dépasse 6 M pixels).

### 2.3 Lecture minéralogique : famille d'absorption d'abord, nom ensuite
- **Bibliothèque intégrée :** USGS splib07a, chapitre minéraux (307 spectres ASD, domaine public),
  ré-échantillonnée à 2 nm (`geocore/m5_unmixing/data/*.npz`, 1,15 Mo, déclarée en `package-data`).
- **Famille** selon la position de l'absorption SWIR la plus profonde : Al-OH (2150–2235 nm, argiles
  et micas), Fe-OH / Si-OH (2235–2285), CO₃ / Mg-OH (2285–2365, carbonates).
- **Candidats** : angle entre spectres à continuum retiré dans 2000–2450 nm si l'absorption
  (lissée sur 5 bandes) atteint 4 %, sinon angle sur le spectre entier (quartz, hématite, ombre).
- **Confiance** « forte » seulement si l'absorption est profonde (≥ 10 %) **et** la forme proche
  (≤ 3°) ; un petit angle sur une absorption faible ne discrimine pas les minéraux.

## 3. Mesures
| | Résultat |
|---|---|
| DC1 (simulé, 5 minéraux) | HySime 5/5, angle 0,00°, erreur de proportion 0,0001 |
| Samson (réel) | angle 5,5° ± 0,3, erreur de proportion 0,12 ± 0,03 (5 tirages) |
| FCLS vs scipy | écart ≤ 3·10⁻⁶, même objectif ; 8 matériaux, 100 000 px : 0,6 s |
| Auto-identification | 296/296 spectres USGS reconnus (bandes EMIT, bruit 0,5 %) |
| Cuprite | Al-OH 2180–2208 nm (alunite, micas, smectite) ; 2142 nm = buddingtonite, hors bibliothèque, classée « autre » |
| Youssoufia, cube 10 m (4,7 M px) | 65 s (SWIR) ; carbonates à 2312 / 2326–2341 nm, argiles à 2208 nm |
| Youssoufia, EMIT seul (60 m) | cube 13 s, démélange 5 s, M4 3 s avec NDVI EMIT (1,0 % exclu à 0,3) |

## 4. Limites
- Bibliothèque sans montmorillonite, illite, gypse, palygorskite, francolite : à compléter via
  `WEBSIG_SPECTRAL_LIBRARY_DIR` (fichiers deux colonnes téléchargés depuis la publication USGS ;
  le serveur ScienceBase refuse les téléchargements automatisés).
- Minéraux proposés = candidats ; la validation demande un géologue et des échantillons de terrain.
- VCA suppose des pixels purs ; à 60 m, les spectres extraits sont les plus extrêmes de la scène.
- Le mode EMIT seul garde la géolocalisation absolue d'EMIT (≈ 15–40 m d'écart mesuré par rapport
  à Sentinel-2 sur nos sites), non corrigée faute de référence.
