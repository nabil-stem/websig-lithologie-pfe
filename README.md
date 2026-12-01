<div align="center">

# WebSIG Lithologie

**Cartographie lithologique assistée par imagerie hyperspectrale, dans un navigateur.**

[![CI](https://github.com/nabil-stem/websig-lithologie/actions/workflows/ci.yml/badge.svg)](https://github.com/nabil-stem/websig-lithologie/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![React + TypeScript](https://img.shields.io/badge/React-TypeScript-3178C6?logo=react&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)

[Démarrage rapide](#démarrage-rapide) ·
[Utilisation](#utilisation) ·
[Méthode](#méthode-scientifique) ·
[Architecture](#architecture) ·
[Développement](#développement) ·
[Documentation](#documentation)

</div>

WebSIG Lithologie aide les géologues à cartographier les faciès d'un gisement à partir de deux
satellites : **EMIT** (hyperspectral, 285 bandes, 60 m) pour la composition minérale et
**Sentinel-2** (10 bandes, 10 m) pour la géométrie. L'application enchaîne l'acquisition des
images, leur recalage, la fusion à 10 m, l'annotation guidée par des graines et la validation de
terrain, sans écrire une ligne de code.

Projet de fin d'études (PFE 1 et PFE 2) à **EMINES — Université Mohammed VI Polytechnique**,
appliqué aux bassins phosphatés d'**Ouled Abdoun (Khouribga)** et de **Gantour (Benguerir)**.

![Carte lithologique produite par propagation : graines, polygones par classe et bilan](docs/figures/e2e/annotation-resultat.png)

<sub>Résultat obtenu sur des données locales avec des graines de démonstration. Les images satellites et les résultats ne sont pas versionnés.</sub>

## Points clés

| | |
|---|---|
| **Chaîne complète** | Recherche de scènes NASA/ESA, acquisition, recalage, fusion, annotation, validation de terrain et rapport. |
| **Recalage mesuré, pas supposé** | Corrélation de phase sous-pixel par fenêtres ; modèle choisi sur des fenêtres tenues à l'écart (résidu ≈ 13 m à Khouribga). |
| **10 m sans minéralogie inventée** | Affinement hybride : contours de Sentinel-2, creux d'absorption SWIR conservés tels que mesurés par EMIT. |
| **Résultats traçables** | Chaque filtre (angle spectral, NDVI, creux SWIR, surface minimale) est compté par classe dans le rapport. |
| **Prêt pour le SIG** | GeoPackage, Shapefile, GeoTIFF, COG lisible dans QGIS, rapport HTML/PDF avec figures 300 dpi. |
| **Sobre en ressources** | Une fusion culmine à ≈ 2 Go de mémoire ; accélération GPU NVIDIA optionnelle. |

## Démarrage rapide

**Prérequis** : Git et Docker Compose (Docker Desktop avec WSL2 sous Windows), 16 Go de RAM
recommandés et au moins 50 Go de disque libre **hors dossier synchronisé** (OneDrive, Dropbox…).

```bash
git clone https://github.com/nabil-stem/websig-lithologie.git
cd websig-lithologie
cp .env.example .env          # PowerShell : Copy-Item .env.example .env
docker compose up -d --build
```

| Service | Adresse |
|---|---|
| Interface WebSIG | <http://localhost:8080> |
| API (documentation interactive) | <http://localhost:8000/docs> |
| État de l'API et de la file de tâches | <http://localhost:8000/api/health> |

Un nouveau clone ne contient aucune image. Les scènes s'acquièrent depuis l'onglet **Données**.

### Configuration

Les réglages se font dans `.env`, jamais versionné, puis `docker compose up -d`.

| Variable | Rôle | Défaut |
|---|---|---|
| `WEBSIG_EARTHDATA_TOKEN` | Jeton NASA Earthdata, requis pour télécharger EMIT ([obtenir un jeton](docs/EXPLOITATION.md#jeton-nasa-earthdata-emit)) | — |
| `WEBSIG_HOST_DATA` | Dossier des scènes sur la machine hôte, **hors OneDrive** | `./data` |
| `WEBSIG_WORKER_CONCURRENCY` | Traitements simultanés | `1` |
| `WEBSIG_FUSION_THREADS` | Fils de calcul d'une fusion | `min(cœurs, 4)` |
| `WEBSIG_USE_GPU` | Fusion sur GPU NVIDIA si CuPy est installé (`auto`, `1`, `0`) | `auto` |
| `WEBSIG_JOB_RETENTION_DAYS` | Conservation des résultats | `30` |

Sentinel-2 ne demande aucun identifiant. Liste complète et dépannage : [guide d'exploitation](docs/EXPLOITATION.md).

```bash
docker compose ps                # état des services (tous « healthy »)
docker compose logs -f worker    # suivre les traitements
docker compose down              # arrêter (scènes et résultats conservés)
```

## Utilisation

| Onglet | Ce que fait le géologue | Ce que produit l'application |
|---|---|---|
| **Données** | Choisit un site ou dessine une emprise (rectangle, polygone), lance la recherche, choisit une paire du même jour. | Scènes EMIT et Sentinel-2 découpées à l'emprise, prévisualisées et prêtes au recalage. |
| **Recalage** | Sélectionne la paire et lance le traitement (≈ 1 min pour 23 × 22 km). | Rapport de calage, comparateur avant/après, cube fusionné à 10 m (COG). |
| **Annotation** | Inspecte les spectres, place des graines par lithologie ou importe des forages CSV, lance la propagation. | Polygones par classe, bilan des filtres, exports SIG, plan de validation de terrain, rapport géologique. |

<table>
<tr>
<td width="50%"><img src="docs/figures/e2e/recalage-rapport.png" alt="Rapport de calage"><br><sub>Rapport de calage : modèle, décalage, RMSE et résidu hold-out.</sub></td>
<td width="50%"><img src="docs/figures/e2e/inspecteur-spectral.png" alt="Inspecteur spectral"><br><sub>Inspecteur spectral : repères d'absorption Fe³⁺, Al-OH, Si-OH, CO₃.</sub></td>
</tr>
<tr>
<td><img src="docs/figures/e2e/emprise-polygone-dessin.png" alt="Dessin d'une emprise polygonale"><br><sub>Emprise polygonale : découpage strict, hors polygone = sans donnée.</sub></td>
<td><img src="docs/figures/e2e/validation-terrain.png" alt="Validation de terrain"><br><sub>Validation de terrain : plan stratifié, précisions et intervalles de confiance.</sub></td>
</tr>
</table>

### Raccourcis clavier

Appuyer sur <kbd>?</kbd> dans l'application affiche la liste complète. Les raccourcis sont inactifs pendant la saisie dans un champ.

| Contexte | Raccourci | Action |
|---|---|---|
| Partout | <kbd>Alt</kbd>+<kbd>1</kbd> / <kbd>2</kbd> / <kbd>3</kbd> | Onglets Données, Recalage, Annotation |
| Données | <kbd>R</kbd> · <kbd>P</kbd> | Dessiner un rectangle · un polygone |
| Polygone en cours | <kbd>Échap</kbd> ou <kbd>Entrée</kbd> | Terminer le polygone (Échap annule s'il a moins de 3 sommets) |
| Polygone en cours | <kbd>Ctrl</kbd>+<kbd>Z</kbd> · <kbd>Suppr</kbd> | Retirer le dernier sommet · annuler le dessin |
| Recalage, Annotation | <kbd>Ctrl</kbd>+<kbd>Entrée</kbd> | Lancer le recalage · la propagation |
| Annotation | <kbd>I</kbd> · <kbd>G</kbd> | Mode Inspecter · Placer des graines |
| Annotation | <kbd>1</kbd> … <kbd>9</kbd> · <kbd>Ctrl</kbd>+<kbd>Z</kbd> | Classe active · retirer la dernière graine |

Le pas à pas détaillé, les formats CSV et la lecture des résultats sont dans le [guide du géologue](docs/GUIDE_GEOLOGUE.md).

## Méthode scientifique

**Recalage (M3).** Une bande B08 synthétique est calculée depuis EMIT, puis les deux images sont
ramenées sur une grille commune de 60 m. Une corrélation de phase pondérée (Hann et passe-bas gaussien)
mesure le décalage au centième de pixel dans des fenêtres glissantes. Les fenêtres peu fiables sont
rejetées (corrélation < 0,5, médiane ± 3 MAD). Le modèle, translation ou affine, est retenu sur des
fenêtres non utilisées pour l'ajustement. Toutes les transformations sont composées en **une seule
interpolation**.

**Passage à 10 m.** Chaque bande EMIT est multipliée par un facteur de modulation mesuré sur
Sentinel-2 (famille SFIM) :
- dans le VNIR, un « pan » non négatif est ajusté pour chaque bande ;
- dans le SWIR, un seul facteur est appliqué par région (B11, B12).

Les creux d'absorption Al-OH et CO₃ restent donc exactement ceux mesurés à 60 m. Les bandes voisines
sont moyennées deux à deux (pas ≈ 15 nm). Sur un protocole de Wald, comparé à 10 autres méthodes dont
HySure, CNMF et GLP, c'est la seule à gagner en fidélité (+2,7 dB, angle spectral 0,89° → 0,60°) sans
altérer les creux ([ADR-004](docs/decisions/ADR-004-m3-hybrid-sharpening-and-resources.md)).

**Annotation (M4).** Le géologue place des graines. Chaque classe croît alors de proche en proche vers
les pixels dont l'angle spectral (SAM) reste sous un seuil (3° par défaut, ou automatique selon le
site). La végétation (NDVI > 0,3) est exclue, puis une validation des creux SWIR garde les pixels dont
les profondeurs de bande restent proches de celles des graines (médiane ± 3 MAD). La francolite n'ayant
pas de creux SWIR propre, le phosphate se reconnaît **par contraste** : creux CO₃ et Al-OH faibles
([lire l'inspecteur spectral](docs/INSPECTEUR_SPECTRAL.md), [ADR-001](docs/decisions/ADR-001-swir-absorption-features.md)).

**Résultats mesurés** ([détails par site](docs/RESULTATS_SITES.md)) :

| | Khouribga (zone de dév.) | Benguerir | Khouribga (bassin entier) |
|---|---|---|---|
| Correction EMIT → Sentinel-2 | affine, RMSE 24,8 → 16,2 m | 5,3 m N, 13,6 m E | 6,9 m S, 0,6 m E |
| Résidu hold-out | 12,9 m | 19,4 m | 19,1 m |
| Durée recalage + fusion | 77 s (1,9 Go de RAM) | 82 s\* | 5 min 19 s\* |

<sub>\* Mesuré avant l'optimisation mémoire de décembre 2026.</sub>

### Portée et limites

- La composition minérale reste celle d'EMIT à **60 m** ; le 10 m apporte la géométrie de Sentinel-2.
- Le RMSE de recalage mesure une dispersion interne. Le **résidu hold-out** est le chiffre à citer, et une précision absolue exige des points GPS.
- Les polygones sont **compatibles** avec les graines : ils doivent être validés sur le terrain avant tout usage minier. L'outil de calibration est prêt ([questions à l'encadrant](docs/QUESTIONS_ENCADRANT.md)).
- L'application vise un poste local ou un réseau de confiance : elle n'a pas d'authentification intégrée.

## Architecture

```mermaid
flowchart LR
    U["Géologue · navigateur"] --> UI["React · MapLibre · Plotly"]
    UI --> API["API FastAPI"]
    API --> Q["Redis · file de tâches"]
    Q --> W["Workers Celery"]
    W --> G["geocore · moteur scientifique"]
    G --> S["Scènes · COG · couches SIG · rapports"]
    API --> S
```

Les calculs longs tournent en tâches de fond Celery, avec suivi de progression : l'interface ne se
bloque jamais. Redis ne sert que de file de tâches et de mémoire de progression. Le moteur `geocore`
ne dépend ni de FastAPI ni de Celery.

| Couche | Technologies |
|---|---|
| Interface | React, TypeScript, Vite, MapLibre GL JS, Plotly |
| API | FastAPI, Pydantic |
| Tâches de fond | Celery, Redis, Celery Beat (nettoyage planifié) |
| Calcul et SIG | NumPy, SciPy, scikit-image, Rasterio, GeoPandas, Shapely, pyproj, netCDF4 ; CuPy en option |
| Qualité | pytest, Ruff, oxlint, Playwright, GitHub Actions |

```text
backend/app/        API, schémas, services et tâches Celery
backend/geocore/    Moteur scientifique : acquisition, E/S, recalage (m3), segmentation (m4), rapports
backend/tests/      Tests unitaires et API sur données synthétiques
frontend/src/       Interface, carte et outils d'analyse
frontend/tests/     Parcours navigateur (e2e) et vidéo de démonstration (demo)
docs/               Guides, décisions (ADR), contrats et résultats
```

Les routes `/api/data/…` couvrent l'acquisition (PFE 1) ; les routes `/api/processing/…` couvrent
le recalage, l'analyse et la segmentation (PFE 2).

## Développement

Il faut Python 3.12 avec [uv](https://docs.astral.sh/uv/), Node.js 22+ et Redis. Ouvrir un terminal
par processus, depuis la racine du dépôt :

```powershell
# 1. API
cd backend; uv venv --python 3.12 .venv; uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
.venv\Scripts\uvicorn.exe app.main:app --reload

# 2. Redis
docker run --rm -p 6379:6379 redis:7-alpine

# 3. Worker (Windows : pool « solo »)
cd backend; .venv\Scripts\celery.exe -A app.worker.celery_app worker --pool=solo -l info

# 4. Interface (http://localhost:5173, /api relayé vers le port 8000)
cd frontend; npm ci; npm run dev
```

Sous macOS ou Linux, les exécutables sont dans `.venv/bin/`. Pour le GPU, installer
`-e ".[dev,gpu]"` (pilote NVIDIA CUDA 12).

### Tests

```powershell
cd backend;  .venv\Scripts\python.exe -m pytest -q; .venv\Scripts\python.exe -m ruff check .
cd frontend; npm run lint; npm run build
cd frontend; npx playwright install chromium; npm run test:e2e   # pile Docker démarrée
```

La CI GitHub Actions exécute les tests et le lint du backend, ainsi que le lint et le build du frontend.
Les parcours navigateur incluent un recalage réel et une annotation ; ils demandent les scènes de
Khouribga en local. `npx playwright test -c playwright.demo.config.ts` enregistre une vidéo de
démonstration sous-titrée.

## Documentation

| Document | Contenu |
|---|---|
| [Guide du géologue](docs/GUIDE_GEOLOGUE.md) | Parcours complet, graines CSV, lecture des résultats, exports |
| [Lire l'inspecteur spectral](docs/INSPECTEUR_SPECTRAL.md) | Creux d'absorption, cas du phosphate, références bibliographiques |
| [Guide d'exploitation](docs/EXPLOITATION.md) | Installation, configuration, performances, GPU, dépannage |
| [Résultats par site](docs/RESULTATS_SITES.md) | Mesures sur Khouribga et Benguerir |
| [Décisions (ADR)](docs/decisions/) | Choix scientifiques et techniques justifiés et chiffrés |
| [Questions à l'encadrant](docs/QUESTIONS_ENCADRANT.md) | Vérité terrain et calibration en attente |
| [Contrat PFE 1 → PFE 2](docs/INTERFACE_PFE1.md) | Format des scènes et interfaces |
| [Scénario de démonstration](docs/DEMO_SOUTENANCE.md) | Parcours de soutenance |
| [Contexte et feuille de route](docs/CONTEXT.md) | Cahier des charges et avancement |
