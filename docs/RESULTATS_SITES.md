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

## 5. Ce qui reste à établir avec l'OCP
La précision thématique (OA, précision utilisateur et producteur) exige des points de vérité terrain :
voir `QUESTIONS_ENCADRANT.md`. L'outil de calibration (`scripts/calibrate_m4.py`) est prêt.
