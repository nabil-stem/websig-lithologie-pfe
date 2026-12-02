# Résultats sur données réelles — Ouled Abdoun (Khouribga) et Gantour (Benguerir)

Mesures du 29/11/2026, pile Docker de production, données téléchargées par l'application elle-même.
Les graines de segmentation sont des **graines de démonstration choisies par critères spectraux**
(ADR-001), pas une vérité terrain : les surfaces ci-dessous montrent le comportement de l'outil,
pas une cartographie géologique.

## 1. Données

| | Khouribga | Benguerir |
|---|---|---|
| EMIT L3 RFL V002 | 19/08/2022 14:02 UTC, 0 % nuages | **27/11/2023 14:00 UTC, 0 % nuages** — téléchargé (1 025 Mo, somme de contrôle NASA vérifiée, 2 min 38 s) |
| Sentinel-2 L2A | S2B 19/08/2022 11:06 UTC | S2A 27/11/2023 11:22 UTC, lecture fenêtrée de 2 tuiles MGRS (15–132 s) |
| Écart d'acquisition | 2,7 h | 2,6 h |
| Choix de la paire | étude de référence | 1re de la liste « Paires recommandées » (couverture conjointe 99 %) |

## 2. Recalage (Module 3)

| | Khouribga AOI complète | Khouribga zone de dév. | **Benguerir AOI** |
|---|---|---|---|
| Grille 60 m | 664 × 795 | 379 × 399 | 486 × 477 |
| Fenêtres fiables | 70 / 99 | 14 / 20 | 32 / 36 |
| Décalage EMIT → S2 | 6,9 m S, 0,6 m E | — | **5,3 m N, 13,6 m E** (± 3,5 m) |
| Modèle | translation (affine +3,7 %) | affine (+22 %, confirmé en hold-out) | translation (affine +11,9 %) |
| RMSE avant → après | 22,1 → 20,7 m | 24,8 → 16,2 m | **23,2 → 18,9 m** |
| Résidu hold-out | 19,1 m | 12,9 m | 19,4 m |
| Précision absolue indicative | ≈ 20 m | ≈ 15 m | ≈ 20,7 m |
| Durée / cube fusionné | 5 min 19 s / 3,87 Go | ~50 s / 1,16 Go | **82 s / 2,0 Go** |

**Lecture.** L'erreur de géolocalisation d'EMIT n'est ni constante ni uniforme : vers le sud à Khouribga,
vers l'est à Benguerir, avec une composante affine locale sur la sous-zone de Khouribga. Le recalage doit
donc être calculé **par scène**, comme le fait l'outil.

## 3. Signatures spectrales autour des mines (profondeurs de bande, 95e centile)

| | Khouribga | Benguerir |
|---|---|---|
| CO₃ 2330 nm (carbonates) | **0,095** | 0,046 |
| Al-OH 2205 nm (argiles) | 0,023 | **0,045** |
| Pixels clairs à CO₃ et Al-OH faibles (« compatibles phosphate ») | 78 | 4 421 |

Le contraste carbonates / argiles diffère nettement entre les deux bassins. L'interprétation géologique
(nature des verses, faciès exploités) demande la vérité terrain OCP.

## 4. Segmentation (Module 4) — sensibilité au seuil

| Seuil SAM | Khouribga (zone 5,5 × 5,3 km) | Benguerir (zone 5,7 × 5,7 km) |
|---|---|---|
| 1,5° | — | 48 % étiqueté |
| 2° | 37 % | 68 % |
| 3° | 49 % | **80 %** |
| 5° | 66 % | — |
| **Automatique (50 %)** | **1,41° → 27 %** | **1,22° → 38 %** |

- **Un seuil fixe ne se transpose pas** : les surfaces de Benguerir sont spectralement plus homogènes.
  Le **seuil automatique** (nouvelle option) déduit l'angle des données du site.
- **NDVI** à Benguerir : 0,46 % de la zone exclue à 0,2 et 0,08 % à 0,3 ; le choix du seuil est sans effet
  sur ce site aride (réponse factuelle à la question B3).
- Durée : 12–17 s par segmentation (≈ 300 000 pixels × 248 bandes à 10 m).

