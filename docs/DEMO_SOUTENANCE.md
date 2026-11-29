# Scénario de démonstration — soutenance PFE 2 (≈ 12 min)

**Avant la séance (J−1)** : `docker compose up -d` (avec `WEBSIG_HOST_DATA=C:/websig-data`). Lancer une
fois le recalage de la zone de développement et la segmentation de démonstration pour avoir des
résultats en cache. Vider `localStorage` du navigateur de démonstration, sauf `websig.lastCubeJob`.
Lancer `cd frontend; npx playwright test` : tout doit être vert. Prévoir les captures
`docs/figures/e2e/*.png` en secours si le réseau ou la machine fait défaut.

| Temps | Écran | Ce qu'on montre | Message clé |
|---|---|---|---|
| 0:00 | Diapositive | Problème : cartographier les faciès d'Ouled Abdoun avec EMIT (285 bandes, 60 m) + Sentinel-2 (10 m) | Deux capteurs, deux grilles, ~3 h d'écart d'acquisition |
| 1:00 | WebSIG, badge vert | Architecture imposée : FastAPI + Celery/Redis + React/MapLibre/Plotly, Docker | L'interface ne se bloque jamais : tout calcul long est une tâche de fond |
| 2:00 | Onglet Recalage | Lancer le recalage (progression en direct) ; pendant le calcul, expliquer la corrélation de phase pondérée (Hann + passe-bas gaussien), les fenêtres 128 px et le filtre 3-MAD | Pondération ×8 plus précise sur tests synthétiques (0,010 vs 0,086 px) |
| 4:00 | Rapport de calage | Modèle affine retenu ; RMSE 24,8 → 16,2 m ; **hold-out 12,9 m (affine) vs 17,5 m (translation)** | Choix du modèle justifié sur des fenêtres non vues, pas seulement sur l'ajustement |
| 5:00 | Comparateur avant/après | Glisser le séparateur : routes et gradins se superposent | Contrôle visuel indispensable avant de faire confiance au cube |
| 6:00 | Carte | Couche couleurs naturelles du cube fusionné (258 bandes, COG) | Une seule interpolation : décalage + reprojection + suréchantillonnage |
| 6:15 | Rapport AOI complète (pré-calculé) | Bassin entier : translation pure ; sous-zone de 23 km : composante affine significative | La géolocalisation EMIT varie localement — le choix de modèle est fait par les données |
| 6:30 | Annotation → Inspecter | Cliquer sur une carrière puis sur un banc carbonaté : comparer les spectres ; creux CO₃ 2330 nm | ADR-001 : la francolite n'a pas de bande SWIR diagnostique forte → on valide par contraste |
| 8:00 | Import CSV | Importer un fichier de sondages en **Lambert Nord Maroc** avec une ligne fautive | Pensé pour les données OCP réelles ; erreurs par ligne en français |
| 9:00 | Segmentation | Lancer (≈ 12 s) ; polygones colorés ; tableau par étape (propagé → SWIR → final) | Chaque filtre est traçable ; « compatible phosphate », jamais « détecté » |
| 10:30 | Exports | Ouvrir le GeoPackage dans QGIS (champs lisibles) | Livrable directement utilisable par le géologue |
| 11:00 | Diapositive | Limites + calibration : graines de démonstration, protocole de validation spatiale par blocs prêt, questions envoyées à l'OCP | Honnêteté scientifique : ce qui est mesuré, ce qui ne l'est pas |

## Chiffres de référence (mesurés, 2026-11-29)

| Mesure | Valeur |
|---|---|
| Tests automatisés backend | 148 (hors ligne) |
| **Benguerir de bout en bout** | EMIT 27/11/2023 téléchargée (1 025 Mo, somme de contrôle vérifiée) → recalage 82 s (13,6 m E, 5,3 m N ; RMSE 23,2 → 18,9 m) → segmentation 17 s |
| Tests E2E navigateur (Playwright, pile Docker réelle) | 5/5 : CSV Lambert, smoke, Données Benguerir (catalogues réels), recalage réel (56 s), annotation (18 s) |
| Recherche catalogues (Benguerir, 7 mois) | 2,4 s — paire EMIT + S2 du 27/11/2023 classée 1re (2,6 h d'écart, 99 % de couverture) |
| Acquisition S2 fenêtrée (mine de Benguerir 15 × 18 km) | 15 s, aucune tuile complète téléchargée |
| Tuiles d'aperçu des scènes | 0,07–0,19 s (contre 1,9 s) |
| Recalage zone de développement (23 × 22 km) | 81 s, COG 258 bandes, 1,16 Go |
| Segmentation fenêtre 5,5 × 5,3 km, 10 m, 248 bandes | 12–13 s |
| **Recalage AOI complète** (≈ 47 × 39 km) | **5 min 19 s** ; COG 258 bandes 4767 × 3982 (3,87 Go) ; translation (hold-out affine 0,317 ≈ translation 0,319 px) ; décalage −6,9 m N, +0,6 m E ; RMSE 22,1 → 20,7 m — **reproduit l'étude de référence** (99/70/70 fenêtres, dy +0,117) |
| Tuiles d'aperçu (COG RGB 3 bandes) | 0,1–0,4 s (contre 5,8 s depuis le cube 258 bandes) |

## Questions probables du jury (réponses courtes)

- **« Votre RMSE prouve-t-il la précision ? »** Non. C'est la dispersion des décalages par fenêtre. Le hold-out
  mesure la généralisation ; une précision absolue exige des points GPS (question A6 à l'encadrant).
- **« Pourquoi pas de bande du phosphate ? »** La carbonate-fluorapatite est quasi plate entre 2000 et 2500 nm
  (ses bandes P–O sont dans l'infrarouge thermique). On s'appuie sur la ressemblance aux graines et sur le
  contraste avec les carbonates (CO₃ 2330 nm) et les argiles (Al-OH 2205 nm). Sources dans l'ADR-001.
- **« 10 m ou 60 m ? »** La physique de l'EMIT est à 60 m. Le 10 m vient de Sentinel-2 et du rééchantillonnage.
  C'est affiché dans le rapport et dans l'interface.
- **« Comment savez-vous que la segmentation est juste ? »** Sur scène synthétique : chaque lithologie est
  retrouvée sous ses graines et le banc phosphaté carbonaté est retiré par le CO₃. Sur données réelles :
  protocole de calibration par blocs spatiaux prêt, en attente de vérité terrain OCP.
