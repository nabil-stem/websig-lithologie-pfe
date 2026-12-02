# Lab — expériences hors application

Le dossier `lab/` répond au plan de travail du 2 décembre 2026 (réunion avec l'encadrant du 1er) :
on y **teste et compare** les méthodes sur des jeux de données publics de référence, avant de faire
entrer dans l'application seulement celles qui ont gagné. L'application (`backend/`, `frontend/`)
ne dépend pas du lab.

| Chantier | Dossier | Résultats | Ce qui est passé dans l'application |
|---|---|---|---|
| C2 — Évaluation de la fusion | `fusion/` | `fusion/RESULTS.md` | méthode de fusion retenue (voir le rapport) |
| C3 — Démélange spectral | `unmixing/` | `unmixing/RESULTS.md` | module M5 complet + mode « EMIT seul » (ADR-006) |
| C4 — Classification et validation croisée spatiale | `classification/` | `classification/RESULTS.md` | rien encore : recommandation SVM, en attente de vérité terrain |
| Chaîne de l'application sur un site | `pipeline/` | `pipeline/*.json` | — (scripts qui appellent l'API réelle) |

## Installation

Environnement séparé de l'application (ses dépendances — scikit-learn, XGBoost, PyTorch CPU — ne
vont pas dans l'image Docker) ; `geocore` y est installé en mode éditable :

```bash
cd lab
uv venv --python 3.12 .venv
uv sync                 # + "uv sync --extra dl" pour les modèles profonds de C4
```

## Données

Téléchargées dans `lab/data/` (ignoré par git). Le site de l'université du Pays basque (EHU) refuse
les téléchargements automatisés : on utilise des miroirs GitHub publics.

| Jeu | Source | Usage |
|---|---|---|
| Indian Pines, Salinas, Pavia University (+ vérité terrain) | github.com/gokriznastic/HybridSN (`data/`) | C2, C4 |
| Cuprite (+ bibliothèque USGS ré-échantillonnée), DC1 | github.com/BehnoodRasti/HySUPP (`data/`) | C2, C3 |
| Samson (spectres et proportions de référence) | github.com/BehnoodRasti/MiSiCNet (`HS Data/Samson`) | C3 |
| USGS splib07a, chapitre minéraux (307 spectres) | github.com/rashwin88/hsi-anomaly-foundations-allotrope (`data/splib07_slim`) | C3, bibliothèque de M5 |

Les longueurs d'onde des produits « corrected » sont reconstruites dans `common/datasets.py`
(grille AVIRIS, bandes d'absorption de l'eau retirées), commun aux trois chantiers.

## Code tiers

`third_party/hif/` : implémentations Python des méthodes de fusion GSA, SFIM, GLP, MTF-GLP, CNMF,
HySure, MAPSMM et FUSE (github.com/baosen-h/HyperspectralImageFusion, licence MIT, conservée).

## Tests

```bash
.venv/Scripts/python.exe -m pytest fusion classification -q
```
