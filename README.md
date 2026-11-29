# WebSIG Lithologie

**De l'image satellite à une carte lithologique interprétable, dans un navigateur.**

[![CI](https://github.com/nabil-stem/websig-lithologie/actions/workflows/ci.yml/badge.svg)](https://github.com/nabil-stem/websig-lithologie/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![React et TypeScript](https://img.shields.io/badge/React-TypeScript-3178C6?logo=react&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)

WebSIG Lithologie est une application de télédétection destinée aux géologues. Elle réunit
l'acquisition d'images, le recalage hyperspectral et l'annotation semi-automatique dans une
interface cartographique, sans écrire de code.

Développée dans le cadre des **PFE 1 et PFE 2 à EMINES**, elle est étudiée sur les bassins
phosphatés d'**Ouled Abdoun (Khouribga)** et de **Gantour (Benguerir), au Maroc**.

![Résultat de segmentation : graines, polygones lithologiques et bilan par classe](docs/figures/e2e/annotation-resultat.png)

*Exemple obtenu avec des données locales. Les images satellites et les résultats de calcul ne sont pas inclus dans le dépôt.*

[Démarrer](#démarrage-rapide) · [Fonctionnalités](#fonctionnalités) · [Architecture](#architecture) · [Documentation](#documentation)

## Fonctionnalités

| Étape | Ce que permet l'application |
|---|---|
| **1. Acquérir** | Dessiner une emprise rectangulaire ou polygonale, rechercher des scènes EMIT et Sentinel-2, choisir une paire et suivre son acquisition. |
| **2. Préparer** | Découper les images à l'emprise, gérer les bandes invalides et prévisualiser les scènes. |
| **3. Recaler et fusionner** | Estimer les décalages sub-pixels par corrélation de phase, sélectionner un modèle de translation ou affine, fusionner les bandes et comparer avant/après. |
| **4. Annoter** | Inspecter les spectres VNIR/SWIR, placer des graines ou importer un CSV de sondages, puis propager les classes par croissance de région ou Random Walker. |
| **5. Interpréter et exporter** | Appliquer les contraintes NDVI/SWIR, consulter les surfaces par classe et télécharger les couches SIG et un rapport géologique illustré. |
| **6. Valider sur le terrain** | Générer un plan d'échantillonnage stratifié, importer les observations et calculer une matrice d'erreur avec intervalles de confiance. |

**Formats de sortie :** cube fusionné COG, masque GeoTIFF, GeoJSON, GeoPackage,
Shapefile ZIP, rapports JSON, rapport HTML imprimable, figures PNG/SVG et tableaux CSV.

## Démarrage rapide

### Prérequis

- **Git** et **Docker avec Docker Compose** ; sous Windows, Docker Desktop avec WSL2 doit être démarré.
- Une connexion Internet pour télécharger les images Docker, consulter les catalogues et afficher les fonds de carte.
- Pour les zones étendues : **16 Go de RAM et au moins 50 Go de disque libre recommandés**.

### 1. Récupérer et lancer le projet

```bash
git clone https://github.com/nabil-stem/websig-lithologie.git
cd websig-lithologie
docker compose up -d --build
```

La configuration par défaut suffit pour démarrer. La première construction peut prendre plusieurs minutes.

| Service | Adresse |
|---|---|
| Interface WebSIG | [http://localhost:8080](http://localhost:8080) |
| Documentation interactive de l'API | [http://localhost:8000/docs](http://localhost:8000/docs) |
| État de l'API et de la file de tâches | [http://localhost:8000/api/health](http://localhost:8000/api/health) |

### 2. Préparer les données

**Un nouveau clone ne contient aucune scène satellite.** Dans l'onglet **Données**, choisir un
site ou dessiner une emprise, rechercher les images puis lancer l'acquisition.

- **Sentinel-2** utilise un catalogue public et ne nécessite pas d'identifiant.
- **EMIT** nécessite un jeton personnel NASA Earthdata. Copier `.env.example` vers `.env`
  (`cp .env.example .env` sous Bash, `Copy-Item .env.example .env` sous PowerShell), puis
  renseigner `WEBSIG_EARTHDATA_TOKEN` dans ce fichier local.
- Pour les volumes importants, définir aussi `WEBSIG_HOST_DATA` vers un dossier hors synchronisation
  cloud, par exemple `C:/websig-data` sous Windows.

Après une modification de `.env`, relancer `docker compose up -d`.
La procédure complète est dans le [guide d'exploitation](docs/EXPLOITATION.md).
Les scènes déjà préparées peuvent être intégrées selon le [contrat de données](docs/INTERFACE_PFE1.md).

### 3. Suivre le parcours géologue

1. **Données** : acquérir une paire EMIT / Sentinel-2 couvrant la même zone.
2. **Recalage** : sélectionner les scènes, lancer le traitement et consulter le rapport ainsi que le comparateur avant/après.
3. **Annotation** : inspecter les spectres, placer des graines par lithologie ou importer un CSV, puis lancer la propagation.
4. Examiner les polygones et les avertissements ; exporter les couches, préparer la validation de terrain et générer le rapport.

Voir le [guide utilisateur](docs/GUIDE_GEOLOGUE.md) pour les paramètres et les formats CSV acceptés.

### Commandes utiles

```bash
docker compose ps                 # État des services
docker compose logs -f worker     # Suivi des traitements
docker compose stop              # Arrêter les services
docker compose up -d             # Redémarrer
docker compose down              # Supprimer les conteneurs, conserver les volumes
```

Les scènes sont stockées dans `data/` ou le dossier `WEBSIG_HOST_DATA`.
Les résultats de calcul sont conservés dans le volume Docker `jobs-data` ; leur rétention par défaut est de **30 jours**.

## Architecture

```mermaid
flowchart LR
    User["Géologue · navigateur"] --> UI["React · TypeScript · MapLibre · Plotly"]
    UI --> API["API FastAPI"]
    API --> Redis["Redis · file de tâches"]
    Redis --> Worker["Workers Celery"]
    Worker --> Geo["geocore · traitements scientifiques"]
    Geo --> Storage["Scènes · COG · couches SIG · rapports"]
    API --> Storage
    Beat["Celery Beat · nettoyage planifié"] --> Redis
```

| Couche | Technologies |
|---|---|
| Interface et cartographie | React, TypeScript, Vite, MapLibre GL JS, Plotly |
| API et validation | FastAPI, Pydantic |
| Traitements de fond | Celery, Redis, Celery Beat |
| Calcul scientifique et SIG | NumPy, SciPy, scikit-image, Rasterio, GeoPandas, Shapely, pyproj, netCDF4, h5py |
| Déploiement et vérification | Docker Compose, nginx, pytest, Ruff, oxlint, Playwright, GitHub Actions |

```text
backend/
  app/             API, schémas, services et tâches Celery
  geocore/         Moteur scientifique indépendant de FastAPI et Celery
  scripts/         Préparation des scènes, calibration et contrats
  tests/           Tests unitaires et API sur données synthétiques
frontend/
  src/             Interface, carte et outils d'analyse
  tests/e2e/       Parcours navigateur Playwright
docs/              Guides, choix scientifiques, contrats et résultats
data/              Données locales ignorées par Git
docker-compose.yml Déploiement de l'ensemble des services
```

Les routes **`/api/data/...`** couvrent l'acquisition et la préparation (PFE 1).
Les routes **`/api/processing/...`** couvrent le recalage, l'analyse et la segmentation (PFE 2).
Les traitements lourds sont exécutés par Celery avec suivi de progression.

## Développement local

Utiliser **Python 3.12**, **uv**, **Node.js 22+** et une instance Redis.
Sous Windows, ouvrir un terminal pour chaque processus :

```powershell
# Terminal 1 — API, depuis la racine du dépôt
cd backend
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
.venv\Scripts\uvicorn.exe app.main:app --reload
```

```powershell
# Terminal 2 — Redis, depuis la racine du dépôt
docker run --rm -p 6379:6379 redis:7-alpine
```

```powershell
# Terminal 3 — worker, depuis la racine du dépôt
cd backend
.venv\Scripts\celery.exe -A app.worker.celery_app worker --pool=solo -l info
```

```powershell
# Terminal 4 — interface, depuis la racine du dépôt
cd frontend
npm ci
npm run dev
```

Ouvrir [http://localhost:5173](http://localhost:5173) ; Vite transmet les requêtes `/api` au backend sur le port 8000.
Sur macOS/Linux, les exécutables Python sont dans `.venv/bin/` et le worker peut utiliser son pool par défaut.

### Vérifications

```powershell
# Depuis backend/ — tests hors ligne sur de petits jeux synthétiques
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m ruff check .

# Depuis frontend/
npm run lint
npm run build

# Parcours navigateur : pile Docker démarrée ; scènes locales requises pour recalage/annotation
npx playwright install chromium
npm run test:e2e
```

GitHub Actions exécute les tests et le lint du backend, ainsi que le lint et la construction du frontend.
Les tests utilisant des images réelles sont séparés des tests synthétiques et ignorés si les données sont absentes.

## Portée scientifique

- Le rééchantillonnage d'EMIT de **60 m à 10 m ne crée pas de détail spatial à 10 m**.
- Le RMSE de recalage mesure la dispersion des décalages entre fenêtres ; il ne constitue pas une mesure de précision absolue sur des points terrain. Le rapport fournit aussi un résidu sur des fenêtres réservées à la validation (*hold-out*).
- Les classes propagées indiquent une **compatibilité spectrale avec les graines**. Une utilisation géologique ou minière nécessite une validation indépendante sur le terrain.
- Les seuils NDVI et les contraintes SWIR sont configurables ; leurs choix restent à confirmer avec l'encadrant et les observations terrain.
- Les parcours documentés utilisent **EMIT et Sentinel-2**. Le contrat de scène prévoit aussi PRISMA et EnMAP ; cela ne vaut pas validation de leur acquisition de bout en bout.

L'application est prévue pour un poste local ou un réseau de confiance : elle ne fournit pas d'authentification intégrée.
Les rasters, les résultats, `.env` et les identifiants restent hors du dépôt.

## Documentation

| Ressource | Contenu |
|---|---|
| [Guide du géologue](docs/GUIDE_GEOLOGUE.md) | Utilisation, graines CSV, interprétation et exports |
| [Guide d'exploitation](docs/EXPLOITATION.md) | Configuration, stockage, sauvegardes et dépannage |
| [Contrat PFE 1 → PFE 2](docs/INTERFACE_PFE1.md) | Format des scènes et interfaces d'intégration |
| [Résultats par site](docs/RESULTATS_SITES.md) | Essais documentés sur Khouribga et Benguerir |
| [Scénario de démonstration](docs/DEMO_SOUTENANCE.md) | Parcours de présentation du projet |
| [Décisions scientifiques et techniques](docs/decisions/) | Hypothèses, paramètres et justifications |
| [Contexte et feuille de route](docs/CONTEXT.md) | Cahier des charges et avancement |

Avant de contribuer, consulter les [règles du dépôt](CLAUDE.md) et les [instructions aux agents](AGENTS.md).
