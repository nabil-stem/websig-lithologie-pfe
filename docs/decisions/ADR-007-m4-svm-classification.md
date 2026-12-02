# ADR-007 — Classification SVM entraînée sur les graines (M4)

- **Statut :** accepté · 2026-12-02 · chantier C4 du plan de travail
- **Code :** `backend/geocore/m4_segmentation/svm.py`, option `method: "svm"` de M4
- **Tests :** `tests/unit/test_m4_svm.py`, `tests/api/test_m5_e2e.py` (SVM sur cube EMIT seul)
- **Validation :** `lab/classification/validate_app_svm.py`, `lab/pipeline/run_svm_check.py`

## Contexte
L'étude C4 (`lab/classification/RESULTS.md`) a comparé Random Forest, SVM, XGBoost, un réseau
convolutif et un transformer spectral, avec une validation croisée spatiale : le SVM est le meilleur
sur les trois jeux publics et pour toutes les tailles d'échantillon.

## Décision
Troisième méthode de M4, à côté de la croissance de région et du Random Walker :
- **exemples :** chaque graine et ses voisins proches (3 × 3, angle ≤ 3°), marqués par leur graine ;
- **réglage :** C et γ choisis par validation croisée groupée par graine, dans l'apprentissage seulement ;
- **exactitude annoncée :** validation croisée **groupée par graine** (une graine n'est jamais coupée
  entre apprentissage et test), car un découpage aléatoire surestime l'exactitude de 2 à 11 points ;
- **carte :** chaque pixel reçoit la classe la plus probable ; sous 0,5 de probabilité il reste non
  classé. Les filtres géologiques, le nettoyage et la vectorisation de M4 s'appliquent ensuite.
- Probabilités par calibration de Platt (`CalibratedClassifierCV`) : `SVC(probability=True)` est
  déprécié dans scikit-learn 1.9. scikit-learn 1.9.1 ajouté aux dépendances (et au lock).

## Mesures
- **Même résultat que le SVM du lab** sur les mêmes plis spatiaux (Indian Pines, Pavia, Salinas ;
  30 et 100 exemples par classe) : écart de concordance (κ) entre −0,02 et +0,03, dans le bruit
  entre plis.
- **Youssoufia (EMIT seul, 3 classes × 8 graines distantes de 600 m) :** 96 % d'exemples bien classés
  en validation croisée par graine ; carte de 25 600 ha en quelques secondes, contre 14 700 ha pour la
  croissance de région qui ne garde que les pixels très proches des graines.

## Limites
L'exactitude est mesurée sur des pixels proches des graines, souvent bien choisis : elle est
optimiste pour le reste de la carte. Seule une vérité terrain indépendante (plan d'échantillonnage
de M4) peut valider la carte entière.