## 5. Nouveaux sites (2026-12-02, emprises provisoires)
Demande de l'encadrant (réunion du 01/12) : rendre l'outil utilisable au-delà de Khouribga et de
Benguerir. Chaque emprise a été placée sur une image Sentinel-2 sans nuages (graticule à 0,05°),
puis l'archive EMIT (08/2022 → 12/2026) a été interrogée. « Exploitable » = couverture ≥ 80 % et
nuages ≤ 20 %. Végétation : part des pixels NDVI > 0,3 sur l'image Sentinel-2 de l'été 2024.

| Site | Emprise [O, S, E, N] | Granules EMIT | Exploitables | Végétation | Contexte |
|---|---|---|---|---|---|
| Youssoufia | −8,58 32,14 −8,32 32,31 | 11 | 3 (2023-06-16, 07-27, 08-16) | 1,2 % | Gantour ouest, bande d'exploitation à l'est et au sud de la ville |
| Fès — Prérif | −5,10 34,07 −4,85 34,25 | 14 | 7 (2023 → 2025) | 6,8 % | Collines marneuses au nord de la ville ; ville et Saïss exclus |
| Azrou | −5,33 33,35 −5,11 33,53 | 15 | 6 (2023 → 2026) | 31,3 % | Causse : calcaires, dolomies, basaltes ; forêt de cèdres |
| *Benguerir (référence)* | −7,92 32,17 −7,76 32,33 | 13 | 2 | 0,2 % | Mine à ciel ouvert |

- **Choix des emprises.** Une première boîte de 20 km centrée sur Fès tombait sur la ville et sur
  la plaine cultivée du Saïss : elle a été déplacée au nord, sur le Prérif nu. Celle de Youssoufia
  a été recentrée sur les exploitations, visibles à l'est de la ville et non sur la ville.
- **Ce que ces sites apportent.** Youssoufia teste le même faciès phosphaté sur un autre secteur
  du bassin des Gantour. Fès et Azrou sortent du phosphate (marnes, calcaires, dolomies, basaltes) :
  ils testent la généralité de l'outil, et Azrou la robustesse du masque de végétation.
- **Statut.** Les trois emprises restent **provisoires** tant que l'encadrant ou la cliente ne les a
  pas confirmées. Un fichier `WEBSIG_SITES_FILE` permet de les corriger sans changer le code.
- **Reproduire.** Recherche dans l'onglet Données avec le site choisi ; les chiffres ci-dessus
  viennent de `search_emit` (CMR) et d'une lecture Sentinel-2 à 30 m.

## 6. Youssoufia de bout en bout (2026-12-02)
Chaîne complète de l'application sur le nouveau site, par l'API réelle (`lab/pipeline/run_site.py`
et `run_hsi_direct.py`) :

| Étape | Résultat |
|---|---|
| Recherche « EMIT d'abord » | EMIT du 16/08/2023 (couverture 100 %, nuages 0 %) ; 4 dates Sentinel-2 à ±5 j |
| Composite Sentinel-2 (médiane) | **96 % de l'emprise** observée sans nuage, contre 86 % pour la meilleure date seule |
| Recalage (M3) | **40,2 → 16,3 m**, hold-out **15,2 m** ; translation (gain affine 18 % < 20 %), décalage 35 m E / 11 m N |
| Fusion hybride | cube 135 bandes à 10 m, 2461 × 1898 px, 765 Mo ; acquisition 2 min 16, recalage + fusion 1 min 20 |
| Démélange SWIR (M5, 10 m) | 65 s ; carbonates à 2312 nm (type dolomite) et 2326–2341 nm (type calcite), argiles Al-OH à 2208 nm, un matériau sans absorption nette qui suit la bande d'exploitation |
| EMIT seul (60 m) | cube 13 s, démélange 5 s (mêmes familles), annotation M4 3 s avec NDVI tiré d'EMIT |

Le hold-out (15,2 m) est du même ordre qu'à Khouribga (12,9 m) et Benguerir (19,4 m).

## 7. Ce qui reste à établir avec l'OCP
La précision thématique (OA, précision utilisateur et producteur) exige des points de vérité terrain :
voir `QUESTIONS_ENCADRANT.md`. L'outil de calibration (`scripts/calibrate_m4.py`) est prêt.
