# ADR-004 — M3 : affinement hybride EMIT → 10 m, moyennage spectral ×2 et budget de ressources

- **Statut :** accepté · 2026-12-01 · l'effet sur M4 reste **à calibrer** avec la vérité terrain (§5)
- **Code :** `backend/geocore/m3_coregistration/sharpen.py`, `fusion.py`, `app/worker/tasks/m3_tasks.py`
- **Tests :** `tests/unit/test_m3_sharpen.py` (vérité 10 m connue, égalité CPU/GPU), `tests/api/test_coregistration_e2e.py`

## 1. Contexte
- Un camarade a saturé sa machine (RAM 97 %, disque 100 %, CPU 100 %) en lançant des recalages.
- Profil mesuré sur la zone de développement de Khouribga : le recalage lui-même (corrélation de phase)
  prend **0,3 s**. Tout le coût est dans la **fusion** : 248 bandes EMIT suréchantillonnées de 60 à 10 m
  (36 × plus de pixels, aucun détail réel), puis pyramides et COG sur tous les cœurs avec 1 Go de cache
  GDAL : **68–96 s, 6,6 Go de pic**, 1,1 Go de cube. Deux tâches en parallèle (`--concurrency=2`) ≈ 13 Go.
- Le bilinéaire ne crée aucun détail : l'EMIT « à 10 m » est un 60 m lissé.

## 2. Options évaluées (protocole de Wald, tuile réelle 240 × 240 px, 248 bandes)
EMIT 60 m dégradé à 360 m et S2 10 m dégradé à 60 m (moyenne par blocs, rapport 6), fusion, comparaison
au vrai EMIT 60 m. En plus des métriques usuelles, on mesure la conservation des profondeurs de bande
utilisées par M4 (r entre la profondeur de référence et la profondeur fusionnée).

| Méthode | Temps | SAM | PSNR | ERGAS | r Fe³⁺ 900 | r Al-OH 2205 | r CO₃ 2330 |
|---|---|---|---|---|---|---|---|
| Bilinéaire (avant) | 0,5 s | 0,89° | 28,4 | 1,02 | 0,84 | 0,85 | 0,88 |
| **Hybride (retenu)** | **0,5 s** | **0,60°** | **31,1** | **0,76** | **0,91** | **0,85** | **0,88** |
| SFIM (dépôt `baosen-h/HyperspectralImageFusion`) | 3 s | 0,63° | 30,6 | 0,81 | 0,91 | 0,84 | 0,86 |
| GLP | 13 s | 0,70° | 30,8 | 0,79 | 0,79 | 0,84 | 0,76 |
| GSA | 3 s | 0,77° | 30,2 | 0,85 | 0,76 | 0,78 | 0,64 |
| FUSE | 23 s | 0,75° | 30,6 | 0,87 | 0,86 | 0,17 | 0,64 |
| CNMF | 28 s | 0,68° | 30,1 | 0,85 | 0,78 | 0,55 | 0,54 |
| MAPSMM | 81 s | 0,68° | 30,5 | 0,82 | 0,87 | 0,44 | 0,25 |
| HySure | 227 s | 0,73° | 30,1 | 0,84 | 0,74 | 0,49 | 0,60 |

Les méthodes qui injectent un détail **par bande** dans le SWIR inventent des creux : B12 fait 185 nm de
large et ne peut pas résoudre un creux de 40 nm à 2330 nm. Le dépôt évalué n'est pas réutilisable tel
quel (float64 en mémoire, boucles Python par pixel, aucune gestion des NaN, pas de GPU, CNMF cassé sous
NumPy 2) ; sa méthode SFIM a servi de base.

