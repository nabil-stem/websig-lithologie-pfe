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

[Démarrer](#démarrage-rapide) · [Fonctionnalités](#fonctionnalités) · [Inspecteur spectral](#lire-linspecteur-spectral) · [Architecture](#architecture) · [Documentation](#documentation)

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

## Lire l'inspecteur spectral

Dans l'onglet **Annotation**, mode **« Inspecter »**, un clic sur la carte lit le pixel dans le cube
fusionné et trace son spectre de réflectance : **EMIT en courbe** (bandes valides entre 381 et 2 493 nm,
pas d'environ 7,5 nm) et **Sentinel-2 en points** (10 bandes larges). Les trois derniers pixels cliqués
sont superposés pour comparaison.

![Inspecteur spectral : spectres EMIT et Sentinel-2, repères d'absorption et bandes atmosphériques](docs/figures/e2e/inspecteur-spectral.png)

### D'où viennent les creux

Un minéral absorbe la lumière à des longueurs d'onde fixées par sa chimie. Dans le visible et le proche
infrarouge (VNIR), ce sont surtout des **transitions électroniques du fer** ; dans l'infrarouge à ondes
courtes (SWIR, 2 000–2 500 nm), des **harmoniques et combinaisons de vibrations** des liaisons OH, Al-OH,
Si-OH et CO₃ (Hunt, 1977 ; Clark et al., 1990). La **position** d'un creux indique le minéral ; sa
**profondeur** dépend de son abondance, mais aussi de la taille des grains et du mélange avec d'autres
minéraux (Zaini et al., 2012).

Pour comparer des creux entre pixels, l'outil retire le **continuum** (Clark et Roush, 1984) : une droite
relie les deux épaulements du creux, et la **profondeur de bande** vaut
`BD = 1 − R_min / R_continuum`, où `R_min` est le minimum cherché à ± 20 nm du centre.
Une valeur positive signale une absorption.

### Repères affichés sur le graphique

| Repère | Centre (épaulements) | Minéraux | Confiance | Ce qu'il indique |
|---|---|---|---|---|
| Fe³⁺ ~900 | 900 nm (760–1 270) | hématite, goethite | haute | Croûtes et sols ferrugineux (Hunt et Ashley, 1979 ; El Mansour et al., 2026a) |
| CFA ~2150 *(pointillés)* | 2 150 nm (2 110–2 180) | carbonate-fluorapatite (francolite) | **faible** | Inflexion ténue signalée sur les stériles de Benguerir (El Mansour et al., 2026a, 2026b) ; recouvre le doublet de la kaolinite à 2 165 nm |
| Al-OH ~2205 | 2 205 nm (2 120–2 250) | kaolinite, illite, smectite | haute | Argiles et marnes : doublet 2 165 / 2 200 nm pour la kaolinite, 2 200–2 208 nm pour l'illite (El Mansour et al., 2026a) |
| Si-OH ~2250 | 2 250 nm (2 180–2 290) | opale, calcédoine (silex) | moyenne | Silice hydratée, absorptions Si-OH entre 2 210 et 2 260 nm (Rice et al., 2013) |
| CO₃ ~2330 | 2 330 nm (2 250–2 400) | dolomite, calcite | haute | Carbonates : minimum vers 2 312–2 326 nm pour la dolomite et 2 333–2 340 nm pour la calcite (Gaffey, 1986 ; Mezned, 2022 ; El Mansour et al., 2026b) |
| Bandes grisées | 1 340–1 450 et 1 790–1 960 nm | vapeur d'eau atmosphérique | — | Inutilisables depuis l'orbite ; masquées par EMIT, elles apparaissent comme des trous dans la courbe |

Les positions et fenêtres sont celles de `backend/geocore/m4_segmentation/spectral_features.py`
(copie d'affichage : `frontend/src/features/processing/absorptionFeatures.ts`). La justification
complète figure dans l'[ADR-001](docs/decisions/ADR-001-swir-absorption-features.md).

### Le cas du phosphate

La **francolite n'a pas de creux diagnostique fort dans le VNIR-SWIR** : la fluorapatite est décrite comme
sans absorption entre 2 000 et 2 500 nm (Mezned, 2022). Les indices proposés dans la littérature sont
faibles et ne concordent pas : une inflexion vers 2 150 nm (El Mansour et al., 2026a, 2026b) ou un
léger coude vers 2 209 nm (Mezned, 2022), deux positions qui coïncident avec des bandes d'argiles.

Le phosphate se reconnaît donc **par contraste avec les roches qui l'accompagnent** :
- un creux **CO₃ faible** : l'enrichissement en phosphate réduit la profondeur des bandes carbonatées,
  et le phosphate reste relativement plat entre 2 230 et 2 400 nm là où la dolomite absorbe fortement
  (Mezned, 2022) ;
- un creux **Al-OH faible**, qui écarte les niveaux marneux et argileux ;
- l'inflexion à 2 150 nm, si elle est visible, n'est qu'un **indice de soutien**, jamais un critère seul.

Dans la segmentation, la règle principale ne fixe aucune minéralogie : un pixel est gardé si ses
profondeurs de bande restent proches de celles des graines de sa classe (médiane ± 3 MAD). Le préréglage
« phosphate » ajoute des seuils CO₃ < 0,08 et Al-OH < 0,05, **provisoires** tant que la vérité terrain OCP
manque (ADR-001, ADR-003).

### Limites de lecture

- **60 m par pixel.** Un pixel EMIT mélange plusieurs faciès ; les absorptions faibles peuvent
  disparaître dans le bruit. Une comparaison PRISMA / EnMAP / EMIT montre qu'EMIT et EnMAP restituent
  le mieux les absorptions SWIR, mais qu'aux résolutions de 30 à 60 m seules les absorptions fortes,
  comme celle de la calcite, restent nettes (Chakraborty et al., 2024).
- **Sentinel-2** (B11, B12) est trop large pour résoudre ces creux : ses points servent à vérifier la
  cohérence radiométrique et au calcul du NDVI, pas à identifier un minéral.
- Pour comparer un spectre à une référence de laboratoire, utiliser la bibliothèque spectrale USGS
  (Kokaly et al., 2017), en gardant à l'esprit qu'un minéral pur et un pixel de 60 m n'ont pas la même
  allure.
- Un spectre « compatible phosphate » reste une **hypothèse à valider sur le terrain**.

### Références

1. Chakraborty, R., Rachdi, I., Thiele, S., Booysen, R., Kirsch, M., Lorenz, S., Gloaguen, R. et Sebari, I. (2024). A spectral and spatial comparison of satellite-based hyperspectral data for geological mapping. *Remote Sensing*, 16(12), 2089. https://doi.org/10.3390/rs16122089
2. Clark, R. N. et Roush, T. L. (1984). Reflectance spectroscopy: Quantitative analysis techniques for remote sensing applications. *Journal of Geophysical Research*, 89(B7), 6329–6340. https://doi.org/10.1029/JB089iB07p06329
3. Clark, R. N., King, T. V. V., Klejwa, M., Swayze, G. A. et Vergo, N. (1990). High spectral resolution reflectance spectroscopy of minerals. *Journal of Geophysical Research*, 95(B8), 12653–12680. https://doi.org/10.1029/JB095iB08p12653
4. El Mansour, A., Najih, A., Ouzemou, J.-E., Laamrani, A., Elghali, A., Hakkou, R. et Benzaazoua, M. (2026a). Integrating VNIR–SWIR spectroscopy and handheld XRF for enhanced mineralogical characterization of phosphate mine waste rocks in Benguerir, Morocco. *Sensors*, 26(1), 2. https://doi.org/10.3390/s26010002
5. El Mansour, A., Ouzemou, J.-E., Elghali, A., Elmeknassi, M., Hakkou, R., Benzaazoua, M. et Laamrani, A. (2026b). Spatially constrained machine learning for PRISMA-based lithological mapping of phosphate mine waste rocks. *Minerals*, 16(6), 619. https://doi.org/10.3390/min16060619
6. Gaffey, S. J. (1986). Spectral reflectance of carbonate minerals in the visible and near infrared (0.35–2.55 µm): calcite, aragonite, and dolomite. *American Mineralogist*, 71, 151–162. https://msaweb.org/AmMin/AM71/AM71_151.pdf
7. Hunt, G. R. (1977). Spectral signatures of particulate minerals in the visible and near infrared. *Geophysics*, 42(3), 501–513. https://doi.org/10.1190/1.1440721
8. Hunt, G. R. et Ashley, R. P. (1979). Spectra of altered rocks in the visible and near infrared. *Economic Geology*, 74(7), 1613–1629. https://doi.org/10.2113/gsecongeo.74.7.1613
9. Kokaly, R. F., Clark, R. N., Swayze, G. A., Livo, K. E., Hoefen, T. M., Pearson, N. C., Wise, R. A., Benzel, W. M., Lowers, H. A., Driscoll, R. L. et Klein, A. J. (2017). *USGS Spectral Library Version 7*. U.S. Geological Survey Data Series 1035. https://doi.org/10.3133/ds1035
10. Mezned, N. (2022). Perspective chapter: Optical remote sensing for fluorapatite content estimation. In *Functional Phosphate Materials and Their Applications*. IntechOpen. https://doi.org/10.5772/intechopen.108701
11. Rice, M. S., Cloutis, E. A., Bell, J. F., Bish, D. L., Horgan, B. H., Mertzman, S. A., Craig, M. A., Renaut, R. W., Gautason, B. et Mountain, B. (2013). Reflectance spectra diversity of silica-rich materials: Sensitivity to environment and implications for detections on Mars. *Icarus*, 223(1), 499–533. https://doi.org/10.1016/j.icarus.2012.09.021
12. Zaini, N., van der Meer, F. et van der Werff, H. (2012). Effect of grain size and mineral mixing on carbonate absorption features in the SWIR and TIR wavelength regions. *Remote Sensing*, 4(4), 987–1003. https://doi.org/10.3390/rs4040987

## Portée scientifique

- La physique d'EMIT reste à **60 m**. Le passage à 10 m est par défaut **hybride** : le détail spatial
  vient de Sentinel-2 ; les profondeurs de bande SWIR (Al-OH, CO₃…) restent exactement celles du 60 m
  ([ADR-004](docs/decisions/ADR-004-m3-hybrid-sharpening-and-resources.md)). L'option bilinéaire
  n'ajoute aucun détail.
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
| [ADR-001 — creux d'absorption SWIR](docs/decisions/ADR-001-swir-absorption-features.md) | Choix des repères spectraux et sources |
| [Décisions scientifiques et techniques](docs/decisions/) | Hypothèses, paramètres et justifications |
| [Contexte et feuille de route](docs/CONTEXT.md) | Cahier des charges et avancement |
