# ADR-005 — Recherche « EMIT d'abord » et composite Sentinel-2 sans nuages

- **Statut :** accepté · 2026-12-02 · suite de la réunion avec l'encadrant du 2026-12-01
- **Code :** `backend/geocore/acquisition/pairs.py`, `composite.py`, `app/worker/tasks/m1_tasks.py`,
  `frontend/src/features/data/SearchForm.tsx`, `SearchResults.tsx`, `AcquisitionBox.tsx`
- **Tests :** `tests/unit/test_acq_pairs.py`, `tests/unit/test_acq_composite.py`,
  `tests/api/test_data_routes.py`, `frontend/tests/e2e/roi.spec.ts`

## 1. Contexte
La recherche classait les paires EMIT × Sentinel-2 par une somme pondérée :
`Δt/24 + nuages_EMIT/20 + nuages_S2/20 + (100 − couverture)/10`. Les critères sont bons, mais les
poids sont arbitraires (remarque de l'encadrant). La pratique qu'il a demandée : choisir d'abord la
meilleure image EMIT, puis combiner toutes les images Sentinel-2 prises de 5 à 10 jours autour.

## 2. Décision
1. **EMIT d'abord.** Une granule est *éligible* si elle couvre au moins 80 % de l'emprise (réglable ;
   les nuages sont déjà plafonnés par la recherche). Ordre : éligibles d'abord, puis couverture
   (arrondie à 1 %), puis nuages EMIT, puis écart au Sentinel-2 le plus proche. Aucune somme pondérée.
2. **Fenêtre Sentinel-2.** Toutes les dates (toutes tuiles MGRS) à ±5 jours ; s'il y en a moins de 2,
   la fenêtre passe à ±10 jours. Au plus 16 dates, les plus proches. La recherche Sentinel-2 est élargie
   de 10 jours de chaque côté de la période pour que les dates EMIT en bord de période aient leur fenêtre.
3. **Composite.** Chaque pixel de chaque date est gardé seulement si sa classe SCL est un sol clair
   (rejetés : sans donnée, saturé, ombre de nuage, nuages moyens et forts, cirrus, neige). Les valeurs
   gardées sont combinées par la **médiane** (par défaut, insensible à un bord de nuage oublié) ou la
   **moyenne** (option demandée par l'encadrant).
4. **Traçabilité.** `quality.tif` de la scène devient un masque 16 bits : le bit *i* vaut 1 si la date
   *i* a servi pour ce pixel (0 = aucune observation claire, pixel sans donnée). La correspondance
   bit → date, la part de pixels clairs par date et la date de référence sont dans `provenance.json`.
5. **Grille et date.** Le composite prend la projection et l'heure de la date la plus proche d'EMIT ;
   l'identifiant de scène commence par `s2comp_`. Une seule date dans la fenêtre : lecture inchangée.
6. **Mémoire.** Les bandes sont lues par groupes qui tiennent dans 512 Mo
   (`dates × bandes × lignes × colonnes` en float32) : deux passes pour une petite zone, une bande
   à la fois pour une très grande.

## 3. Mesures (2026-12-02, catalogues réels)
**Classement.** Benguerir (2022-08 → 2023-12) : 5 granules EMIT, 144 produits Sentinel-2. Première :
27/11/2023 (couverture 100 %, nuages 0 %), composite des 27/11 et 02/12. Deux granules sous 80 %
passent en fin de liste. Khouribga : 1 granule (19/08/2022, 89 %), composite des 19/08 et 24/08.

**Temps.** Zone de démonstration 5 × 5 km : une date 8 s, composite de 2 dates 18 s (83 s avant le
regroupement des bandes). Zone de développement 23 × 22 km : composite de 2 dates en 43–56 s.

**Recalage M3** (Khouribga, même scène EMIT, mêmes paramètres que l'application) :

| Référence Sentinel-2 | RMSE avant → après | Hold-out | Corrélation moyenne |
|---|---|---|---|
| Date unique 19/08/2022 (avant) | 24,8 → 16,2 m | **12,9 m** | 0,93 |
| Composite 19 + 24/08 (médiane) | 25,7 → 15,8 m | **12,9 m** | 0,90 |

Le composite ne dégrade pas la géométrie. La corrélation baisse un peu : le 19/08 est le jour même
d'EMIT et était déjà clair. Le gain attendu concerne les cas où l'image du jour d'EMIT est nuageuse.

## 4. Limites et points ouverts
- **Images Sentinel-2 nuageuses (mesuré le 2026-12-02, `lab/pipeline/s2_cloud_cap.py`).** Accepter des
  images jusqu'à 80 % de nuages (les nuages étant retirés pixel par pixel) n'a augmenté la couverture
  sur aucun des 15 cas testés (5 sites × 3 meilleures images EMIT), et l'a fait baisser une fois
  (Fès, 21/04/2025 : 100 % → 80 %) : les images nuageuses remplissent la fenêtre de ±5 jours, qui ne
  s'élargit plus à ±10 jours où se trouvait une image claire. Le plafond de la recherche (20 % par
  défaut) reste donc appliqué aussi à Sentinel-2.
- **Médiane = moyenne avec 2 dates.** Comme Sentinel-2 repasse tous les 5 jours, ±5 jours donne
  souvent 2 dates. Pour une vraie médiane robuste il en faut 3 : exiger 3 dates (fenêtre élargie plus
  souvent) est à trancher avec l'encadrant.
- La médiane est calculée bande par bande : un pixel peut combiner des dates différentes selon la
  bande. Une alternative est le *medoid* (la date réelle la plus proche de la médiane).
- `_0` et `_1` d'une même tuile et d'une même date sont deux portions complémentaires d'une même
  orbite, pas des doublons : les deux sont lues.
