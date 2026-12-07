# WebSIG Lithologie

**Une application web pour cartographier les types de roches à partir d’images satellites.**

[![CI](https://github.com/nabil-stem/websig-lithologie-pfe/actions/workflows/ci.yml/badge.svg)](https://github.com/nabil-stem/websig-lithologie-pfe/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![React et TypeScript](https://img.shields.io/badge/React-TypeScript-3178C6?logo=react&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)

WebSIG Lithologie est un **système d’information géographique (SIG) accessible dans un navigateur**.
Il permet de télécharger des images satellites, d’examiner leur signature spectrale, de délimiter
des zones de roches similaires et d’exporter les résultats vers un logiciel SIG comme QGIS.

Le projet est développé dans le cadre des projets de fin d’études **PFE 1 et PFE 2 à EMINES —
Université Mohammed VI Polytechnique**. Les principaux sites étudiés sont les bassins phosphatés
d’**Ouled Abdoun (Khouribga)** et de **Gantour (Benguerir)**, au Maroc.

![Exemple de carte lithologique avec des points de référence et des zones classées](docs/figures/e2e/annotation-resultat.png)

*Du point de référence à la carte : les graines guident la classification, les zones colorées
délimitent les types de roches et le tableau résume les surfaces et les exports disponibles.*

Les captures présentent des données locales et des points de démonstration. Les images satellites
sources et les résultats de calcul ne sont pas inclus dans le dépôt.

## Sommaire

- [Fonctionnalités](#fonctionnalités)
- [L’application en images](#lapplication-en-images)
- [Installation rapide](#installation-rapide)
- [Première utilisation](#première-utilisation)
- [Comprendre les résultats](#comprendre-les-résultats)
- [Organisation du projet](#organisation-du-projet)
- [Développement et tests](#développement-et-tests)
- [Documentation](#documentation)
- [Contribuer](#contribuer)

## Fonctionnalités

L’application utilise deux sources d’images :

| Source | Apport au projet |
|---|---|
| **EMIT** | Mesure la lumière réfléchie dans de nombreuses longueurs d’onde pour étudier la composition minérale, à une résolution d’environ **60 m**. |
| **Sentinel-2** | Apporte des détails spatiaux, notamment des contours à **10 m**, pour affiner la géométrie des cartes. |

Depuis l’interface, on peut :

- **Acquérir les données** : choisir une zone, rechercher les images disponibles et les télécharger.
- **Recaler et fusionner** : corriger le décalage géographique des images et les combiner sur une même grille, ou travailler avec **EMIT seul**.
- **Annoter et classer** : placer des points de référence, appelés *graines*, ou importer des sondages CSV, puis délimiter les classes de roches.
- **Effectuer un démélange spectral** : estimer les proportions des signatures de matériaux présentes dans chaque pixel et proposer des candidats minéralogiques.
- **Valider et exporter** : préparer des points de contrôle sur le terrain, télécharger des couches SIG et produire un rapport géologique.

Les exports comprennent, selon le traitement, des fichiers **GeoPackage, Shapefile, GeoJSON,
GeoTIFF, CSV** et des rapports **HTML/PDF**. Les images de travail sont enregistrées en **COG**,
un format GeoTIFF adapté à la lecture de grandes images.

## L’application en images

Voici les principales étapes sur le site de Khouribga. Cliquer sur une capture pour l’ouvrir
en grand et lire les graphiques ou les paramètres.

### Choisir une zone sur la carte

Dessiner un polygone autour de la zone à étudier, puis régler la période, la couverture EMIT
et la limite de nuages. Le contour sert ensuite à découper les images acquises.

[![Zone d’étude polygonale dessinée sur le fond satellite de Khouribga, avec les critères d’acquisition dans le panneau latéral](docs/figures/readme/zone-etude-khouribga.png)](docs/figures/readme/zone-etude-khouribga.png)

*Extrait de la démonstration à 00:59 : une emprise personnalisée suit la zone minière.*

### Vérifier l’alignement des images

Le comparateur permet de confronter EMIT à la référence Sentinel-2, avant ou après correction,
ou de comparer directement les deux versions d’EMIT. Un séparateur mobile aide à vérifier
l’alignement des routes et des gradins miniers.

[![Comparateur avec Sentinel-2 à gauche, EMIT avant correction à droite et options de comparaison après recalage](docs/figures/e2e/comparateur-avant-apres.png)](docs/figures/e2e/comparateur-avant-apres.png)

*Le contrôle visuel complète les mesures du rapport de recalage.*

### Relier un point de la carte à son spectre

Cliquer sur un pixel pour comparer sa signature EMIT aux mesures Sentinel-2. Les repères du
graphique aident à lire les absorptions des argiles et des carbonates ; la carte affiche aussi
la classe, la surface et la similarité spectrale de la zone sélectionnée.

[![Inspecteur spectral avec courbes EMIT et Sentinel-2, repères d’absorption et informations sur une zone classée](docs/figures/e2e/inspecteur-spectral.png)](docs/figures/e2e/inspecteur-spectral.png)

*La courbe de référence du phosphate affichée en pointillés est schématique : elle aide à la
lecture et ne constitue pas une mesure de terrain.*

### Explorer les proportions de matériaux

Le démélange extrait des signatures de matériaux et estime leurs proportions dans chaque
pixel. Une composition rouge, vert et bleu permet de comparer trois de ces signatures sur
la carte, tandis que leurs spectres restent visibles dans le panneau latéral.

[![Démélange spectral à Khouribga avec les spectres de huit matériaux et une carte colorée des proportions de trois matériaux](docs/figures/readme/demelange-khouribga.png)](docs/figures/readme/demelange-khouribga.png)

*Extrait de la démonstration à 05:16 : les couleurs représentent des proportions de signatures,
pas une carte de minéraux confirmés. Les contours de classification restent superposés.*

<details>
<summary>Voir aussi la validation de terrain et les exports</summary>

L’application prépare des points de contrôle répartis par classe, exporte une fiche CSV et
des points GPS, puis calcule les indicateurs de précision après import de la fiche remplie.

[![Plan de validation avec points de contrôle sur la carte, exports CSV et GPX et tableau de précision par classe](docs/figures/e2e/validation-terrain.png)](docs/figures/e2e/validation-terrain.png)

*Les scores affichés proviennent d’une fiche de démonstration ; ils ne constituent pas une
mesure de précision fondée sur des observations de terrain indépendantes.*

Un [aperçu du rapport géologique](docs/figures/e2e/rapport-geologue-html.png) présente les
cartes, les spectres, les surfaces par classe et les résultats de validation réunis dans un document.

</details>

## Installation rapide

### Prérequis

- **Git** et **Docker avec Compose v2**. Sous Windows : Docker Desktop avec WSL2.
- **16 Go de RAM recommandés** et **au moins 50 Go d’espace disque libre**.
- Un accès Internet pour les téléchargements et les fonds de carte.
- Un dossier de données **hors OneDrive, Dropbox ou autre dossier synchronisé**.

### 1. Récupérer le projet

```bash
git clone https://github.com/nabil-stem/websig-lithologie-pfe.git
cd websig-lithologie-pfe
```

Créer le fichier de configuration avec la commande correspondant à votre système :

```powershell
# Windows — PowerShell
Copy-Item .env.example .env
```

```bash
# Linux ou macOS
cp .env.example .env
```

### 2. Configurer les données

Ouvrir `.env` dans un éditeur de texte. Deux réglages sont utiles pour commencer :

| Variable | Utilité |
|---|---|
| `WEBSIG_HOST_DATA` | Dossier des images sur votre machine. Par défaut : `./data`. Exemple sous Windows : `C:/websig-data`. |
| `WEBSIG_EARTHDATA_TOKEN` | Jeton NASA Earthdata nécessaire au téléchargement EMIT. Voir la [procédure de configuration](docs/EXPLOITATION.md#jeton-nasa-earthdata-emit). |

**Sentinel-2 ne nécessite aucun identifiant.** Sans jeton Earthdata, le téléchargement EMIT
reste indisponible. Conserver les jetons dans `.env`, qui est ignoré par Git.

Les autres réglages, dont le GPU et la durée de conservation des résultats, sont décrits dans
le [guide d’exploitation](docs/EXPLOITATION.md).

### 3. Démarrer l’application

Depuis la racine du projet :

```bash
docker compose up -d --build
```

Le premier démarrage peut prendre plusieurs minutes, le temps de construire les images Docker.

| Accès | Adresse |
|---|---|
| **Application WebSIG** | [localhost:8080](http://localhost:8080) |
| Documentation interactive de l’API | [localhost:8000/docs](http://localhost:8000/docs) |
| État de l’API et de la file de tâches | [localhost:8000/api/health](http://localhost:8000/api/health) |

```bash
docker compose ps              # Vérifier l’état des services
docker compose logs -f worker  # Suivre les traitements ; Ctrl+C pour quitter les journaux
docker compose down            # Arrêter en conservant les données et les volumes
```

Après une modification de `.env`, exécuter `docker compose up -d` pour appliquer la configuration.
En cas de problème, consulter le [dépannage](docs/EXPLOITATION.md#6-dépannage).

## Première utilisation

**Un nouveau clone ne contient aucune scène satellite.** Commencer par l’onglet **Données**.

| Étape | Onglet | Action |
|---|---|---|
| 1 | **Données** | Choisir un site ou dessiner une zone, rechercher des scènes, puis les acquérir. |
| 2 | **Recalage** | Sélectionner une paire EMIT / Sentinel-2 et lancer le recalage et la fusion, ou choisir le mode **EMIT seul**. |
| 3 | **Annotation** | Examiner les spectres, placer des graines par type de roche ou importer un CSV, puis lancer la classification. |
| 4 | **Démélange** | À partir de l’image préparée, extraire les signatures de matériaux et afficher leurs proportions estimées. |
| 5 | **Annotation** | Exporter la carte et le rapport, puis préparer un plan de validation sur le terrain. |

L’annotation et le démélange peuvent être utilisés séparément après la préparation de l’image.
Trois méthodes de classification sont proposées : croissance de région, Random Walker et **SVM**,
qui apprend les classes à partir des graines.

Appuyer sur **`?`** pour afficher les raccourcis clavier.
**`Alt` + `1` à `4`** permet de passer d’un onglet à l’autre.

## Comprendre les résultats

**Le passage à 10 m améliore les détails spatiaux ; la mesure minérale d’EMIT reste à 60 m.**
La fusion hybride utilisée par défaut ajoute les contours de Sentinel-2 tout en conservant les
profondeurs des creux d’absorption dans l’infrarouge à ondes courtes (*SWIR*), utilisés pour
étudier les argiles et les carbonates.

Dans **Recalage → Paramètres avancés → Passage de l’EMIT à 10 m**, choisir **MHFU-former
(apprentissage profond)** pour utiliser le modèle préentraîné, ou **Bilinéaire** pour interpoler
le cube. [Conditions d’utilisation de MHFU-former](docs/EXPLOITATION.md#fusion-mhfu-former)

Le recalage est évalué sur des fenêtres d’image réservées à la validation, non utilisées pour
ajuster la correction. Le rapport les désigne par **résidu « hold-out »**. Cette mesure évalue
l’alignement entre les images ; une précision géographique absolue demande des points de
contrôle indépendants.

Les cartes sont des **aides à l’interprétation géologique**. Les classes dépendent des graines
choisies et les minéraux proposés par le démélange sont des candidats à vérifier. Une validation
par des sondages, des échantillons ou des observations de terrain reste nécessaire avant tout
usage minier.

Les [résultats par site](docs/RESULTATS_SITES.md) et les [décisions scientifiques](docs/decisions/)
détaillent les protocoles, les mesures et leurs limites.

## Organisation du projet

```text
backend/
  app/          API FastAPI, configuration et tâches Celery
  geocore/      Acquisition, recalage, fusion, classification et démélange
  tests/        Tests unitaires et tests de l’API
frontend/
  src/          Interface React / TypeScript et carte interactive
  tests/        Tests de parcours utilisateur avec Playwright
docs/           Guides, décisions scientifiques et résultats
lab/            Expériences sur des jeux de données publics
data/           Données locales ; les images satellites ne sont pas versionnées
```

L’interface utilise **React, MapLibre et Plotly** et communique avec une API **FastAPI**.
Les traitements longs sont exécutés en arrière-plan par **Celery**, avec **Redis** comme file
de tâches. Le moteur scientifique `geocore` est indépendant de l’API et utilise notamment
NumPy, SciPy, Rasterio et GeoPandas. Le dossier `lab/` possède son propre environnement et
n’est pas nécessaire pour lancer l’application.

**L’application ne possède pas d’authentification intégrée.** Elle est prévue pour un poste
local ou un réseau de confiance. Consulter le [guide d’exploitation](docs/EXPLOITATION.md#5-sécurité)
avant de la déployer sur un réseau accessible au public.

## Développement et tests

Pour modifier le code avec rechargement automatique, prévoir **Python 3.12**, **uv**,
**Node.js 22+** et **Redis**.

<details>
<summary>Installation de développement sous Windows (PowerShell)</summary>

Ouvrir **quatre terminaux à la racine du dépôt**, un pour chaque processus.

**Terminal 1 — API**

```powershell
cd backend
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
.venv\Scripts\uvicorn.exe app.main:app --reload
```

**Terminal 2 — Redis**

```powershell
docker run --rm -p 6379:6379 redis:7-alpine
```

**Terminal 3 — Traitements** (après l’installation du backend dans le terminal 1)

```powershell
cd backend
.venv\Scripts\celery.exe -A app.worker.celery_app worker --pool=solo -l info
```

**Terminal 4 — Interface**

```powershell
cd frontend
npm ci
npm run dev
```

L’interface est accessible sur [localhost:5173](http://localhost:5173).
Sous Linux ou macOS, utiliser les exécutables dans `.venv/bin/` et retirer `--pool=solo`
pour utiliser le mode habituel du worker Celery.

</details>

Après installation des dépendances, lancer chaque bloc suivant **depuis la racine du dépôt** :

```powershell
# Backend — PowerShell
cd backend
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m ruff check .
```

```bash
# Frontend
cd frontend
npm run lint
npm run build
```

Pour les tests navigateur, démarrer la pile Docker puis exécuter depuis `frontend/` :

```bash
npx playwright install chromium
npm run test:e2e
```

Les parcours avec un recalage réel nécessitent les scènes locales de Khouribga. Les tests
backend utilisent principalement des données synthétiques ; ceux marqués `realdata` sont
ignorés lorsque les images requises sont absentes. GitHub Actions exécute les tests et le lint
du backend, ainsi que le lint et la compilation du frontend.

## Documentation

| Pour… | Document |
|---|---|
| Utiliser l’annotation, les exports et la validation | [Guide du géologue](docs/GUIDE_GEOLOGUE.md) |
| Installer, configurer ou dépanner l’application | [Guide d’exploitation](docs/EXPLOITATION.md) |
| Interpréter les signatures des roches | [Inspecteur spectral](docs/INSPECTEUR_SPECTRAL.md) |
| Comprendre le démélange et le mode EMIT seul | [Démélange spectral — M5](docs/decisions/ADR-006-hsi-direct-and-unmixing.md) |
| Comprendre la classification à partir des graines | [Classification SVM — M4](docs/decisions/ADR-007-m4-svm-classification.md) |
| Consulter les mesures et les choix techniques | [Résultats par site](docs/RESULTATS_SITES.md) · [Décisions](docs/decisions/) |
| Explorer les comparaisons expérimentales | [Laboratoire](lab/README.md) |
| Comprendre les échanges entre les modules | [Contrat PFE 1 → PFE 2](docs/INTERFACE_PFE1.md) |
| Préparer une démonstration | [Scénario de démonstration](docs/DEMO_SOUTENANCE.md) |

## Contribuer

Pour signaler un problème ou proposer une amélioration, ouvrir une
[issue](https://github.com/nabil-stem/websig-lithologie-pfe/issues) en précisant le contexte,
les étapes à reproduire et le résultat attendu. Pour une modification du code, décrire le
changement dans une pull request et exécuter les vérifications de la partie concernée.

Ne pas joindre de jetons d’accès, de fichiers `.env` ou de données de terrain confidentielles
aux contributions publiques.