## 3. Décision
1. **Affinement hybride** (`sharpening="hybrid"`, défaut) : chaque bande EMIT interpolée est multipliée
   par un facteur de modulation spatiale mesuré sur Sentinel-2.
   - **VNIR < 1300 nm** : un « pan » par bande EMIT = combinaison non négative des 10 bandes S2 (NNLS
     ajusté à 60 m, réduit exactement à un système 11 × 11 par Cholesky) ; facteur = pan 10 m / pan 60 m.
   - **SWIR ≥ 1300 nm** : un seul facteur par région (B11 pour 1300–1900 nm, B12 au-delà). Toutes les
     bandes d'une région reçoivent le même facteur ⇒ **les profondeurs de bande Al-OH, Si-OH, CO₃ sont
     exactement celles du 60 m** (r = 0,996 sur la carte CO₃ réelle ; l'écart vient du moyennage ×2).
   - Le S2 « basse résolution » est moyenné sur la grille native EMIT, décalé du vecteur de recalage,
     puis échantillonné **par les mêmes coordonnées** que l'EMIT : le facteur ne contient que le vrai détail.
   - Facteur borné à [0,25 ; 4] ; facteur 1 (bilinéaire) là où il est indéfini.
2. **Moyennage spectral ×2** (`hsi_bin=2`, défaut) des bandes EMIT voisines, jamais à travers une bande
   atmosphérique : pas ≈ 15 nm (doublet kaolinite 2165/2205 nm toujours résolu), SNR × √2, cube et
   temps de fusion ≈ ÷ 2. Le recalage utilise toujours les bandes natives.
3. **Budget** : `WEBSIG_FUSION_THREADS = min(cœurs, 4)` pour l'interpolation **et** l'écriture du COG,
   cache GDAL 256 Mo, `WEBSIG_WORKER_CONCURRENCY = 1`.
4. **GPU optionnel** (`WEBSIG_USE_GPU=auto`, extra `.[gpu]` = CuPy) : même code (NumPy/SciPy ↔ CuPy),
   résultats identiques à 10⁻⁴ de réflectance (test automatique). Gain ×13 sur le calcul mais ≈ 12 % de
   bout en bout, car l'écriture compressée du COG domine. L'image Docker reste CPU.

## 4. Résultats (scène complète, machine 16 cœurs)

| | Fusion | Pic RAM | Cube COG | Bandes |
|---|---|---|---|---|
| Avant | 68–96 s | 6,6 Go | 1,10 Go | 258 |
| Après, CPU | 74 s | 1,9 Go | 0,78 Go | 135 |
| Après, GPU (RTX 4060) | 65 s | 2,4 Go | 0,78 Go | 135 |

Le cube hybride se compresse moins bien que le bilinéaire à bandes égales (il contient du détail réel).

## 5. Conséquence sur M4 — à calibrer
Mêmes graines de démonstration, mêmes paramètres :

| Surface finale (ha) | Bilinéaire 248 b. | Bilinéaire 125 b. | Hybride 125 b. |
|---|---|---|---|
| SAM 3° — Calcaire / Marne / Phosphate | 527 / 696 / 179 | 380 / 680 / 183 | 315 / 1156 / 32 |
| Seuil auto 50 % | 362 / 387 / 26 | 280 / 370 / 25 | 206 / 338 / 12 |

- Le moyennage ×2 seul change peu la propagation (IoU phosphate 0,92–0,97, marne 0,95–0,97) ; le calcaire
  final baisse via la validation SWIR.
- L'hybride change nettement la propagation SAM (IoU phosphate 0,15 à 3°, 0,44 en seuil auto). Le
  bilinéaire laissait la croissance de région « glisser » à travers le flou de 60 m ; l'hybride rétablit
  les contrastes à 10 m et coupe ces chemins. Les profondeurs de bande médianes des classes, elles, ne
  bougent pas (CO₃ calcaire 0,104 → 0,100 ; phosphate 0,029 → 0,027).
- **Aucune des deux cartes n'est validée** : seuls des points de terrain (QUESTIONS_ENCADRANT A1) diront
  laquelle est la plus juste. Les seuils de l'ADR-002 ont été réglés sur le cube bilinéaire.
- Le bilinéaire reste disponible en un clic (Recalage → Paramètres avancés), pour comparer.

## 6. Pistes
- Graines moyennées sur 3 × 3 pixels pour un cube à 10 m texturé (référence de classe plus stable).
- Calibrer le seuil SAM séparément pour le cube hybride avec `scripts/calibrate_m4.py`.
- Option « cube EMIT à 60 m séparé » si le volume disque redevient un problème (≈ 75 Mo au lieu de 0,7 Go).
